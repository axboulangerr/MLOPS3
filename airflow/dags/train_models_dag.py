"""Entraînement à la demande (bouton « Entraîner » de la page Modèles).

    preparer_entrainement ─> train_cnn1..5 (seulement les CNN demandés) ─> enregistrement_modeles_sqlite
                                                                         ─> choix_meilleur_modele ─> terminer

Déclenché par `lot_watcher` à partir d'une ligne de `train_requests` ;
conf = {"request_id": 3, "architectures": ["cnn5_oeil_dents"]}  (architectures absent = tous les CNN).
L'entraînement est forcé : il a lieu même si les données annotées n'ont pas changé. Pas de lot ici :
ni réception, ni inférence, ni drift (ils restent attachés à l'arrivée des lots).
"""
from __future__ import annotations

import pendulum
from airflow.decorators import dag, task
from airflow.exceptions import AirflowSkipException
from airflow.utils.trigger_rule import TriggerRule

from app.core.candidates import ARCHITECTURES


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
    max_active_runs=1,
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
        rid = _conf(context).get("request_id")
        plan = run_isolated("app.services.training:prepare_training", "manuel", force=True)
        if plan["train"]:
            update_request(rid, status="running", training_run_id=plan["training_run_id"])
        else:
            update_request(rid, status="skipped", result={"reason": plan["reason"]})
        return plan

    @task
    def train_cnn(arch: str, plan: dict, **context) -> dict:
        from app.core.process import run_isolated

        if not plan["train"]:
            raise AirflowSkipException(plan["reason"])
        only = _conf(context).get("architectures")
        if only and arch not in only:
            raise AirflowSkipException(f"{arch} non demandé")
        return run_isolated("app.services.training:train_architecture", arch, plan["training_run_id"],
                            plan["dataset_version"])

    @task(trigger_rule=TriggerRule.ALL_DONE)
    def enregistrement_modeles_sqlite(results: list[dict]) -> list[dict]:
        board = sorted((r for r in results if r), key=lambda r: r["val_mean_f1"], reverse=True)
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
        res = run_isolated("app.services.selection:select_best_model", plan["training_run_id"])
        champ = res.get("champion") or {}
        out = {"changed": res["changed"], "champion": champ.get("architecture"),
               "champion_version": champ.get("version"), "champion_f1": champ.get("val_mean_f1"),
               "leaderboard": res.get("leaderboard", [])}
        log_event(None, "entrainement_manuel", "success", str(out)[:2000], run_id=context["run_id"])
        update_request(_conf(context).get("request_id"), status="done", result=out)
        return out

    plan = preparer_entrainement()
    trained = [train_cnn.override(task_id=f"train_{arch}")(arch, plan) for arch in ARCHITECTURES]
    choix_meilleur_modele(plan, enregistrement_modeles_sqlite(trained))


train_models()
