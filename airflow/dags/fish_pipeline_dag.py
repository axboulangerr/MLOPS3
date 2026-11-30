"""Pipeline MLOps d'un lot d'images de poissons (schéma « AIRFLOW » du projet).

    reception_images ─┬─> stockage_caracteristiques_sqlite ─> comparaison_semantique ─> demande_annotations_prof
                      ├─> evaluation_performance_reelle (annotations reçues : prédictions passées vs vérité)
                      │
                      └─> preparer_entrainement ─> train_cnn1..4 ─> enregistrement_modeles_sqlite
                                                                  └─> choix_meilleur_modele (MLflow)
                                                                        ─> inference_production
                                                                        ─> evidently_drift ─> publication_grafana
                                                                                           ─> alerte_drift
L'alerte drift relance une demande d'annotation ; quand le professeur dépose labels.csv,
le DAG `lot_watcher` relance cette pipeline (boucle « Alerte Drift → Réception des images »).

Déclenchement manuel : conf = {"lot": "lot2", "force_retrain": false}
Entraîner seulement certains CNN : conf = {"lot": "lot0", "force_retrain": true, "architectures": ["cnn5_oeil_dents"]}
"""
from __future__ import annotations

import pendulum
from airflow.decorators import dag, task
from airflow.exceptions import AirflowSkipException
from airflow.models.param import Param
from airflow.utils.trigger_rule import TriggerRule

from app.core.candidates import ARCHITECTURES  # CNN 1 à 4 : écrits à la main, entraînés de zéro


def _lot(context) -> str:
    lot = (context["dag_run"].conf or {}).get("lot") or context["params"].get("lot")
    if not lot:
        raise ValueError("conf['lot'] manquant (ex. {\"lot\": \"lot0\"})")
    return lot


def _event(lot, step, status, details=""):
    from airflow.operators.python import get_current_context

    from app.core.database import log_event

    log_event(lot, step, status, str(details)[:2000], run_id=get_current_context()["run_id"])


