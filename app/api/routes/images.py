"""Parcours des images stockées en base, annotées ou non."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, Response

from app.core.attributes import ATTRIBUTE_NAMES
from app.core.config import get_settings
from app.core.database import get_conn

router = APIRouter(prefix="/images", tags=["images"])

_COLS = ", ".join(f"i.{a}" for a in ATTRIBUTE_NAMES)


def _champion_predictions(conn, image_ids: list[int]) -> dict[int, dict]:
    champ = conn.execute("SELECT id FROM models WHERE is_champion=1 LIMIT 1").fetchone()
    if not champ or not image_ids:
        return {}
    out: dict[int, dict] = {}
    q = f"""SELECT image_id, attribute, predicted, confidence FROM predictions
            WHERE model_id=? AND image_id IN ({",".join("?" * len(image_ids))})"""
    for p in conn.execute(q, (champ["id"], *image_ids)):
        out.setdefault(p["image_id"], {})[p["attribute"]] = {"value": p["predicted"], "confidence": p["confidence"]}
    return out


def _shape(row: dict, preds: dict[int, dict]) -> dict:
    row["labels"] = {a: row.pop(a) for a in ATTRIBUTE_NAMES} if row["labeled"] else None
    for a in ATTRIBUTE_NAMES:
        row.pop(a, None)
    row["labeled"] = bool(row["labeled"])
    row["predictions"] = preds.get(row["id"])
    return row


@router.get("")
def list_images(
    lot: Optional[str] = None,
    labeled: Optional[bool] = None,
    split: Optional[str] = Query(None, pattern="^(train|val)$"),
    novel: Optional[bool] = None,
    limit: int = Query(48, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict:
    where, args = ["1=1"], []
    if lot:
        where.append("i.lot=?")
        args.append(lot)
    if labeled is not None:
        where.append("i.labeled=?")
        args.append(int(labeled))
    if split:
        where.append("i.split=?")
        args.append(split)
    if novel is not None:
        where.append("COALESCE(c.is_novel, 0)=?")
        args.append(int(novel))
    base = f"""FROM images i LEFT JOIN semantic_comparisons c ON c.image_id=i.id
               LEFT JOIN image_files f ON f.image_id=i.id WHERE {" AND ".join(where)}"""
    with get_conn() as conn:
        total = conn.execute(f"SELECT COUNT(*) {base}", args).fetchone()[0]
        rows = [dict(r) for r in conn.execute(
            f"""SELECT i.id, i.lot, i.filename, i.split, i.labeled, i.width, i.height, {_COLS},
                       c.max_similarity, c.is_novel, f.size AS stored_bytes
                {base} ORDER BY i.lot, i.filename LIMIT ? OFFSET ?""", (*args, limit, offset))]
        preds = _champion_predictions(conn, [r["id"] for r in rows])
        stats = conn.execute(
            """SELECT COUNT(*) AS n, SUM(labeled) AS n_labeled,
                      (SELECT COUNT(*) FROM image_files) AS n_stored FROM images""").fetchone()
    return {"total": total, "offset": offset, "limit": limit, "items": [_shape(r, preds) for r in rows],
            "stats": dict(stats)}


@router.get("/{image_id}")
def image_detail(image_id: int) -> dict:
    with get_conn() as conn:
        row = conn.execute(
            f"""SELECT i.id, i.lot, i.filename, i.split, i.labeled, i.width, i.height, i.sha256, i.ingested_at, {_COLS},
                       c.max_similarity, c.centroid_similarity, c.is_novel, c.nearest_image_id,
                       a.status AS annotation_status, a.priority AS annotation_priority, a.reason AS annotation_reason,
                       f.size AS stored_bytes
                FROM images i LEFT JOIN semantic_comparisons c ON c.image_id=i.id
                LEFT JOIN annotation_requests a ON a.image_id=i.id
                LEFT JOIN image_files f ON f.image_id=i.id WHERE i.id=?""", (image_id,)).fetchone()
        if not row:
            raise HTTPException(404, "image inconnue")
        row = dict(row)
        preds = _champion_predictions(conn, [image_id])
        if row["nearest_image_id"]:
            nn = conn.execute("SELECT lot, filename FROM images WHERE id=?", (row["nearest_image_id"],)).fetchone()
            row["nearest"] = dict(nn) if nn else None
    from app.core.candidates import SCRATCH_DEFAULTS

    s = get_settings()
    row["preprocess"] = {"recipe": SCRATCH_DEFAULTS.get("preprocess"),
                         "height": s.image_height, "width": s.image_width}
    return _shape(row, preds)


@router.get("/{image_id}/attention")
def image_attention(image_id: int, arch: str, attribute: str) -> dict:
    """Carte d'attention (Grad-CAM) d'un CNN pour un attribut de cette image."""
    from app.services.attention import attention_map

    try:
        return attention_map(image_id, arch, attribute)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.get("/{image_id}/file")
def image_file(image_id: int):
    """Sert l'image depuis SQLite (image_files) ; repli sur le fichier du lot."""
    with get_conn() as conn:
        blob = conn.execute("SELECT mime, data FROM image_files WHERE image_id=?", (image_id,)).fetchone()
        row = conn.execute("SELECT path FROM images WHERE id=?", (image_id,)).fetchone()
    if blob:
        return Response(content=blob["data"], media_type=blob["mime"],
                        headers={"Cache-Control": "public, max-age=3600"})
    if not row:
        raise HTTPException(404, "image inconnue")
    path = Path(row["path"]).resolve()
    if get_settings().data_dir.resolve() not in path.parents or not path.exists():
        raise HTTPException(404, "fichier indisponible")
    return FileResponse(path)


