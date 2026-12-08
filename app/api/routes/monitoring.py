from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.core.config import get_settings
from app.core.database import get_conn

router = APIRouter(tags=["monitoring"])


@router.get("/drift")
def drift_reports(lot: str | None = None) -> list[dict]:
    q, args = "SELECT * FROM drift_reports", ()
    if lot:
        q, args = q + " WHERE lot=?", (lot,)
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(q + " ORDER BY id DESC", args)]
    for r in rows:
        cols = json.loads(r.pop("details_json") or "{}")
        r["drifted_columns"] = [c for c, v in cols.items() if v.get("drift_detected")]
        r["has_report"] = bool(r.pop("report_path"))
    return rows


@router.get("/drift/{report_id}/report")
def drift_report_html(report_id: int):
    with get_conn() as conn:
        row = conn.execute("SELECT report_path FROM drift_reports WHERE id=?", (report_id,)).fetchone()
    if not row or not row["report_path"]:
        raise HTTPException(404, "rapport indisponible")
    path = Path(row["report_path"]).resolve()
    if get_settings().reports_dir.resolve() not in path.parents or not path.exists():
        raise HTTPException(404, "rapport indisponible")
    return FileResponse(path, media_type="text/html")


@router.get("/alerts")
def alerts(limit: int = 50) -> list[dict]:
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM alerts ORDER BY id DESC LIMIT ?", (limit,))]


@router.post("/alerts/{alert_id}/acknowledge")
def acknowledge_alert(alert_id: int) -> dict:
    """Marque une alerte comme traitée : elle sort du compteur de la sidebar."""
    with get_conn() as conn:
        cur = conn.execute("UPDATE alerts SET acknowledged=1 WHERE id=?", (alert_id,))
    if not cur.rowcount:
        raise HTTPException(404, "alerte inconnue")
    return {"id": alert_id, "acknowledged": True}


@router.get("/events")
def events(lot: str | None = None, limit: int = 100) -> list[dict]:
    q, args = "SELECT * FROM pipeline_events", ()
    if lot:
        q, args = q + " WHERE lot=?", (lot,)
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(q + " ORDER BY id DESC LIMIT ?", (*args, limit))]


@router.get("/logs")
def api_logs(level: str | None = None, q: str | None = None, route: str | None = None,
             limit: int = 200) -> list[dict]:
    """Journal de l'API collecté par OpenTelemetry (mêmes données que la section Grafana).

    `level` filtre à partir d'une sévérité (INFO, WARNING, ERROR), `q` cherche dans le message.
    """
    from app.core.telemetry import SEVERITY_NUMBER

    sql, args = "SELECT * FROM api_logs WHERE 1=1", []
    if level:
        sql += " AND severity_number >= ?"
        args.append(SEVERITY_NUMBER.get(level.upper(), 0))
    if q:
        sql += " AND body LIKE ?"
        args.append(f"%{q}%")
    if route:
        sql += " AND http_route = ?"
        args.append(route)
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(sql + " ORDER BY id DESC LIMIT ?", (*args, min(limit, 2000)))]
    for r in rows:
        r["attributes"] = json.loads(r["attributes"]) if r["attributes"] else {}
    return rows


@router.get("/pipeline/health")
def pipeline_health() -> dict:
    """État de la pipeline (watcher, entraînements en cours) : ok, slow, blocked ou unknown."""
    from app.services.health import pipeline_health as health

    return health()


@router.post("/pipeline/unblock")
def pipeline_unblock() -> dict:
    """Débloque la pipeline : arrête les tâches Airflow figées signalées par /pipeline/health."""
    from app.services.unblock import AirflowError, unblock_pipeline

    try:
        return unblock_pipeline()
    except AirflowError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