@dag(
    dag_id="fish_mlops_pipeline",
    schedule=None,  # déclenché par lot_watcher
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    catchup=False,
    max_active_runs=1,  # un lot à la fois : SQLite + CPU partagés
    params={"lot": Param("", type="string"), "force_retrain": Param(False, type="boolean")},
    # Durée maximale par tâche : une étape figée (Mac en veille, blocage macOS) est tuée puis relancée.
    default_args={"retries": 1, "retry_delay": pendulum.duration(seconds=30),
                  "execution_timeout": pendulum.duration(minutes=30)},
    tags=["mlops", "pipeline"],
    doc_md=__doc__,
)
def fish_mlops_pipeline():
    @task
    def reception_images(**context) -> dict:
        from app.core.database import init_db
        from app.core.process import run_isolated

        init_db()
        lot = _lot(context)
        res = run_isolated("app.services.ingestion:ingest_lot", lot)
        if res["n_images"] == 0:
            raise ValueError(f"Aucune image valide dans {lot}")
        _event(lot, "reception_images", "success", res)
        return res

    # ------------------------------------------------ branche « données »
    @task
    def stockage_caracteristiques_sqlite(ingest: dict) -> dict:
        from app.core.process import run_isolated

        res = run_isolated("app.services.features:extract_lot_features", ingest["lot"])
        _event(ingest["lot"], "stockage_caracteristiques", "success", res)
        return res

    @task
    def comparaison_semantique(ingest: dict, _features: dict) -> dict:
        from app.core.process import run_isolated

        res = run_isolated("app.services.similarity:semantic_comparison", ingest["lot"])
        _event(ingest["lot"], "comparaison_semantique", "success", res)
        return res

    @task
    def demande_annotations_prof(ingest: dict, _comparison: dict) -> dict:
        from app.core.process import run_isolated

        # Plan sous budget : on ne demande au prof que les lots qui apportent de la nouveauté.
        plan = run_isolated("app.services.annotation_plan:sync_annotation_requests")
        res = {"lot": ingest["lot"], **plan["lots"].get(ingest["lot"], {}), "budget": plan["budget"]}
        _event(ingest["lot"], "demande_annotations", res.get("decision", "success"), res)
        return res

    @task
    def evaluation_performance_reelle(ingest: dict) -> dict:
        from app.core.process import run_isolated

        # Annotations reçues : les prédictions faites *avant* (par des modèles qui n'ont jamais vu ce lot)
        # sont comparées à la vérité. Rien à faire si le lot n'est pas annoté.
        res = run_isolated("app.services.real_performance:evaluate_lot", ingest["lot"])
        _event(ingest["lot"], "performance_reelle", "success" if res["evaluated"] else "skipped", res)
        return res

    # ------------------------------------------------ branche « modèles »
    @task
    def preparer_entrainement(ingest: dict, **context) -> dict:
        from app.core.process import run_isolated

        force = bool((context["dag_run"].conf or {}).get("force_retrain") or context["params"]["force_retrain"])
        res = run_isolated("app.services.training:prepare_training", ingest["lot"], force=force)
        _event(ingest["lot"], "preparer_entrainement", "success" if res["train"] else "skipped", res)
        return res

    @task(retries=0, execution_timeout=pendulum.duration(hours=3))
    def train_cnn(arch: str, plan: dict, **context) -> dict:
        from app.core.process import run_isolated

        if not plan["train"]:
            raise AirflowSkipException(plan["reason"])
        only = (context["dag_run"].conf or {}).get("architectures")
        if only and arch not in only:
            raise AirflowSkipException(f"{arch} non demandé (conf architectures={only})")
        return run_isolated("app.services.training:train_architecture", arch, plan["training_run_id"],
                            plan["dataset_version"])

    # ALL_DONE : si un CNN échoue, les autres candidats restent sélectionnables.
    @task(trigger_rule=TriggerRule.ALL_DONE)
    def enregistrement_modeles_sqlite(results: list[dict]) -> list[dict]:
        # Les modèles sont insérés dans la table `models` par chaque tâche d'entraînement ;
        # on consolide ici le classement du run (visible dans Airflow et Grafana).
        board = sorted((r for r in results if r), key=lambda r: r["val_mean_f1"], reverse=True)
        for r in board:
            print(f"{r['architecture']:<20} mean_f1={r['val_mean_f1']:.4f} exact={r['val_exact_match']:.4f}")
        return board

    @task(trigger_rule=TriggerRule.NONE_FAILED)
    def choix_meilleur_modele(plan: dict, ingest: dict, _trained: list | None = None) -> dict:
        from app.core.process import run_isolated

        run_id = plan.get("training_run_id") if plan["train"] else None
        res = run_isolated("app.services.selection:select_best_model", run_id)
        champ = res.get("champion") or {}
        _event(ingest["lot"], "choix_meilleur_modele", "success",
               {"changed": res["changed"], "champion": champ.get("architecture"), "id": champ.get("id"),
                "leaderboard": res.get("leaderboard")})
        return {"changed": res["changed"], "champion_id": champ.get("id"),
                "architecture": champ.get("architecture"), "leaderboard": res.get("leaderboard", [])}

    # ------------------------------------------------ production & monitoring
    @task(trigger_rule=TriggerRule.NONE_FAILED)
    def inference_production(ingest: dict, _selection: dict, _features: dict) -> dict:
        from app.core.process import run_isolated

        res = run_isolated("app.services.inference:predict_lot", ingest["lot"])
        _event(ingest["lot"], "inference", "success" if res["model_id"] else "skipped", res)
        return res

    @task(trigger_rule=TriggerRule.NONE_FAILED)
    def evidently_drift(ingest: dict, _pred: dict) -> dict:
        from app.core.process import run_isolated

        res = run_isolated("app.services.drift:detect_drift", ingest["lot"])
        _event(ingest["lot"], "evidently_drift", "drift" if res.get("dataset_drift") else "success", res)
        return res

    @task
    def publication_grafana(drift: dict) -> dict:
        # Grafana lit directement la base SQLite (datasource provisionnée) : on vérifie juste
        # que les tables qu'il interroge sont à jour pour ce lot.
        from app.core.database import get_conn

        with get_conn() as conn:
            counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                      for t in ("images", "models", "predictions", "drift_reports", "alerts")}
        _event(drift["lot"], "publication_grafana", "success", counts)
        return counts

    @task
    def alerte_drift(drift: dict) -> dict:
        from app.core.database import set_lot_status
        from app.core.process import run_isolated

        res = run_isolated("app.services.drift:raise_drift_alert", drift)
        _event(drift["lot"], "alerte_drift", "alert" if res["alert"] else "ok", res)
        if not res["alert"]:
            from app.core.database import get_conn

            with get_conn() as conn:
                st = conn.execute("SELECT status FROM lots WHERE name=?", (drift["lot"],)).fetchone()
            if st and st[0] not in ("awaiting_annotation",):
                set_lot_status(drift["lot"], "done")
        return res

    ingest = reception_images()

    features = stockage_caracteristiques_sqlite(ingest)
    comparison = comparaison_semantique(ingest, features)
    demande_annotations_prof(ingest, comparison)

    evaluation_performance_reelle(ingest)

    plan = preparer_entrainement(ingest)
    trained = [train_cnn.override(task_id=f"train_{arch}")(arch, plan) for arch in ARCHITECTURES]
    registered = enregistrement_modeles_sqlite(trained)
    selection = choix_meilleur_modele(plan, ingest, registered)

    pred = inference_production(ingest, selection, features)
    drift = evidently_drift(ingest, pred)
    publication_grafana(drift)
    alerte_drift(drift)


fish_mlops_pipeline()
