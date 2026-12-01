"""Surveille app/data : chaque nouveau dossier `lot*` (ou un labels.csv ajouté/modifié)
déclenche une exécution de la pipeline `fish_mlops_pipeline` pour ce lot.

Confie aussi au DAG `train_models` les entraînements demandés (table train_requests) : depuis le front,
ou par la pipeline d'un lot dont les annotations ont changé.

Le lot n'est marqué « pris en charge » qu'une fois le déclenchement réussi : si Airflow
refuse le déclenchement, le lot sera retenté à la minute suivante.
"""
from __future__ import annotations

import pendulum
from airflow.decorators import dag, task

PIPELINE_DAG_ID = "fish_mlops_pipeline"
TRAIN_DAG_ID = "train_models"


@dag(
    dag_id="lot_watcher",
    schedule="* * * * *",  # toutes les minutes
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    catchup=False,
    max_active_runs=1,
    # Un passage dure quelques secondes : au-delà de 5 min il est figé (ex. blocage setproctitle sur macOS),
    # on le tue pour que les passages suivants reprennent.
    default_args={"execution_timeout": pendulum.duration(minutes=5)},
    tags=["mlops", "watcher"],
    doc_md=__doc__,
)
def lot_watcher():
    @task
    def detecter_et_declencher() -> list[dict]:
        from airflow.api.common.trigger_dag import trigger_dag

        from app.services.health import beat
        from app.services.lots import find_changed_lots, mark_lot_queued

        beat("watcher")  # signe de vie : le site alerte si le watcher se tait plus de 3 min
        triggered = []
        for lot in find_changed_lots():
            run_id = f"{lot['lot']}__{lot['reason']}__{pendulum.now('UTC').format('YYYYMMDDTHHmmss')}"
            trigger_dag(dag_id=PIPELINE_DAG_ID, run_id=run_id,
                        conf={"lot": lot["lot"], "reason": lot["reason"]}, replace_microseconds=False)
            mark_lot_queued(lot)
            print(f"→ {lot['lot']} ({lot['reason']}) : run {run_id}")
            triggered.append({"lot": lot["lot"], "reason": lot["reason"], "run_id": run_id})
        return triggered

    @task
    def declencher_entrainements() -> list[dict]:
        from airflow.api.common.trigger_dag import trigger_dag

        from app.core.database import init_db
        from app.services.train_requests import pending_requests, update_request

        init_db()
        triggered = []
        for req in pending_requests():
            run_id = f"train__{req['id']}__{pendulum.now('UTC').format('YYYYMMDDTHHmmss')}"
            conf = {"request_id": req["id"], "force": req["force"]}
            if req["architectures"]:
                conf["architectures"] = req["architectures"]
            if req.get("lot"):
                conf["lot"] = req["lot"]
            trigger_dag(dag_id=TRAIN_DAG_ID, run_id=run_id, conf=conf, replace_microseconds=False)
            update_request(req["id"], status="queued", airflow_run_id=run_id)
            print(f"→ entraînement {req['architectures'] or 'tous les CNN'} ({req.get('lot') or 'front'}) : run {run_id}")
            triggered.append({"request_id": req["id"], "run_id": run_id})
        return triggered

    detecter_et_declencher()
    declencher_entrainements()


lot_watcher()
