"""Étape « Comparaison sémantique img An / Nn ».

An = images déjà connues, Nn = images du nouveau lot. Connues = toutes les images des lots dont un
échantillon a été annoté (hors lot courant) : le plan d'annotation ne fait annoter qu'une partie d'un lot
en considérant que cet échantillon couvre le style du lot entier ; on reste cohérent avec cette hypothèse,
sinon un lot proche de la moitié non annotée d'un lot échantillonné paraîtrait « nouveau » à tort.
Pour chaque image nouvelle : similarité cosinus au plus proche voisin connu et au centroïde.
Seuil de nouveauté = quantile bas des similarités plus-proche-voisin *à l'intérieur* des images annotées
(leave-one-out) : une image est « nouvelle » si elle est plus loin de An que ne le sont
95 % des images annotées entre elles.
"""
from __future__ import annotations

import numpy as np

from app.core.config import Settings, get_settings
from app.core.database import get_conn, utcnow
from app.core.logging import get_logger
from app.services.features import load_embeddings

log = get_logger(__name__)


# Lots dont au moins une image est annotée : leur échantillon annoté couvre tout le lot.
SAMPLED_LOTS = "i.lot IN (SELECT lot FROM images WHERE labeled = 1)"


def novelty_threshold(ref: np.ndarray, quantile: float) -> float:
    if len(ref) < 2:
        return 0.0
    sims = ref @ ref.T
    np.fill_diagonal(sims, -np.inf)
    return float(np.quantile(sims.max(axis=1), quantile))


def compare(new: np.ndarray, ref: np.ndarray, threshold: float) -> dict[str, np.ndarray]:
    sims = new @ ref.T
    nn_idx = sims.argmax(axis=1)
    max_sim = sims[np.arange(len(new)), nn_idx]
    centroid = ref.mean(axis=0)
    centroid /= np.linalg.norm(centroid) + 1e-8
    return {
        "nn_idx": nn_idx,
        "max_sim": max_sim,
        "centroid_sim": new @ centroid,
        "is_novel": max_sim < threshold,
    }


def _coverage(a: np.ndarray, b: np.ndarray, threshold: float) -> tuple[float, float]:
    """Part des images de `a` ayant un voisin proche dans `b` (≥ seuil), et similarité moyenne au plus proche."""
    nn = (a @ b.T).max(axis=1)
    return float((nn >= threshold).mean()), float(nn.mean())


def lot_similarity_matrix(settings: Settings | None = None) -> dict:
    """Score de similarité entre chaque paire de lots, à partir des embeddings CNN.

    recouvrement(A→B) = part des images de A dont le plus proche voisin dans B est aussi proche
    que le sont entre elles 95 % des images de B (même seuil que la détection de nouveauté).
    Le score de la paire est la moyenne des deux sens : 1 = mêmes distributions, 0 = disjointes.
    """
    s = settings or get_settings()
    rows, emb = load_embeddings("1=1", (), s)
    lots = sorted({r["lot"] for r in rows}, key=lambda n: (len(n), n))
    by_lot = {lot: emb[[i for i, r in enumerate(rows) if r["lot"] == lot]] for lot in lots}
    thr = {lot: novelty_threshold(e, s.novelty_quantile) for lot, e in by_lot.items()}

    pairs = []
    for i, a in enumerate(lots):
        for b in lots[i + 1:]:
            cov_ab, sim_ab = _coverage(by_lot[a], by_lot[b], thr[b])
            cov_ba, sim_ba = _coverage(by_lot[b], by_lot[a], thr[a])
            pairs.append({
                "lot_a": a, "lot_b": b,
                "score": round((cov_ab + cov_ba) / 2, 4),
                "coverage_a_in_b": round(cov_ab, 4), "coverage_b_in_a": round(cov_ba, 4),
                "mean_similarity": round((sim_ab + sim_ba) / 2, 4),
            })
    return {"lots": lots, "sizes": {lot: len(e) for lot, e in by_lot.items()}, "pairs": pairs}


def semantic_comparison(lot: str, settings: Settings | None = None) -> dict:
    s = settings or get_settings()
    new_rows, new_emb = load_embeddings("i.lot = ?", (lot,), s)
    ref_rows, ref_emb = load_embeddings(f"i.lot != ? AND {SAMPLED_LOTS}", (lot,), s)
    ts = utcnow()

    if not new_rows:
        return {"lot": lot, "n_images": 0}
    if not ref_rows:
        # Premier lot : rien à quoi comparer, il devient la référence.
        log.info("comparaison %s : aucune référence, lot pris comme référence", lot)
        with get_conn(s.db_path) as conn:
            for r in new_rows:
                conn.execute(
                    """INSERT OR REPLACE INTO semantic_comparisons(image_id, lot, nearest_image_id, max_similarity,
                           centroid_similarity, novelty_threshold, is_novel, computed_at)
                       VALUES (?,?,NULL,NULL,NULL,NULL,0,?)""",
                    (r["id"], lot, ts),
                )
        return {"lot": lot, "n_images": len(new_rows), "reference_size": 0, "n_novel": 0, "novel_share": 0.0}

    labeled = [i for i, r in enumerate(ref_rows) if r["labeled"]]
    thr = novelty_threshold(ref_emb[labeled], s.novelty_quantile)
    res = compare(new_emb, ref_emb, thr)
    with get_conn(s.db_path) as conn:
        for i, r in enumerate(new_rows):
            conn.execute(
                """INSERT OR REPLACE INTO semantic_comparisons(image_id, lot, nearest_image_id, max_similarity,
                       centroid_similarity, novelty_threshold, is_novel, computed_at) VALUES (?,?,?,?,?,?,?,?)""",
                (r["id"], lot, ref_rows[int(res["nn_idx"][i])]["id"], float(res["max_sim"][i]),
                 float(res["centroid_sim"][i]), thr, int(res["is_novel"][i]), ts),
            )
    n_novel = int(res["is_novel"].sum())
    summary = {
        "lot": lot,
        "n_images": len(new_rows),
        "reference_size": len(ref_rows),
        "novelty_threshold": round(thr, 4),
        "mean_max_similarity": round(float(res["max_sim"].mean()), 4),
        "mean_centroid_similarity": round(float(res["centroid_sim"].mean()), 4),
        "n_novel": n_novel,
        "novel_share": round(n_novel / len(new_rows), 4),
    }
    log.info("comparaison sémantique %s", summary)
    return summary
