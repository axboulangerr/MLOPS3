"""Pipeline MLOps d'un lot d'images de poissons (schéma « AIRFLOW » du projet).

    reception_images ─┬─> stockage_caracteristiques_sqlite ─┬─> comparaison_semantique ─> demande_annotations_prof
                      │                                     └─> inference_production (champion actuel)
                      │                                           ─> evidently_drift ─> publication_grafana
                      │                                                              ─> alerte_drift
                      ├─> evaluation_performance_reelle (annotations reçues : prédictions passées vs vérité)
                      └─> demande_entrainement ··> DAG `train_models` (train_cnn1..5 ─> choix_meilleur_modele)

L'entraînement (plusieurs heures) n'est plus fait ici : la pipeline dépose une demande dans
`train_requests` et se termine ; `lot_watcher` la confie au DAG `train_models`. Un nouveau lot n'attend
donc jamais la fin d'un entraînement. Si le nouveau champion change, `train_models` reprédit le lot.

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
    def demande_entrainement(ingest: dict, **context) -> dict:
        # Demande seulement : l'entraînement tourne dans le DAG `train_models`, sans retenir ce lot.
        from app.services.train_requests import request_lot_training

        conf = context["dag_run"].conf or {}
        force = bool(conf.get("force_retrain") or context["params"]["force_retrain"])
        if not force and not ingest.get("n_labeled"):
            # Lot sans annotations : rien de nouveau à apprendre, pas de run train_models inutile.
            _event(ingest["lot"], "demande_entrainement", "skipped", "lot sans annotations")
            raise AirflowSkipException("lot sans annotations : pas d'entraînement à demander")
        req = request_lot_training(ingest["lot"], force=force, architectures=conf.get("architectures"))
        res = {"request_id": req["id"], "deduplicated": req["deduplicated"], "force": force}
        _event(ingest["lot"], "demande_entrainement", "success", res)
        return res

    # ------------------------------------------------ production & monitoring
    @task
    def inference_production(ingest: dict, _features: dict) -> dict:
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

    demande_entrainement(ingest)

    pred = inference_production(ingest, features)
    drift = evidently_drift(ingest, pred)
    publication_grafana(drift)
    alerte_drift(drift)


fish_mlops_pipeline()
