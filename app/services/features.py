"""Étape « Stockage du DC SQLite » : un CNN gelé extrait les caractéristiques de chaque image.

Stocké par image : embedding 512-d (ResNet-18 ImageNet) + statistiques simples
(luminosité, contraste, taux d'encre, densité de contours) utilisées par Evidently.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageFilter

from app.core.config import Settings, get_settings
from app.core.database import get_conn, utcnow
from app.core.logging import get_logger

log = get_logger(__name__)


def image_stats(path: str) -> dict[str, float]:
    with Image.open(path) as im:
        gray = im.convert("L")
    arr = np.asarray(gray, dtype=np.float32) / 255.0
    edges = np.asarray(gray.filter(ImageFilter.FIND_EDGES), dtype=np.float32) / 255.0
    return {
        "brightness": float(arr.mean()),
        "contrast": float(arr.std()),
        "ink_ratio": float((arr < 0.5).mean()),
        "edge_density": float((edges > 0.25).mean()),
    }


def to_blob(vec: np.ndarray) -> bytes:
    return np.asarray(vec, dtype=np.float32).tobytes()


def from_blob(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float32)


def extract_lot_features(lot: str, settings: Settings | None = None, batch_size: int = 32) -> dict:
    import torch

    from app.core.device import resolve_device
    from app.models.cnn import FeatureExtractor
    from app.services.dataset import build_transform, load_image

    s = settings or get_settings()
    torch.set_num_threads(s.torch_threads)
    dev = resolve_device()
    with get_conn(s.db_path) as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                """SELECT i.id, i.path FROM images i LEFT JOIN image_features f ON f.image_id = i.id
                   WHERE i.lot=? AND f.image_id IS NULL ORDER BY i.id""",
                (lot,),
            )
        ]
    if not rows:
        log.info("features %s : déjà calculées", lot)
        return {"lot": lot, "n_computed": 0}

    extractor = FeatureExtractor().to(dev)
    tf = build_transform(train=False, settings=s)
    n = 0
    for start in range(0, len(rows), batch_size):
        batch = rows[start : start + batch_size]
        x = torch.stack([tf(load_image(r["path"])) for r in batch]).to(dev)
        emb = extractor(x).cpu().numpy()
        ts = utcnow()
        with get_conn(s.db_path) as conn:
            for r, e in zip(batch, emb):
                st = image_stats(r["path"])
                conn.execute(
                    """INSERT OR REPLACE INTO image_features(image_id, backbone, dim, embedding, brightness, contrast,
                           ink_ratio, edge_density, computed_at) VALUES (?,?,?,?,?,?,?,?,?)""",
                    (r["id"], extractor.name, len(e), to_blob(e), st["brightness"], st["contrast"],
                     st["ink_ratio"], st["edge_density"], ts),
                )
                n += 1
    log.info("features %s : %d images", lot, n)
    return {"lot": lot, "n_computed": n, "backbone": extractor.name}


def load_embeddings(where: str, args: tuple = (), settings: Settings | None = None) -> tuple[list[dict], np.ndarray]:
    """Charge (lignes, matrice d'embeddings) pour les images filtrées par `where` (clause sur i.*)."""
    s = settings or get_settings()
    with get_conn(s.db_path) as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                f"""SELECT i.id, i.lot, i.filename, i.labeled, i.split, f.embedding, f.brightness, f.contrast,
                           f.ink_ratio, f.edge_density
                    FROM images i JOIN image_features f ON f.image_id = i.id WHERE {where} ORDER BY i.id""",
                args,
            )
        ]
    if not rows:
        return [], np.zeros((0, 0), dtype=np.float32)
    mat = np.stack([from_blob(r.pop("embedding")) for r in rows])
    return rows, mat
