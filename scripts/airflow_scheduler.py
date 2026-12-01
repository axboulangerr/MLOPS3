"""Lance `airflow scheduler` en local (macOS) avec des processus créés par fork.

Sur macOS, Python crée les sous-processus en « spawn » par défaut. Le LocalExecutor d'Airflow 2.10 utilise
`multiprocessing.Process` sans contexte explicite (le réglage `core.mp_start_method` ne s'applique pas à lui) :
ses workers plantent au démarrage ('QueuedLocalWorker' object has no attribute 'wrapper') et les tâches
restent en file sans jamais s'exécuter. On impose donc « fork » avant de démarrer Airflow.
Usage : python scripts/airflow_scheduler.py  (mêmes arguments que `airflow scheduler`)
"""
import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.set_start_method("fork", force=True)
    from airflow.__main__ import main

    sys.argv = ["airflow", "scheduler", *sys.argv[1:]]
    main()
