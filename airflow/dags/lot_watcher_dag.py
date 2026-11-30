"""Surveille app/data : chaque nouveau dossier `lot*` (ou un labels.csv ajouté/modifié)
déclenche une exécution de la pipeline `fish_mlops_pipeline` pour ce lot.

Le lot n'est marqué « pris en charge » qu'une fois le déclenchement réussi : si Airflow
refuse le déclenchement, le lot sera retenté à la minute suivante.
"""
from __future__ import annotations

import pendulum
from airflow.decorators import dag, task

PIPELINE_DAG_ID = "fish_mlops_pipeline"


@dag(
    dag_id="lot_watcher",
    schedule="* * * * *",  # toutes les minutes
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    catchup=False,
    max_active_runs=1,
    tags=["mlops", "watcher"],
    doc_md=__doc__,
)
def lot_watcher():
    @task
    def detecter_et_declencher() -> list[dict]:
        from airflow.api.common.trigger_dag import trigger_dag

        from app.services.lots import find_changed_lots, mark_lot_queued

        triggered = []
        for lot in find_changed_lots():
            run_id = f"{lot['lot']}__{lot['reason']}__{pendulum.now('UTC').format('YYYYMMDDTHHmmss')}"
            trigger_dag(dag_id=PIPELINE_DAG_ID, run_id=run_id,
                        conf={"lot": lot["lot"], "reason": lot["reason"]}, replace_microseconds=False)
            mark_lot_queued(lot)
            print(f"→ {lot['lot']} ({lot['reason']}) : run {run_id}")
            triggered.append({"lot": lot["lot"], "reason": lot["reason"], "run_id": run_id})
        return triggered

    detecter_et_declencher()


lot_watcher()
