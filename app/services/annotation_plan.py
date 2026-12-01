"""Plan d'annotation sous budget : combien d'images faire annoter dans chaque lot ?

Contraintes :
- budget de ANNOTATION_BUDGET images (500), sans compter les lots de référence (ANNOTATION_FREE_LOTS = lot0) ;
- environ EXPECTED_LOTS lots au total ;
- on choisit *combien* d'images annoter dans un lot, pas *lesquelles* : l'échantillon est quelconque.

Méthode :
1. Couvert = embeddings CNN de tous les lots dont un échantillon est annoté (l'hypothèse de l'étape 3 :
   l'échantillon couvre le style du lot entier). Une image est « nouvelle » si elle n'a aucun voisin
   couvert au-delà du seuil de similarité (seuil calculé sur les images annotées, comme la comparaison
   sémantique).
2. Pour chaque lot, on simule des tirages aléatoires (puisqu'on ne choisit pas les images) et on
   cherche le plus petit nombre k d'images annotées qui couvre COVERAGE_TARGET (90 %) de ses
   images nouvelles dans 80 % des tirages.
3. Glouton : on sert d'abord le lot qui couvre le plus d'images nouvelles par image annotée, s'il a
   au moins NOVELTY_MIN_SHARE d'images nouvelles ; on lui alloue k (ou ce qu'il reste de budget) ;
   ses images rejoignent Couvert, et on réévalue les autres lots (deux lots semblables ne sont pas
   annotés deux fois).
"""
from __future__ import annotations

import csv
import os

import numpy as np

from app.core.config import Settings, get_settings
from app.core.database import get_conn, utcnow
from app.services.features import load_embeddings
from app.services.similarity import novelty_threshold

ANNOTATED, TO_ANNOTATE, NOT_NEEDED, ON_HOLD, PENDING = "annotated", "to_annotate", "not_needed", "on_hold", "pending"
N_DRAWS, DRAW_QUANTILE = 40, 0.8


def _params() -> dict:
    return {
        "budget": int(os.getenv("ANNOTATION_BUDGET", 500)),
        "free_lots": [x for x in os.getenv("ANNOTATION_FREE_LOTS", "lot0").split(",") if x],
        "expected_lots": int(os.getenv("EXPECTED_LOTS", 20)),
        "novelty_min_share": float(os.getenv("NOVELTY_MIN_SHARE", 0.25)),
        "coverage_target": float(os.getenv("COVERAGE_TARGET", 0.9)),
        "min_images": int(os.getenv("MIN_IMAGES_PER_LOT", 5)),
    }


def _novel_mask(emb: np.ndarray, covered: np.ndarray, threshold: float) -> np.ndarray:
    if len(emb) == 0:
        return np.zeros(0, dtype=bool)
    if len(covered) == 0:
        return np.ones(len(emb), dtype=bool)
    return (emb @ covered.T).max(axis=1) < threshold


def images_needed(emb: np.ndarray, novel: np.ndarray, threshold: float, target: float, seed: int = 0) -> int:
    """Nombre d'images à annoter, tirées au hasard dans `emb`, pour couvrir `target` des images nouvelles."""
    n, n_novel = len(emb), int(novel.sum())
    if n_novel == 0:
        return 0
    sims = emb @ emb[novel].T  # (n, n_novel) : similarité de chaque image tirable aux images nouvelles
    rng = np.random.default_rng(seed)
    ks = []
    for _ in range(N_DRAWS):
        order = rng.permutation(n)
        best = np.maximum.accumulate(sims[order], axis=0)       # meilleure similarité après k tirages
        frac = (best >= threshold).mean(axis=1)                  # part couverte après 1..n tirages
        reached = np.nonzero(frac >= target)[0]
        ks.append(int(reached[0]) + 1 if len(reached) else n)
    return int(np.ceil(np.quantile(ks, DRAW_QUANTILE)))


