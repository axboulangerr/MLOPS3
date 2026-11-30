"""Étapes « Evidently IA » et « Alerte Drift », avec un seuil calibré sur les données.

Référence = images annotées des autres lots (ce sur quoi le champion a appris), courant = le lot reçu.
Colonnes comparées : statistiques d'image (luminosité, contraste, encre, contours), 10 composantes
principales des embeddings CNN, classes prédites par le champion.

Calibrage (pour qu'une alerte veuille dire quelque chose) :
1. Chaque colonne est testée (KS ou χ²) au risque DRIFT_ALPHA / nombre de colonnes (correction de
   Bonferroni) : sans drift, moins de 5 % des lots ont ne serait-ce qu'une colonne signalée à tort.
2. Écart dû au hasard : on tire DRIFT_NULL_DRAWS pseudo-lots de même taille *dans la référence* (donc
   sans drift) et on relève la part de colonnes signalées ; son 95e centile est le seuil statistique.
3. Statut du lot :
   - stable      : écart dans la marge du hasard ;
   - à surveiller : écart réel mais limité (moins de DRIFT_SHARE_THRESHOLD des colonnes, 20 %) ;
   - drift       : écart d'au moins DRIFT_SHARE_THRESHOLD des colonnes, ou confiance du champion
                   nettement plus basse que sur ses images de validation. Seul ce statut crée une alerte.
La confiance est comparée à celle des images de *validation* (jamais vues à l'entraînement) : sur ses
images d'entraînement, le champion est presque toujours certain, la comparaison serait faussée.
Rapport HTML Evidently dans storage/reports/, synthèse dans SQLite (lue par le site et Grafana).
"""
from __future__ import annotations

import json
import os
import urllib.request

import numpy as np
import pandas as pd

from app.core.attributes import ATTRIBUTE_NAMES
from app.core.config import Settings, get_settings
from app.core.database import get_conn, utcnow
from app.core.logging import get_logger
from app.services.features import load_embeddings

log = get_logger(__name__)

STAT_COLS = ["brightness", "contrast", "ink_ratio", "edge_density"]


def _champion_outputs(rows: list[dict], settings: Settings) -> pd.DataFrame | None:
    from app.services.inference import load_champion_model
    from app.services.training import predict_proba

    model, _ = load_champion_model(settings)
    if model is None:
        return None
    with get_conn(settings.db_path) as conn:
        paths = {r["id"]: r["path"] for r in conn.execute("SELECT id, path FROM images")}
    probas = predict_proba(model, [{"id": r["id"], "path": paths[r["id"]]} for r in rows], settings)
    out = {f"pred_{a}": probas[a].argmax(axis=1).astype(str) for a in ATTRIBUTE_NAMES}
    out["mean_confidence"] = np.mean([probas[a].max(axis=1) for a in ATTRIBUTE_NAMES], axis=0)
    return pd.DataFrame(out)


def build_frames(lot: str, settings: Settings) -> tuple[pd.DataFrame, pd.DataFrame, list[str], list[str]] | None:
    """(référence, courant, colonnes numériques, colonnes catégorielles) ; la colonne `mean_confidence`
    est présente mais n'est pas testée colonne à colonne (cf. _confidence_check)."""
    from sklearn.decomposition import PCA

    ref_rows, ref_emb = load_embeddings("i.lot != ? AND i.labeled = 1", (lot,), settings)
    cur_rows, cur_emb = load_embeddings("i.lot = ?", (lot,), settings)
    if len(ref_rows) < 10 or not cur_rows:
        return None
    k = min(settings.pca_components, len(ref_rows) - 1, ref_emb.shape[1])
    pca = PCA(n_components=k, random_state=settings.seed).fit(ref_emb)
    pc_cols = [f"emb_pc{i + 1}" for i in range(k)]

    def frame(rows, emb):
        df = pd.DataFrame([{c: r[c] for c in STAT_COLS} for r in rows])
        df[pc_cols] = pca.transform(emb)
        return df

    ref_df, cur_df = frame(ref_rows, ref_emb), frame(cur_rows, cur_emb)
    ref_df["split"] = [r["split"] for r in ref_rows]
    num_cols, cat_cols = STAT_COLS + pc_cols, []
    ref_out, cur_out = _champion_outputs(ref_rows, settings), _champion_outputs(cur_rows, settings)
    if ref_out is not None and cur_out is not None:
        ref_df = pd.concat([ref_df, ref_out], axis=1)
        cur_df = pd.concat([cur_df, cur_out], axis=1)
        cat_cols = [f"pred_{a}" for a in ATTRIBUTE_NAMES]
    return ref_df, cur_df, num_cols, cat_cols


