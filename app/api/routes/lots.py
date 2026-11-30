from __future__ import annotations

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import Response

from app.core.attributes import ATTRIBUTE_NAMES
from app.core.database import get_conn

router = APIRouter(tags=["lots"])


@router.get("/lots")
def list_lots() -> list[dict]:
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            """SELECT l.*,
                      (SELECT COUNT(*) FROM annotation_requests a WHERE a.lot=l.name AND a.status='pending')
                          AS pending_annotations,
                      (SELECT COUNT(*) FROM semantic_comparisons c WHERE c.lot=l.name AND c.is_novel=1) AS n_novel,
                      (SELECT d.drift_share FROM drift_reports d WHERE d.lot=l.name ORDER BY d.id DESC LIMIT 1)
                          AS drift_share,
                      (SELECT d.dataset_drift FROM drift_reports d WHERE d.lot=l.name ORDER BY d.id DESC LIMIT 1)
                          AS dataset_drift
               FROM lots l ORDER BY l.name""")]


@router.post("/lots/upload", status_code=201)
async def upload_lot(file: UploadFile = File(...)) -> dict:
    """Ajoute un lot depuis une archive zip ; le watcher Airflow lance ensuite la pipeline."""
    from app.services.upload import UploadError, import_lot_zip

    raw = await file.read()
    try:
        return import_lot_zip(raw, file.filename)
    except UploadError as e:
        raise HTTPException(status_code=409 if "existe déjà" in str(e) else 422, detail=str(e)) from e


@router.get("/lots/annotation-plan")
def annotation_plan() -> dict:
    from app.services.annotation_plan import plan_annotations

    return plan_annotations()


@router.get("/lots/similarity")
def lots_similarity() -> dict:
    from app.services.similarity import lot_similarity_matrix

    return lot_similarity_matrix()


@router.get("/lots/{lot}/images")
def lot_images(lot: str) -> list[dict]:
    with get_conn() as conn:
        champ = conn.execute("SELECT id FROM models WHERE is_champion=1 LIMIT 1").fetchone()
        rows = [dict(r) for r in conn.execute(
            """SELECT i.id, i.filename, i.split, i.labeled, {cols}, c.max_similarity, c.is_novel,
                      a.priority, a.status AS annotation_status
               FROM images i
               LEFT JOIN semantic_comparisons c ON c.image_id=i.id
               LEFT JOIN annotation_requests a ON a.image_id=i.id
               WHERE i.lot=? ORDER BY COALESCE(a.priority, 0) DESC, i.filename""".format(
                cols=", ".join(f"i.{a}" for a in ATTRIBUTE_NAMES)), (lot,))]
        if not rows:
            raise HTTPException(404, f"lot {lot} inconnu")
        preds: dict[int, dict] = {}
        if champ:
            for p in conn.execute(
                """SELECT p.image_id, p.attribute, p.predicted, p.confidence FROM predictions p
                   JOIN images i ON i.id=p.image_id WHERE i.lot=? AND p.model_id=?""", (lot, champ["id"])):
                preds.setdefault(p["image_id"], {})[p["attribute"]] = {"value": p["predicted"],
                                                                      "confidence": p["confidence"]}
    for r in rows:
        r["labels"] = {a: r.pop(a) for a in ATTRIBUTE_NAMES}
        r["predictions"] = preds.get(r["id"])
    return rows


@router.post("/lots/{lot}/predict")
def predict_lot_csv(lot: str):
    """Prédit toutes les images du lot avec le champion et renvoie un CSV à télécharger."""
    from app.services.inference import predictions_csv

    with get_conn() as conn:
        if not conn.execute("SELECT 1 FROM images WHERE lot=? LIMIT 1", (lot,)).fetchone():
            raise HTTPException(404, f"lot {lot} inconnu ou sans images")
    try:
        content, summary = predictions_csv(lot)
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))
    filename = f"predictions_{lot}_{summary['model'].replace(' ', '_')}.csv"
    return Response(content, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"',
                             "X-Model": summary["model"], "X-Rows": str(summary["n_rows"]),
                             "Access-Control-Expose-Headers": "Content-Disposition, X-Model, X-Rows"})