def plan_annotations(settings: Settings | None = None) -> dict:
    s = settings or get_settings()
    p = _params()
    with get_conn(s.db_path) as conn:
        lots = [dict(r) for r in conn.execute(
            """SELECT l.name, COUNT(i.id) AS n_images, COALESCE(SUM(i.labeled), 0) AS n_labeled
               FROM lots l LEFT JOIN images i ON i.lot = l.name GROUP BY l.name ORDER BY l.name""")]
    rows, emb = load_embeddings("1=1", (), s)
    dim = emb.shape[1] if emb.size else 0
    idx_lot = {lot["name"]: [i for i, r in enumerate(rows) if r["lot"] == lot["name"]] for lot in lots}
    unl = {name: emb[[i for i in ids if not rows[i]["labeled"]]] for name, ids in idx_lot.items()}
    labeled_idx = [i for i, r in enumerate(rows) if r["labeled"]]
    threshold = novelty_threshold(emb[labeled_idx], s.novelty_quantile) if len(labeled_idx) >= 2 else 1.0
    # Un lot échantillonné compte en entier : c'est ce que le plan a supposé en lui allouant k < n images.
    sampled = {rows[i]["lot"] for i in labeled_idx}
    covered_idx = [i for i, r in enumerate(rows) if r["lot"] in sampled]
    covered = emb[covered_idx] if covered_idx else np.zeros((0, dim), dtype=np.float32)

    spent = sum(lot["n_labeled"] for lot in lots if lot["name"] not in p["free_lots"])
    remaining = p["budget"] - spent
    decisions: dict[str, dict] = {}
    candidates = []
    for lot in lots:
        name = lot["name"]
        if lot["n_images"] == 0 or len(idx_lot[name]) < lot["n_images"]:
            decisions[name] = {"decision": PENDING}
        elif lot["n_labeled"] >= lot["n_images"]:
            decisions[name] = {"decision": ANNOTATED, "to_annotate": 0}
        else:
            candidates.append(lot)

    rank = 0
    while candidates:
        scored = []
        for lot in candidates:
            e = unl[lot["name"]]
            novel = _novel_mask(e, covered, threshold)
            share = float(novel.mean()) if len(e) else 0.0
            k = images_needed(e, novel, threshold, p["coverage_target"]) if share >= p["novelty_min_share"] else 0
            k = min(len(e), max(k, p["min_images"])) if k else 0
            gain = (novel.sum() * p["coverage_target"] / k) if k else 0.0
            scored.append({"lot": lot, "share": share, "n_novel": int(novel.sum()), "k": k, "gain": gain})
        scored.sort(key=lambda x: (-x["gain"], -x["share"], x["lot"]["name"]))
        best = scored[0]
        if best["k"] == 0:  # plus aucun lot assez nouveau
            for sc in scored:
                name = sc["lot"]["name"]
                decisions[name] = {"decision": ANNOTATED if sc["lot"]["n_labeled"] else NOT_NEEDED,
                                   "novelty_share": round(sc["share"], 4), "n_novel": sc["n_novel"], "to_annotate": 0}
            break
        lot, k = best["lot"], best["k"]
        info = {"novelty_share": round(best["share"], 4), "n_novel": best["n_novel"], "images_needed": k}
        if remaining >= p["min_images"]:
            alloc = min(k, remaining)
            rank += 1
            remaining -= alloc
            decisions[lot["name"]] = {"decision": TO_ANNOTATE, "rank": rank, "to_annotate": alloc,
                                      "budget_limited": alloc < k, **info}
            # Le style du lot est considéré couvert une fois l'échantillon annoté.
            covered = np.vstack([covered, unl[lot["name"]]]) if covered.size else unl[lot["name"]]
        else:
            decisions[lot["name"]] = {"decision": ON_HOLD, "to_annotate": 0, **info}
        candidates = [c for c in candidates if c["name"] != lot["name"]]

    planned = sum(d.get("to_annotate", 0) for d in decisions.values() if d["decision"] == TO_ANNOTATE)
    return {
        "params": p,
        "budget": {"total": p["budget"], "spent": spent, "planned": planned,
                   "remaining_after_plan": p["budget"] - spent - planned},
        "lots_seen": len(lots),
        "lots_expected_remaining": max(0, p["expected_lots"] - len(lots)),
        "novelty_threshold": round(float(threshold), 4),
        "lots": {lot["name"]: {"n_images": lot["n_images"], "n_labeled": lot["n_labeled"],
                               "free": lot["name"] in p["free_lots"], **decisions[lot["name"]]} for lot in lots},
    }


def sync_annotation_requests(settings: Settings | None = None) -> dict:
    """Applique le plan : une demande « k images à annoter » par lot retenu, rien pour les autres.

    La demande est écrite dans app/data/<lot>/annotations_request.csv (lot, images_a_annoter, priorite) ;
    le professeur annote k images du lot et dépose labels.csv. Les anciennes demandes image par image
    sont closes.
    """
    s = settings or get_settings()
    plan = plan_annotations(s)
    ts = utcnow()
    with get_conn(s.db_path) as conn:
        conn.execute("UPDATE annotation_requests SET status='superseded' WHERE status='pending'")
        for name, d in plan["lots"].items():
            req = s.data_dir / name / s.annotation_request_filename
            if d["decision"] == TO_ANNOTATE:
                status = "awaiting_annotation"
                try:
                    with req.open("w", newline="") as f:
                        w = csv.writer(f)
                        w.writerow(["lot", "images_a_annoter", "priorite", "images_deja_annotees", "images_du_lot"])
                        w.writerow([name, d["to_annotate"], d["rank"], d["n_labeled"], d["n_images"]])
                except OSError:
                    pass
            else:
                status = None
                if req.exists():
                    req.unlink()
            conn.execute(
                """UPDATE lots SET updated_at=?, status = CASE
                       WHEN ? IS NOT NULL AND status NOT LIKE 'drift%' THEN ?
                       WHEN ? IS NOT NULL THEN 'drift_awaiting_annotation'
                       WHEN status='awaiting_annotation' THEN 'done'
                       WHEN status='drift_awaiting_annotation' THEN 'drift_detected'
                       ELSE status END
                   WHERE name=?""",
                (ts, status, status, status, name))
    return plan