def _pvalues(ref: pd.DataFrame, cur: pd.DataFrame, num_cols: list[str], cat_cols: list[str]) -> dict[str, tuple]:
    """p-valeur par colonne : Kolmogorov-Smirnov (numérique), χ² (catégoriel, lissage +1)."""
    from scipy import stats

    out = {}
    for c in num_cols:
        out[c] = (float(stats.ks_2samp(ref[c], cur[c]).pvalue), "ks")
    for c in cat_cols:
        cats = sorted(set(ref[c]) | set(cur[c]))
        table = np.array([[(ref[c] == k).sum() for k in cats], [(cur[c] == k).sum() for k in cats]]) + 1
        out[c] = (float(stats.chi2_contingency(table)[1]), "chi2")
    return out


def _null_share(ref: pd.DataFrame, n_cur: int, num_cols, cat_cols, alpha: float, draws: int, seed: int) -> float:
    """95e centile de la part de colonnes signalées pour des pseudo-lots tirés dans la référence."""
    rng = np.random.default_rng(seed)
    size = min(n_cur, len(ref) // 2)
    shares = []
    for _ in range(draws):
        mask = np.zeros(len(ref), dtype=bool)
        mask[rng.choice(len(ref), size=size, replace=False)] = True
        p = _pvalues(ref[~mask].reset_index(drop=True), ref[mask].reset_index(drop=True), num_cols, cat_cols)
        shares.append(np.mean([v < alpha for v, _ in p.values()]))
    return float(np.quantile(shares, 0.95))


def _confidence_check(ref: pd.DataFrame, cur: pd.DataFrame, draws: int, seed: int) -> dict:
    """Confiance du lot comparée à celle des images de validation (bootstrap à taille égale)."""
    if "mean_confidence" not in cur:
        return {"current": None, "reference": None, "floor": None, "drop": False}
    val = ref.loc[ref["split"] == "val", "mean_confidence"].to_numpy()
    current = float(cur["mean_confidence"].mean())
    if len(val) < 5:
        return {"current": current, "reference": None, "floor": None, "drop": False}
    rng = np.random.default_rng(seed)
    means = [rng.choice(val, size=len(cur), replace=True).mean() for _ in range(max(draws, 200))]
    floor = float(np.quantile(means, 0.05))
    return {"current": current, "reference": float(val.mean()), "floor": floor, "drop": current < floor}


def _evidently_html(ref_df, cur_df, num_cols, cat_cols, stattest_threshold, share, html_path) -> bool:
    """Rapport HTML Evidently (lecture humaine) ; la décision est prise par evaluate_drift."""
    try:
        from evidently import ColumnMapping
        from evidently.metric_preset import DataDriftPreset
        from evidently.report import Report
    except ImportError:
        return False
    report = Report(metrics=[DataDriftPreset(drift_share=share, stattest_threshold=stattest_threshold)])
    report.run(reference_data=ref_df[num_cols + cat_cols], current_data=cur_df[num_cols + cat_cols],
               column_mapping=ColumnMapping(numerical_features=num_cols, categorical_features=cat_cols))
    report.save_html(str(html_path))
    return True


def evaluate_drift(ref_df, cur_df, num_cols, cat_cols, settings: Settings) -> dict:
    """Décision calibrée : statut stable / watch / drift et tous les seuils utilisés."""
    s = settings
    cols = num_cols + cat_cols
    alpha = s.drift_alpha / max(len(cols), 1)
    p = _pvalues(ref_df, cur_df, num_cols, cat_cols)
    columns = {c: {"drift_detected": v < alpha, "score": v, "test": t} for c, (v, t) in p.items()}
    n_drifted = sum(v["drift_detected"] for v in columns.values())
    share = n_drifted / max(len(cols), 1)
    null = _null_share(ref_df, len(cur_df), num_cols, cat_cols, alpha, s.drift_null_draws, s.seed)
    conf = _confidence_check(ref_df, cur_df, s.drift_null_draws, s.seed)
    threshold = max(s.drift_share_threshold, null)
    if share >= threshold or conf["drop"]:
        status = "drift"
    elif share > null:
        status = "watch"
    else:
        status = "stable"
    reasons = []
    if share >= threshold:
        reasons.append(f"{n_drifted}/{len(cols)} colonnes en écart (seuil {threshold:.0%})")
    if conf["drop"]:
        reasons.append(f"confiance {conf['current']:.1%} < {conf['floor']:.1%} (validation {conf['reference']:.1%})")
    return {"status": status, "dataset_drift": status == "drift", "drift_share": share, "n_drifted": n_drifted,
            "n_columns": len(cols), "columns": columns, "alpha_per_column": alpha, "null_share": null,
            "share_threshold": threshold, "confidence": conf, "reasons": reasons}


def detect_drift(lot: str, settings: Settings | None = None) -> dict:
    s = settings or get_settings()
    frames = build_frames(lot, s)
    if frames is None:
        log.info("drift %s : référence insuffisante, lot considéré comme référence", lot)
        return {"lot": lot, "dataset_drift": False, "status": "stable", "skipped": True}
    ref_df, cur_df, num_cols, cat_cols = frames
    res = evaluate_drift(ref_df, cur_df, num_cols, cat_cols, s)

    html_path = s.reports_dir / f"drift_{lot}_{utcnow().replace(' ', 'T').replace(':', '')}.html"
    try:
        if not _evidently_html(ref_df, cur_df, num_cols, cat_cols, res["alpha_per_column"],
                               res["share_threshold"], html_path):
            html_path = None
    except Exception as e:  # noqa: BLE001 — le rapport HTML est un bonus, jamais bloquant
        log.warning("rapport Evidently indisponible pour %s : %s", lot, e)
        html_path = None

    from app.services.selection import get_champion

    champion = get_champion(s)
    conf = res["confidence"]
    with get_conn(s.db_path) as conn:
        conn.execute(
            """INSERT INTO drift_reports(lot, model_id, dataset_drift, drift_share, n_drifted_columns, n_columns,
                   mean_confidence, report_path, details_json, created_at, status, share_threshold, null_share,
                   ref_confidence, confidence_floor) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (lot, champion["id"] if champion else None, int(res["dataset_drift"]), res["drift_share"],
             res["n_drifted"], res["n_columns"], conf["current"], str(html_path) if html_path else None,
             json.dumps(res["columns"]), utcnow(), res["status"], res["share_threshold"], res["null_share"],
             conf["reference"], conf["floor"]),
        )
    summary = {"lot": lot, **{k: v for k, v in res.items() if k not in ("columns", "confidence")},
               "drifted_columns": [c for c, v in res["columns"].items() if v["drift_detected"]],
               "mean_confidence": conf["current"], "report_path": str(html_path) if html_path else None}
    log.info("drift %s", summary)
    return summary


def raise_drift_alert(drift: dict, settings: Settings | None = None) -> dict:
    """Alerte Drift : trace l'alerte, relance la demande d'annotation (boucle vers la réception)."""
    from app.services.annotation_plan import sync_annotation_requests

    s = settings or get_settings()
    lot = drift["lot"]
    if not drift.get("dataset_drift"):
        return {"lot": lot, "alert": False}
    msg = (f"Drift détecté sur {lot} : {' ; '.join(drift.get('reasons') or [])} — "
           f"{', '.join(drift['drifted_columns'][:6])}")
    with get_conn(s.db_path) as conn:
        conn.execute("INSERT INTO alerts(lot, kind, severity, message, created_at) VALUES (?,?,?,?,?)",
                     (lot, "data_drift", "critical", msg, utcnow()))
        conn.execute("UPDATE lots SET status='drift_detected', updated_at=? WHERE name=?", (utcnow(), lot))
    # Le drift relance le plan d'annotation : le lot est demandé au prof s'il le mérite (budget).
    plan = sync_annotation_requests(s)
    decision = plan["lots"].get(lot, {}).get("decision")
    if decision == "to_annotate":
        with get_conn(s.db_path) as conn:
            conn.execute("UPDATE lots SET status='drift_awaiting_annotation' WHERE name=?", (lot,))

    webhook = os.getenv("ALERT_WEBHOOK_URL")
    if webhook:
        try:
            req = urllib.request.Request(webhook, data=json.dumps({"text": msg}).encode(),
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=10)
        except Exception as exc:
            log.warning("webhook d'alerte en échec : %s", exc)
    log.warning(msg)
    return {"lot": lot, "alert": True, "message": msg, "annotation_decision": decision}
