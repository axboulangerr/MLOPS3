from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException

from app.core.attributes import ATTRIBUTES
from app.core.config import get_settings
from app.core.database import get_conn
from app.schemas.api import AnnotationPayload, AnnotationSaved
from app.services.annotation import save_annotations

router = APIRouter(prefix="/annotations", tags=["annotations"])

LOT_RE = re.compile(r"^[A-Za-z0-9_\-]+$")


@router.get("/schema")
def schema() -> dict[str, int]:
    return ATTRIBUTES


@router.get("/pending")
def pending(lot: str | None = None) -> list[dict]:
    q = """SELECT a.id, a.lot, a.image_id, i.filename, a.priority, a.reason, a.created_at
           FROM annotation_requests a JOIN images i ON i.id=a.image_id WHERE a.status='pending'"""
    args: tuple = ()
    if lot:
        q += " AND a.lot=?"
        args = (lot,)
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(q + " ORDER BY a.priority DESC", args)]


@router.post("/{lot}", response_model=AnnotationSaved)
def annotate(lot: str, payload: AnnotationPayload) -> AnnotationSaved:
    s = get_settings()
    if not LOT_RE.match(lot) or not (s.data_dir / lot).is_dir():
        raise HTTPException(404, f"lot {lot} introuvable")
    unknown = [f for f in payload.labels if not (s.data_dir / lot / f).is_file() or "/" in f]
    if unknown:
        raise HTTPException(422, f"fichiers inconnus dans {lot}: {unknown[:5]}")
    path = save_annotations(lot, payload.labels, s)
    with get_conn() as conn:
        conn.execute(
            """UPDATE annotation_requests SET status='submitted'
               WHERE lot=? AND image_id IN (SELECT id FROM images WHERE lot=? AND filename IN ({}))""".format(
                ",".join("?" * len(payload.labels))), (lot, lot, *payload.labels))
    return AnnotationSaved(lot=lot, n_saved=len(payload.labels), labels_path=path,
                           message="labels.csv mis à jour : le watcher Airflow relancera la pipeline sous ~1 min")
