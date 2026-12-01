"""Santé de la pipeline : la détecter figée avant que quelqu'un s'en étonne.

Chaque composant laisse un signe de vie dans la table `heartbeats` :
- `watcher`     : le DAG lot_watcher, à chaque passage (toutes les minutes) ;
- `train:<cnn>` : chaque entraînement, à chaque époque (numéro, total, début), effacé à la fin.

`pipeline_health()` en déduit un état lisible par le site :
- watcher silencieux depuis plus de WATCHER_LATE minutes  → « bloqué » (plus aucun lot ne serait détecté),
  sauf pendant un entraînement qui donne signe de vie : en local sans PostgreSQL, Airflow (exécuteur séquentiel,
  base SQLite) n'exécute qu'une tâche à la fois, le watcher est donc « en pause » le temps de l'entraînement
  (avec LocalExecutor, il continue de tourner) ;
- entraînement sans nouvelle époque depuis STALL_FACTOR × durée moyenne d'une époque (et au moins
  STALL_MIN minutes) → « bloqué » ; plus de SLOW_FACTOR × sa durée habituelle → « anormalement long ».
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from app.core.config import Settings, get_settings
from app.core.database import get_conn, utcnow

WATCHER_LATE = 10      # minutes (les autres étapes longues occupent aussi l'exécuteur séquentiel)
STALL_FACTOR = 5
STALL_MIN = 10         # minutes
SLOW_FACTOR = 2.0


def beat(name: str, details: dict | None = None, settings: Settings | None = None) -> None:
    s = settings or get_settings()
    with get_conn(s.db_path) as conn:
        conn.execute("INSERT INTO heartbeats(name, at, details) VALUES (?,?,?) "
                     "ON CONFLICT(name) DO UPDATE SET at=excluded.at, details=excluded.details",
                     (name, utcnow(), json.dumps(details or {})))


def clear(name: str, settings: Settings | None = None) -> None:
    s = settings or get_settings()
    with get_conn(s.db_path) as conn:
        conn.execute("DELETE FROM heartbeats WHERE name=?", (name,))


def _minutes_since(ts: str, now: datetime) -> float:
    return (now - datetime.strptime(ts, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)).total_seconds() / 60


def pipeline_health(settings: Settings | None = None, now: datetime | None = None) -> dict:
    s = settings or get_settings()
    now = now or datetime.now(timezone.utc)
    with get_conn(s.db_path) as conn:
        beats = {r["name"]: dict(r) for r in conn.execute("SELECT * FROM heartbeats")}
        last_model = {r["architecture"]: r["at"] for r in conn.execute(
            "SELECT architecture, MAX(created_at) AS at FROM models GROUP BY architecture")}
        usual = {r["architecture"]: r["t"] for r in conn.execute(
            "SELECT architecture, AVG(train_seconds) AS t FROM (SELECT architecture, train_seconds FROM models "
            "WHERE train_seconds IS NOT NULL ORDER BY id DESC LIMIT 30) GROUP BY architecture")}

    issues = []
    trainings = []
    for name, b in beats.items():
        if not name.startswith("train:"):
            continue
        d = json.loads(b["details"] or "{}")
        arch, epoch, epochs = name[6:], d.get("epoch", 0), d.get("epochs") or 1
        if last_model.get(arch) and last_model[arch] >= d.get("started_at", b["at"]):
            continue  # signe de vie périmé : un modèle de ce CNN a été enregistré depuis le début de cet entraînement
        elapsed = _minutes_since(d.get("started_at", b["at"]), now)
        silent = _minutes_since(b["at"], now)
        per_epoch = elapsed / max(epoch, 1)
        expected = (usual.get(arch) or 0) / 60
        t = {"arch": arch, "epoch": epoch, "epochs": epochs, "elapsed_min": round(elapsed, 1),
             "silent_min": round(silent, 1), "expected_min": round(expected, 1) if expected else None}
        if silent > max(STALL_MIN, STALL_FACTOR * per_epoch):
            t["state"] = "blocked"
            issues.append(f"Entraînement de {arch} figé : aucune époque depuis {silent:.0f} min (époque {epoch}/{epochs})")
        elif expected and elapsed > SLOW_FACTOR * expected:
            t["state"] = "slow"
            issues.append(f"Entraînement de {arch} anormalement long : {elapsed:.0f} min pour {expected:.0f} min "
                          "d'habitude (Mac en veille ?)")
        else:
            t["state"] = "ok"
        trainings.append(t)

    w = beats.get("watcher")
    watcher = {"last_seen": w["at"] if w else None, "minutes_ago": round(_minutes_since(w["at"], now), 1) if w else None}
    training_alive = any(t["state"] != "blocked" for t in trainings)
    if w is None:
        watcher["state"] = "paused" if training_alive else "unknown"
    elif watcher["minutes_ago"] <= WATCHER_LATE:
        watcher["state"] = "ok"
    elif training_alive:
        watcher["state"] = "paused"  # attend la fin de l'entraînement (une tâche à la fois)
    else:
        watcher["state"] = "blocked"
        issues.append(f"Le watcher ne s'est pas manifesté depuis {watcher['minutes_ago']:.0f} min : "
                      "les nouveaux lots ne sont plus détectés")

    states = [watcher["state"], *(t["state"] for t in trainings)]
    state = "blocked" if "blocked" in states else "slow" if "slow" in states else (
        "unknown" if watcher["state"] == "unknown" else "ok")  # « paused » reste un état normal
    return {"state": state, "watcher": watcher, "trainings": trainings, "issues": issues, "checked_at": utcnow()}
