"""Étape « Inférence / Prédiction en production » avec le modèle champion."""
from __future__ import annotations

import re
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

        inp = preprocess_pil(image, (s.image_height, s.image_width), keep_scale=pre == "fish_crop_inv")
    x = build_transform(False, s, preprocess=pre)(inp).unsqueeze(0)
    with torch.no_grad():
        logits = model(x)
    probas = {a: torch.softmax(logits[a], dim=1).numpy() for a in ATTRIBUTE_NAMES}
    return {"model_id": champion["id"], "architecture": champion["architecture"],
            "predictions": format_predictions(probas, 0)}


def predictions_csv(lot: str, settings: Settings | None = None) -> tuple[str, dict]:
    """Prédit le lot avec le champion actuel et renvoie (CSV, résumé).

    Colonnes : filename + les 7 attributs (même format que labels.csv, réutilisable tel quel),
    puis la confiance de chaque prédiction, puis le modèle utilisé.
    """
    import csv
    import io

    s = settings or get_settings()
    summary = predict_lot(lot, s)
    if not summary.get("model_id"):
        raise RuntimeError("Aucun modèle champion disponible")
    with get_conn(s.db_path) as conn:
        champ = conn.execute("SELECT architecture, version FROM models WHERE id=?", (summary["model_id"],)).fetchone()
        rows = conn.execute(
            """SELECT i.filename, p.attribute, p.predicted, p.confidence FROM predictions p
               JOIN images i ON i.id = p.image_id WHERE i.lot=? AND p.model_id=? ORDER BY i.filename""",
            (lot, summary["model_id"])).fetchall()
    by_file: dict[str, dict] = {}
    for r in rows:
        by_file.setdefault(r["filename"], {})[r["attribute"]] = (r["predicted"], r["confidence"])
    name = re.sub(r"^cnn\d+_", "", champ["architecture"])  # nom affiché : cnn1_vgg → vgg
    model_label = f"{name} v{champ['version']}" if champ["version"] else name

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["filename", *ATTRIBUTE_NAMES, *[f"confiance_{a}" for a in ATTRIBUTE_NAMES], "modele"])
    for fname in sorted(by_file):
        preds = by_file[fname]
        w.writerow([fname, *[preds[a][0] for a in ATTRIBUTE_NAMES],
                    *[f"{preds[a][1]:.4f}" for a in ATTRIBUTE_NAMES], model_label])
    return buf.getvalue(), {**summary, "model": model_label, "n_rows": len(by_file)}
