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


@router.get("/events")
def events(lot: str | None = None, limit: int = 100) -> list[dict]:
    q, args = "SELECT * FROM pipeline_events", ()
    if lot:
        q, args = q + " WHERE lot=?", (lot,)
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(q + " ORDER BY id DESC LIMIT ?", (*args, limit))]
