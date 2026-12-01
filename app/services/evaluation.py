"""Évaluation détaillée d'un modèle sur la validation actuelle : incertitude du score.

- `bootstrap_f1(...)`   : intervalle de confiance à 95 % du F1 macro moyen, par rééchantillonnage des
  images de validation (bootstrap) — sur ~50 images, quelques points d'écart peuvent n'être que du bruit.
- `paired_comparison(a, b)` : probabilité que le modèle a soit meilleur que b, en rééchantillonnant les
  **mêmes** images pour les deux (bootstrap apparié). Sert à ne changer de champion que si l'écart est
  significatif (selection.py).
Les prédictions par image sont calculées une fois par (modèle, jeu de validation) et gardées en mémoire.
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np

from app.core.attributes import ATTRIBUTE_NAMES, ATTRIBUTES
from app.core.config import Settings, get_settings
from app.core.database import get_conn

N_BOOT = 2000


def _model_row(model_id: int, s: Settings) -> dict:
    with get_conn(s.db_path) as conn:
        row = conn.execute("SELECT * FROM models WHERE id=?", (model_id,)).fetchone()
    if not row:
        raise LookupError(f"modèle inconnu : {model_id}")
    return dict(row)


def val_predictions(model_id: int, settings: Settings | None = None) -> tuple[dict, dict, list[int]]:
    """(vraies classes, classes prédites, ids des images) sur la validation actuelle."""
    from app.services.dataset import labeled_rows

    s = settings or get_settings()
    rows = labeled_rows("val", s)
    ids = tuple(r["id"] for r in rows)
    model = _model_row(model_id, s)
    preds = _predict(model["checkpoint_path"], ids, str(s.db_path))
    y = {a: np.array([r[a] for r in rows]) for a in ATTRIBUTE_NAMES}
    return y, preds, list(ids)


@lru_cache(maxsize=64)
def _predict(checkpoint: str, ids: tuple, _db: str) -> dict:
    from app.models.cnn import build_from_checkpoint
    from app.services.training import checkpoint_exists, predict_proba

    if not checkpoint_exists(checkpoint):
        raise LookupError("poids du modèle indisponibles")
    s = get_settings()
    with get_conn(s.db_path) as conn:
        paths = {r["id"]: r["path"] for r in conn.execute(
            f"SELECT id, path FROM images WHERE id IN ({','.join('?' * len(ids))})", ids)}
    net, _ = build_from_checkpoint(checkpoint)
    probas = predict_proba(net, [{"id": i, "path": paths[i]} for i in ids], s)
    return {a: probas[a].argmax(axis=1) for a in ATTRIBUTE_NAMES}


def _weighted_f1(y: np.ndarray, p: np.ndarray, k: int, w: np.ndarray) -> np.ndarray:
    """F1 macro pour chaque ligne de poids `w` (B × n) : bootstrap vectorisé."""
    yt = np.eye(k)[y]           # n × k
    yp = np.eye(k)[p]
    tp = w @ (yt * yp)          # B × k
    true = w @ yt
    pred = w @ yp
    denom = true + pred
    f1 = np.where(denom > 0, 2 * tp / np.maximum(denom, 1e-12), 0.0)
    present = denom > 0         # comme scikit-learn : classes vraies ou prédites dans l'échantillon
    return (f1 * present).sum(axis=1) / np.maximum(present.sum(axis=1), 1)


def _boot_scores(y: dict, p: dict, w: np.ndarray) -> np.ndarray:
    return np.mean([_weighted_f1(y[a], p[a], ATTRIBUTES[a], w) for a in ATTRIBUTE_NAMES], axis=0)


def _weights(n: int, n_boot: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.multinomial(n, np.full(n, 1 / n), size=n_boot).astype(float)


def bootstrap_f1(model_id: int, settings: Settings | None = None, n_boot: int = N_BOOT) -> dict:
    s = settings or get_settings()
    y, p, ids = val_predictions(model_id, s)
    full = float(_boot_scores(y, p, np.ones((1, len(ids))))[0])
    scores = _boot_scores(y, p, _weights(len(ids), n_boot, s.seed))
    return {"model_id": model_id, "n_images": len(ids), "mean_f1": full,
            "ci_low": float(np.quantile(scores, 0.025)), "ci_high": float(np.quantile(scores, 0.975))}


def paired_comparison(model_a: int, model_b: int, settings: Settings | None = None, n_boot: int = N_BOOT) -> dict:
    """P(a meilleur que b) et intervalle de l'écart, sur les mêmes images rééchantillonnées."""
    s = settings or get_settings()
    y, pa, ids = val_predictions(model_a, s)
    _, pb, _ = val_predictions(model_b, s)
    w = _weights(len(ids), n_boot, s.seed)
    diff = _boot_scores(y, pa, w) - _boot_scores(y, pb, w)
    return {"p_better": float((diff > 0).mean()), "p_tie": float((diff == 0).mean()), "diff_mean": float(diff.mean()),
            "diff_low": float(np.quantile(diff, 0.025)), "diff_high": float(np.quantile(diff, 0.975)),
            "n_images": len(ids)}


def uncertainty_latest(settings: Settings | None = None) -> list[dict]:
    """Intervalle de confiance du F1 de la dernière version de chaque CNN candidat (page Performances)."""
    from app.services.attention import latest_versions

    s = settings or get_settings()
    out = []
    for arch, v in latest_versions(s).items():
        try:
            out.append({"architecture": arch, "version": v["version"], **bootstrap_f1(v["id"], s)})
        except LookupError:
            continue
    return out
