"""Déblocage de la pipeline (bouton « Débloquer » du site).

Une tâche Airflow peut rester « running » sans plus rien faire : processus figé (macOS : LaunchServices,
mise en veille), ou tâche tuée sans avoir effacé son signe de vie. `pipeline_health` le détecte ; ici on
agit sur ce qu'il signale, via l'API REST d'Airflow :

- watcher figé                → ses tâches en cours passent en « failed » : Airflow tue le processus bloqué
                                et le passage suivant (chaque minute) reprend ;
- entraînement figé           → sa tâche `train_cnn` passe en « failed » : les autres CNN continuent
                                (enregistrement et choix du champion en ALL_DONE), son signe de vie est effacé ;
- signe de vie sans tâche     → simplement effacé (entraînement déjà mort, ou terminé sans nettoyer).

Rien n'est touché quand la pipeline n'est pas bloquée : un entraînement seulement lent (Mac en veille)
continue normalement.
"""
from __future__ import annotations

import base64
import json
import urllib.error
import urllib.parse
import urllib.request

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.services.health import clear, pipeline_health

log = get_logger(__name__)


class AirflowError(RuntimeError):
    pass


def _call(s: Settings, method: str, path: str, body: dict | None = None) -> dict:
    token = base64.b64encode(f"{s.airflow_user}:{s.airflow_password}".encode()).decode()
    req = urllib.request.Request(
        s.airflow_api_url.rstrip("/") + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Basic {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as res:
            return json.loads(res.read() or b"{}")
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:300]
        raise AirflowError(f"Airflow a refusé {method} {path} ({e.code}) : {detail}") from e
    except urllib.error.URLError as e:
        raise AirflowError(f"Airflow injoignable ({s.airflow_api_url}) : {e.reason}") from e


def _running(s: Settings, dag_id: str) -> list[dict]:
    q = urllib.parse.urlencode({"state": "running", "limit": 100})
    return _call(s, "GET", f"/dags/{dag_id}/dagRuns/~/taskInstances?{q}").get("task_instances", [])


def _fail(s: Settings, ti: dict) -> None:
    path = f"/dags/{ti['dag_id']}/dagRuns/{urllib.parse.quote(ti['dag_run_id'], safe='')}/taskInstances/{ti['task_id']}"
    if ti.get("map_index", -1) >= 0:
        path += f"/{ti['map_index']}"
    _call(s, "PATCH", path, {"dry_run": False, "new_state": "failed"})


def _label(ti: dict) -> str:
    return f"{ti['dag_id']}.{ti['task_id']}" + (f"[{ti['map_index']}]" if ti.get("map_index", -1) >= 0 else "")


def _training_arch(s: Settings, ti: dict, cache: dict) -> str | None:
    """CNN d'une tâche train_cnn en cours. Son libellé n'est calculé qu'en fin de tâche : on le retrouve
    par sa position dans la liste produite par `ordre_entrainement` (XCom)."""
    if ti["task_id"] != "train_cnn" or ti.get("map_index", -1) < 0:
        return None
    run = ti["dag_run_id"]
    if run not in cache:
        path = (f"/dags/train_models/dagRuns/{urllib.parse.quote(run, safe='')}/taskInstances/ordre_entrainement"
                "/xcomEntries/return_value?stringify=false")
        try:
            cache[run] = _call(s, "GET", path).get("value") or []
        except AirflowError:
            cache[run] = []
    jobs = cache[run]
    return jobs[ti["map_index"]]["arch"] if ti["map_index"] < len(jobs) else None


def unblock_pipeline(settings: Settings | None = None) -> dict:
    s = settings or get_settings()
    health = pipeline_health(s)
    actions: list[str] = []
    if health["state"] != "blocked":
        return {"state": health["state"], "actions": actions, "message": "La pipeline n'est pas bloquée."}

    if health["watcher"]["state"] == "blocked":
        for ti in _running(s, "lot_watcher"):
            _fail(s, ti)
            actions.append(f"Watcher figé arrêté ({_label(ti)}) : il repart à la minute suivante")
        if not actions:
            actions.append("Watcher silencieux mais aucune tâche en cours : vérifier que le scheduler Airflow tourne")

    stalled = [t["arch"] for t in health["trainings"] if t["state"] == "blocked"]
    if stalled:
        running, cache = _running(s, "train_models"), {}
        for arch in stalled:
            mine = [ti for ti in running if _training_arch(s, ti, cache) == arch]
            for ti in mine:
                _fail(s, ti)
                actions.append(f"Entraînement figé de {arch} arrêté ({_label(ti)}) : les autres CNN continuent")
            clear(f"train:{arch}", s)
            if not mine:
                actions.append(f"Signe de vie périmé de {arch} effacé (aucun entraînement en cours)")

    for a in actions:
        log.info("déblocage : %s", a)
    return {"state": "unblocked", "actions": actions, "message": f"{len(actions)} action(s) effectuée(s)."}
