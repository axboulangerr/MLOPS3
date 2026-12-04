"""Page « Logs » du site : logs et traces OpenTelemetry gardés dans SQLite (app/core/telemetry.py)."""
from __future__ import annotations

import json
import os

from fastapi import APIRouter, HTTPException, Query

from app.core import telemetry
from app.core.database import get_conn

router = APIRouter(prefix="/telemetry", tags=["telemetry"])

LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


@router.get("/status")
def status() -> dict:
    """Où part la télémétrie, et ce qui est en base."""
    with get_conn() as conn:
        n_spans = conn.execute("SELECT COUNT(*) FROM telemetry_spans").fetchone()[0]
        n_logs = conn.execute("SELECT COUNT(*) FROM telemetry_logs").fetchone()[0]
        services = sorted({r[0] for r in conn.execute(
            "SELECT DISTINCT service FROM telemetry_logs UNION SELECT DISTINCT service FROM telemetry_spans")})
    return {
        "active": telemetry.configured(),
        "local_store": telemetry.store_enabled(),
        "otlp_endpoint": telemetry.otlp_endpoint(),
        "jaeger_url": os.getenv("JAEGER_UI_URL") or None,
        "n_spans": n_spans,
        "n_logs": n_logs,
        "services": services,
    }


@router.get("/logs")
def logs(level: str | None = Query(None, description="niveau minimal : INFO, WARNING, ERROR"),
         service: str | None = None, lot: str | None = None, q: str | None = None,
         trace_id: str | None = None, after_id: int | None = Query(None, description="suivi : lignes plus récentes"),
         limit: int = Query(200, le=1000)) -> list[dict]:
    where, args = [], []
    if level and level.upper() in LEVELS:
        where.append(f"level IN ({', '.join('?' * len(LEVELS[LEVELS.index(level.upper()):]))})")
        args += LEVELS[LEVELS.index(level.upper()):]
    for col, val in (("service", service), ("lot", lot), ("trace_id", trace_id)):
        if val:
            where.append(f"{col} = ?")
            args.append(val)
    if q:
        where.append("(message LIKE ? OR logger LIKE ?)")
        args += [f"%{q}%", f"%{q}%"]
    if after_id:
        where.append("id > ?")
        args.append(after_id)
    sql = "SELECT * FROM telemetry_logs" + (f" WHERE {' AND '.join(where)}" if where else "")
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql + " ORDER BY id DESC LIMIT ?", (*args, limit))]


@router.get("/traces")
def traces(service: str | None = None, lot: str | None = None, errors_only: bool = False,
           limit: int = Query(100, le=500)) -> list[dict]:
    """Traces récentes : leur span racine, le nombre de spans et de logs, et si l'une a échoué."""
    where, args = ["s.parent_span_id IS NULL"], []
    if service:
        where.append("s.service = ?")
        args.append(service)
    if lot:
        where.append("s.lot = ?")
        args.append(lot)
    if errors_only:
        where.append("EXISTS (SELECT 1 FROM telemetry_spans e WHERE e.trace_id = s.trace_id AND e.status = 'error')")
    sql = f"""
        SELECT s.*,
               (SELECT COUNT(*) FROM telemetry_spans c WHERE c.trace_id = s.trace_id) AS n_spans,
               (SELECT COUNT(*) FROM telemetry_logs l WHERE l.trace_id = s.trace_id) AS n_logs,
               EXISTS (SELECT 1 FROM telemetry_spans e WHERE e.trace_id = s.trace_id AND e.status = 'error') AS has_error
        FROM telemetry_spans s WHERE {' AND '.join(where)}
        ORDER BY s.start_time DESC LIMIT ?"""
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(sql, (*args, limit))]
    for r in rows:
        r["attributes"] = json.loads(r["attributes"] or "{}")
        r["has_error"] = bool(r["has_error"])
    return rows


@router.get("/traces/{trace_id}")
def trace_detail(trace_id: str) -> dict:
    """Tous les spans d'une trace (chronologie) et les logs émis pendant celle-ci."""
    with get_conn() as conn:
        spans = [dict(r) for r in conn.execute(
            "SELECT * FROM telemetry_spans WHERE trace_id = ? ORDER BY start_time", (trace_id,))]
        logs_ = [dict(r) for r in conn.execute(
            "SELECT * FROM telemetry_logs WHERE trace_id = ? ORDER BY id", (trace_id,))]
    if not spans and not logs_:
        raise HTTPException(404, "trace inconnue")
    for s in spans:
        s["attributes"] = json.loads(s["attributes"] or "{}")
    return {"trace_id": trace_id, "spans": spans, "logs": logs_}
