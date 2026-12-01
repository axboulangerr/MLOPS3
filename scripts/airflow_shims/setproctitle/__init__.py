"""Remplaçant sans effet de `setproctitle`, pour Airflow en local sur macOS (scripts/run_local.sh).

Airflow renomme chaque processus (« airflow task runner: … ») avec setproctitle. Sur macOS, ce renommage
appelle LaunchServices (_LSSetApplicationInformationItem) et l'appel reste parfois bloqué pour toujours :
la tâche ne démarre jamais et bloque son DAG (watcher figé, train_models figé sur choix_meilleur_modele).
Épingler setproctitle 1.3.2 ne suffit pas. Ce module, placé avant site-packages dans PYTHONPATH, garde
les noms de processus par défaut et supprime le blocage.
"""
_title = ""


def setproctitle(title: str) -> None:
    global _title
    _title = title


def getproctitle() -> str:
    return _title


def setthreadtitle(title: str) -> None:
    pass


def getthreadtitle() -> str:
    return ""