def _image_bytes(image_id: int) -> bytes:
    """Octets de l'image d'origine : base d'abord, fichier du lot en repli."""
    with get_conn() as conn:
        blob = conn.execute("SELECT data FROM image_files WHERE image_id=?", (image_id,)).fetchone()
        row = conn.execute("SELECT path FROM images WHERE id=?", (image_id,)).fetchone()
    if blob:
        return blob["data"]
    if not row:
        raise HTTPException(404, "image inconnue")
    path = Path(row["path"]).resolve()
    if get_settings().data_dir.resolve() not in path.parents or not path.exists():
        raise HTTPException(404, "fichier indisponible")
    return path.read_bytes()


@router.get("/{image_id}/preprocessed")
def image_preprocessed(
    image_id: int,
    recipe: Optional[str] = Query(None, description="nom de recette ; par défaut celle des candidats"),
    inverted: bool = Query(False, description="true : pixels inversés, telle que le CNN la reçoit"),
):
    """Image normalisée : le résultat exact du prétraitement appliqué avant les CNN.

    `inverted=true` ajoute l'inversion faite côté tenseur (build_transform), donc fond noir
    et poisson clair : c'est littéralement ce que le réseau voit.
    """
    import cv2
    import numpy as np

    from app.core.candidates import SCRATCH_DEFAULTS
    from app.services.preprocessing import RECIPES, apply_recipe

    default = SCRATCH_DEFAULTS.get("preprocess")
    name = recipe or (default if default in RECIPES else RECIPES[0])
    if name not in RECIPES:
        raise HTTPException(422, f"recette inconnue : {name} (attendu {', '.join(RECIPES)})")

    raw = _image_bytes(image_id)
    img = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise HTTPException(422, "image illisible")

    s = get_settings()
    out = apply_recipe(img, name, (s.image_height, s.image_width))
    if inverted:
        out = 255 - out
    ok, png = cv2.imencode(".png", out)
    if not ok:
        raise HTTPException(500, "encodage PNG impossible")
    return Response(content=png.tobytes(), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=3600", "X-Preprocess-Recipe": name})
