"""Entraînement des CNN, séparé de la pipeline des lots.

    preparer_entrainement ─> train_cnn[meilleur … moins bon] ─> enregistrement_modeles_sqlite
                                                              ─> choix_meilleur_modele ─> reprediction_lot

Les CNN demandés sont entraînés du meilleur au moins bon (F1 de validation de leur dernière version,
`training.training_order`) : une tâche par CNN, créée au lancement du run dans cet ordre (tâche
« mappée » : le scheduler les démarre par index croissant ; avec TRAIN_PARALLELISM=1, l'une après l'autre).

Déclenché par `lot_watcher` à partir d'une ligne de `train_requests`, créée :
- par le bouton « Entraîner » de la page Modèles : conf = {"request_id": 3, "architectures": ["cnn5_oeil_dents"]}
  (architectures absent = tous les CNN), entraînement forcé ;
- par la pipeline d'un lot (`fish_mlops_pipeline`) : conf = {"request_id": 4, "lot": "lot2", "force": false},
  entraînement seulement si les données annotées ont changé.
Ce DAG vit à part pour qu'un entraînement de plusieurs heures ne retienne jamais le dépôt d'un nouveau lot.
Si le champion change, les prédictions du lot déclencheur sont refaites avec le nouveau modèle.
"""
from __future__ import annotations

import os

import pendulum
from airflow.decorators import dag, task
from airflow.exceptions import AirflowSkipException
from airflow.utils.trigger_rule import TriggerRule

from app.core.candidates import ARCHITECTURES

# CNN entraînés en même temps. En local, garder 1 : l'entraînement prend déjà plusieurs cœurs et
# il faut laisser de la place à la pipeline des lots qui tourne en parallèle.
TRAIN_PARALLELISM = int(os.getenv("TRAIN_PARALLELISM", "4"))


def _conf(context) -> dict:
    return context["dag_run"].conf or {}


def _on_failure(context) -> None:
    from app.services.train_requests import update_request

    ti = context["task_instance"]
    update_request(_conf(context).get("request_id"), status="failed",
                   result={"reason": f"échec de la tâche {ti.task_id}"})


@dag(
    dag_id="train_models",
    schedule=None,
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    catchup=False,
    max_active_runs=1,  # un entraînement à la fois ; les demandes suivantes attendent leur tour
    max_active_tasks=TRAIN_PARALLELISM,
    default_args={"retries": 0, "on_failure_callback": _on_failure,
                  "execution_timeout": pendulum.duration(hours=3)},  # un entraînement figé est tué
    tags=["mlops", "entrainement"],
    doc_md=__doc__,
)
def train_models():
    @task
    def preparer_entrainement(**context) -> dict:
        from app.core.database import init_db
        from app.core.process import run_isolated
        from app.services.train_requests import update_request

        init_db()
        conf = _conf(context)
        rid = conf.get("request_id")
        plan = run_isolated("app.services.training:prepare_training", conf.get("lot") or "manuel",
                            force=bool(conf.get("force", True)))
        if plan["train"]:
            requested = [a for a in ARCHITECTURES if a in (conf.get("architectures") or ARCHITECTURES)]
            plan["order"] = run_isolated("app.services.training:training_order", requested)
            print("Ordre d'entraînement : " + " > ".join(plan["order"]))
            update_request(rid, status="running", training_run_id=plan["training_run_id"])
        else:
            plan["order"] = []
            update_request(rid, status="skipped", result={"reason": plan["reason"]})
        return plan

    @task
    def ordre_entrainement(plan: dict) -> list[dict]:
        # Une entrée par CNN à entraîner, dans l'ordre : chacune devient une tâche train_cnn.
        if not plan["train"]:
            raise AirflowSkipException(plan["reason"])
        return [{"arch": a, "rank": i + 1, "training_run_id": plan["training_run_id"],
                 "dataset_version": plan["dataset_version"]} for i, a in enumerate(plan["order"])]

    @task(map_index_template="{{ cnn_label }}")
    def train_cnn(job: dict) -> dict:
        from airflow.operators.python import get_current_context

        from app.core.process import run_isolated

        get_current_context()["cnn_label"] = f"{job['rank']}. {job['arch']}"  # libellé dans l'interface Airflow

        return run_isolated("app.services.training:train_architecture", job["arch"], job["training_run_id"],
                            job["dataset_version"])

    @task(trigger_rule=TriggerRule.ALL_DONE)
    def enregistrement_modeles_sqlite(results: list[dict] | None) -> list[dict]:
        # None : aucun entraînement (tâches sautées) ; un CNN en échec n'apparaît simplement pas.
        board = sorted((r for r in results or [] if r), key=lambda r: r["val_mean_f1"], reverse=True)
        for r in board:
            print(f"{r['architecture']:<20} mean_f1={r['val_mean_f1']:.4f} exact={r['val_exact_match']:.4f}")
        return board

    @task(trigger_rule=TriggerRule.ALL_DONE)
    def choix_meilleur_modele(plan: dict, _trained: list | None = None, **context) -> dict:
        from app.core.database import log_event
        from app.core.process import run_isolated
        from app.services.train_requests import update_request

        if not plan["train"]:
            raise AirflowSkipException(plan["reason"])
        conf = _conf(context)
        res = run_isolated("app.services.selection:select_best_model", plan["training_run_id"])
        champ = res.get("champion") or {}
        out = {"changed": res["changed"], "champion": champ.get("architecture"),
               "champion_version": champ.get("version"), "champion_f1": champ.get("val_mean_f1"),
               "leaderboard": res.get("leaderboard", []), "comparison": res.get("comparison")}
        lot = conf.get("lot")
        log_event(lot, "choix_meilleur_modele" if lot else "entrainement_manuel", "success", str(out)[:2000],
                  run_id=context["run_id"])
        update_request(conf.get("request_id"), status="done", result=out)
        return out

    @task
    def reprediction_lot(selection: dict, **context) -> dict:
        """Nouveau champion : le lot qui a déclenché l'entraînement est reprédit avec lui."""
        from app.core.database import log_event
        from app.core.process import run_isolated

        lot = _conf(context).get("lot")
        if not lot or not selection.get("changed"):
            raise AirflowSkipException("pas de lot déclencheur ou champion inchangé")
        res = run_isolated("app.services.inference:predict_lot", lot)
        log_event(lot, "inference", "success" if res["model_id"] else "skipped", str(res)[:2000],
                  run_id=context["run_id"])
        return res

    plan = preparer_entrainement()
    trained = train_cnn.expand(job=ordre_entrainement(plan))
    reprediction_lot(choix_meilleur_modele(plan, enregistrement_modeles_sqlite(trained)))


train_models()
