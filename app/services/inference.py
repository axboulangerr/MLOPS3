"""Étape « Inférence / Prédiction en production » avec le modèle champion."""
from __future__ import annotations

import threading

import numpy as np

from app.core.attributes import ATTRIBUTE_NAMES
from app.core.config import Settings, get_settings
from app.core.database import get_conn, utcnow
from app.core.logging import get_logger
from app.services.dataset import lot_rows
from app.services.selection import get_champion

log = get_logger(__name__)

_cache: dict[int, object] = {}
_lock = threading.Lock()


def load_champion_model(settings: Settings | None = None):
    """Charge (et met en cache) le champion courant ; renvoie (modèle, ligne SQLite) ou (None, None)."""
    from app.models.cnn import build_from_checkpoint

    champion = get_champion(settings)
    if not champion:
        return None, None
    with _lock:
        if champion["id"] not in _cache:
            _cache.clear()
            _cache[champion["id"]], _ = build_from_checkpoint(champion["checkpoint_path"])
        return _cache[champion["id"]], champion


def format_predictions(probas: dict[str, np.ndarray], i: int) -> dict[str, dict]:
    return {a: {"value": int(probas[a][i].argmax()), "confidence": float(probas[a][i].max())} for a in ATTRIBUTE_NAMES}


def predict_lot(lot: str, settings: Settings | None = None) -> dict:
    from app.services.training import predict_proba

    s = settings or get_settings()
    model, champion = load_champion_model(s)
    if model is None:
        log.warning("inférence %s : aucun modèle champion (lot étiqueté requis pour le 1er entraînement)", lot)
        return {"lot": lot, "n_predicted": 0, "model_id": None}
    rows = lot_rows(lot, s)
    probas = predict_proba(model, rows, s)
    ts = utcnow()
    confidences = []
    with get_conn(s.db_path) as conn:
        for i, r in enumerate(rows):
            for a, p in format_predictions(probas, i).items():
                confidences.append(p["confidence"])
                conn.execute(
                    """INSERT OR REPLACE INTO predictions(image_id, model_id, attribute, predicted, confidence,
                           created_at) VALUES (?,?,?,?,?,?)""",
                    (r["id"], champion["id"], a, p["value"], p["confidence"], ts),
                )
        conn.execute("UPDATE lots SET status=CASE WHEN status='awaiting_annotation' THEN status ELSE 'predicted' END,"
                     " updated_at=? WHERE name=?", (ts, lot))
    summary = {"lot": lot, "n_predicted": len(rows), "model_id": champion["id"],
               "architecture": champion["architecture"],
               "mean_confidence": round(float(np.mean(confidences)), 4) if confidences else None}
    log.info("inférence %s", summary)
    return summary


def predict_image(image, settings: Settings | None = None) -> dict:
    """Prédiction pour une image PIL (utilisé par l'API)."""
    import torch

    from app.services.dataset import build_transform

    s = settings or get_settings()
    model, champion = load_champion_model(s)
    if model is None:
        raise RuntimeError("Aucun modèle champion disponible")
    pre = getattr(model, "preprocess", "rgb")
    if pre == "rgb":
        inp = image.convert("RGB")
    elif pre == "gray":
        inp = image.convert("L")
    else:
        from app.services.preprocessing import preprocess_pil

        inp = preprocess_pil(image, (s.image_height, s.image_width))
    x = build_transform(False, s, preprocess=pre)(inp).unsqueeze(0)
    with torch.no_grad():
        logits = model(x)
    probas = {a: torch.softmax(logits[a], dim=1).numpy() for a in ATTRIBUTE_NAMES}
    return {"model_id": champion["id"], "architecture": champion["architecture"],
            "predictions": format_predictions(probas, 0)}
