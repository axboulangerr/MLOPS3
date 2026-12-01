"""Entraînements à la demande (depuis le front) : un CNN précis ou tous les candidats.

L'API enregistre une demande ; le DAG `lot_watcher` (toutes les minutes) la confie au DAG
`train_models`, qui met à jour son statut. On force l'entraînement : il a lieu même si les
données annotées n'ont pas changé.

La pipeline d'un lot passe aussi par ici (`request_lot_training`) au lieu d'entraîner elle-même :
elle ne reste donc jamais bloquée derrière un entraînement de plusieurs heures.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from app.core.candidates import ARCHITECTURES
from app.core.config import Settings, get_settings
from app.core.database import get_conn, utcnow

ACTIVE = ("pending", "queued", "running")
STALE_AFTER = timedelta(hours=6)  # une demande bloquée au-delà (Airflow arrêté…) n'empêche plus d'en lancer


class TrainRequestError(ValueError):
    pass


def _row(r) -> dict:
    d = dict(r)
    d["architectures"] = json.loads(d["architectures"]) if d["architectures"] else None
    d["result"] = json.loads(d["result"]) if d["result"] else None
    d["force"] = bool(d["force"]) if d.get("force") is not None else True  # anciennes lignes : bouton (forcé)
    return d


def active_request(settings: Settings | None = None) -> dict | None:
    s = settings or get_settings()
    limit = (datetime.now(timezone.utc) - STALE_AFTER).strftime("%Y-%m-%d %H:%M:%S")
    with get_conn(s.db_path) as conn:
        r = conn.execute(
            f"SELECT * FROM train_requests WHERE status IN ({','.join('?' * len(ACTIVE))}) AND updated_at >= ? "
            "ORDER BY id DESC LIMIT 1", (*ACTIVE, limit)).fetchone()
    return _row(r) if r else None


def create_request(architectures: list[str] | None, settings: Settings | None = None) -> dict:
    s = settings or get_settings()
    archs = list(dict.fromkeys(architectures or [])) or None
    unknown = [a for a in archs or [] if a not in ARCHITECTURES]
    if unknown:
        raise TrainRequestError(f"CNN inconnu : {', '.join(unknown)}")
    if archs and set(archs) == set(ARCHITECTURES):
        archs = None
    if active_request(s):
        raise TrainRequestError("Un entraînement est déjà en cours ; attendez qu'il se termine.")
    return _insert(archs, None, True, s)


def request_lot_training(lot: str, force: bool = False, architectures: list[str] | None = None,
                         settings: Settings | None = None) -> dict:
    """Demande d'entraînement émise par la pipeline d'un lot (jamais refusée, jamais bloquante).

    Si une demande non forcée et pas encore démarrée attend déjà, elle couvrira aussi ce lot :
    `prepare_training` regarde l'ensemble des données annotées au moment où l'entraînement commence.
    """
    s = settings or get_settings()
    archs = list(dict.fromkeys(architectures or [])) or None
    if not force and not archs:
        with get_conn(s.db_path) as conn:
            r = conn.execute(
                "SELECT * FROM train_requests WHERE status IN ('pending', 'queued') AND lot IS NOT NULL "
                "AND COALESCE(force, 1)=0 AND architectures IS NULL ORDER BY id DESC LIMIT 1").fetchone()
        if r:
            return {**_row(r), "deduplicated": True}
    return {**_insert(archs, lot, force, s), "deduplicated": False}


def _insert(archs: list[str] | None, lot: str | None, force: bool, s: Settings) -> dict:
    now = utcnow()
    with get_conn(s.db_path) as conn:
        cur = conn.execute(
            "INSERT INTO train_requests(architectures, lot, force, status, created_at, updated_at) "
            "VALUES (?, ?, ?, 'pending', ?, ?)",
            (json.dumps(archs) if archs else None, lot, int(force), now, now))
        rid = cur.lastrowid
    return get_request(rid, s)


def get_request(rid: int, settings: Settings | None = None) -> dict | None:
    s = settings or get_settings()
    with get_conn(s.db_path) as conn:
        r = conn.execute("SELECT * FROM train_requests WHERE id=?", (rid,)).fetchone()
    return _row(r) if r else None


def pending_requests(settings: Settings | None = None) -> list[dict]:
    s = settings or get_settings()
    with get_conn(s.db_path) as conn:
        return [_row(r) for r in conn.execute("SELECT * FROM train_requests WHERE status='pending' ORDER BY id")]


def update_request(rid: int | None, settings: Settings | None = None, **fields) -> None:
    if not rid:
        return
    s = settings or get_settings()
    if "result" in fields and fields["result"] is not None:
        fields["result"] = json.dumps(fields["result"], default=str)
    fields["updated_at"] = utcnow()
    cols = ", ".join(f"{k}=?" for k in fields)
    with get_conn(s.db_path) as conn:
        conn.execute(f"UPDATE train_requests SET {cols} WHERE id=?", (*fields.values(), rid))


def list_requests(limit: int = 5, settings: Settings | None = None) -> list[dict]:
    """Dernières demandes, avec la progression : CNN déjà entraînés dans ce run."""
    s = settings or get_settings()
    with get_conn(s.db_path) as conn:
        rows = [_row(r) for r in conn.execute("SELECT * FROM train_requests ORDER BY id DESC LIMIT ?", (limit,))]
        for r in rows:
            r["trained"] = [dict(m) for m in conn.execute(
                "SELECT architecture, version, val_mean_f1 FROM models WHERE training_run_id=? ORDER BY id",
                (r["training_run_id"],))] if r["training_run_id"] else []
            r["requested"] = r["architectures"] or list(ARCHITECTURES)
    return rows
