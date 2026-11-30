"""Étapes « Evidently IA » et « Alerte Drift ».

Référence = images étiquetées des autres lots (ce sur quoi le champion a appris),
courant = le lot reçu. Colonnes comparées :
- statistiques d'image (luminosité, contraste, encre, contours) ;
- 10 composantes PCA des embeddings CNN (PCA apprise sur la référence) ;
- prédictions et confiance moyenne du champion (drift de sortie).
Rapport HTML Evidently dans storage/reports/, synthèse dans SQLite (lue par Grafana).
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
    num_cols, cat_cols = STAT_COLS + pc_cols, []
    ref_out, cur_out = _champion_outputs(ref_rows, settings), _champion_outputs(cur_rows, settings)
    if ref_out is not None and cur_out is not None:
        ref_df = pd.concat([ref_df, ref_out], axis=1)
        cur_df = pd.concat([cur_df, cur_out], axis=1)
        num_cols.append("mean_confidence")
        cat_cols = [f"pred_{a}" for a in ATTRIBUTE_NAMES]
    return ref_df, cur_df, num_cols, cat_cols


def _run_evidently(ref_df, cur_df, num_cols, cat_cols, threshold, html_path) -> dict:
    from evidently import ColumnMapping
    from evidently.metric_preset import DataDriftPreset
    from evidently.report import Report

    report = Report(metrics=[DataDriftPreset(drift_share=threshold)])
    report.run(reference_data=ref_df, current_data=cur_df,
               column_mapping=ColumnMapping(numerical_features=num_cols, categorical_features=cat_cols))
    report.save_html(str(html_path))
    res = report.as_dict()["metrics"]
    ds = res[0]["result"]
    by_col = {c: {"drift_detected": bool(v["drift_detected"]), "score": float(v["drift_score"]),
                  "test": v["stattest_name"]} for c, v in res[1]["result"]["drift_by_columns"].items()}
    return {"dataset_drift": bool(ds["dataset_drift"]), "drift_share": float(ds["share_of_drifted_columns"]),
            "n_drifted": int(ds["number_of_drifted_columns"]), "n_columns": int(ds["number_of_columns"]),
            "columns": by_col, "engine": "evidently"}


def _run_fallback(ref_df, cur_df, num_cols, cat_cols, threshold) -> dict:
    """Repli sans Evidently (tests locaux) : KS pour le numérique, chi² pour le catégoriel."""
    from scipy import stats

    by_col = {}
    for c in num_cols:
        p = float(stats.ks_2samp(ref_df[c], cur_df[c]).pvalue)
        by_col[c] = {"drift_detected": p < 0.05, "score": p, "test": "ks"}
    for c in cat_cols:
        cats = sorted(set(ref_df[c]) | set(cur_df[c]))
        table = np.array([[(ref_df[c] == k).sum() for k in cats], [(cur_df[c] == k).sum() for k in cats]]) + 1
        p = float(stats.chi2_contingency(table)[1])
        by_col[c] = {"drift_detected": p < 0.05, "score": p, "test": "chi2"}
    n_drifted = sum(v["drift_detected"] for v in by_col.values())
    share = n_drifted / max(len(by_col), 1)
    return {"dataset_drift": share >= threshold, "drift_share": share, "n_drifted": n_drifted,
            "n_columns": len(by_col), "columns": by_col, "engine": "fallback"}


def detect_drift(lot: str, settings: Settings | None = None) -> dict:
    s = settings or get_settings()
    frames = build_frames(lot, s)
    if frames is None:
        log.info("drift %s : référence insuffisante, lot considéré comme référence", lot)
        return {"lot": lot, "dataset_drift": False, "skipped": True}
    ref_df, cur_df, num_cols, cat_cols = frames
    html_path = s.reports_dir / f"drift_{lot}_{utcnow().replace(' ', 'T').replace(':', '')}.html"
    try:
        res = _run_evidently(ref_df, cur_df, num_cols, cat_cols, s.drift_share_threshold, html_path)
    except ImportError:
        res = _run_fallback(ref_df, cur_df, num_cols, cat_cols, s.drift_share_threshold)
        html_path = None

    from app.services.selection import get_champion

    champion = get_champion(s)
    mean_conf = float(cur_df["mean_confidence"].mean()) if "mean_confidence" in cur_df else None
    with get_conn(s.db_path) as conn:
        conn.execute(
            """INSERT INTO drift_reports(lot, model_id, dataset_drift, drift_share, n_drifted_columns, n_columns,
                   mean_confidence, report_path, details_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (lot, champion["id"] if champion else None, int(res["dataset_drift"]), res["drift_share"],
             res["n_drifted"], res["n_columns"], mean_conf, str(html_path) if html_path else None,
             json.dumps(res["columns"]), utcnow()),
        )
    summary = {"lot": lot, **{k: v for k, v in res.items() if k != "columns"},
               "drifted_columns": [c for c, v in res["columns"].items() if v["drift_detected"]],
               "mean_confidence": mean_conf, "report_path": str(html_path) if html_path else None}
    log.info("drift %s", summary)
    return summary


def raise_drift_alert(drift: dict, settings: Settings | None = None) -> dict:
    """Alerte Drift : trace l'alerte, relance la demande d'annotation (boucle vers la réception)."""
    from app.services.annotation_plan import sync_annotation_requests

    s = settings or get_settings()
    lot = drift["lot"]
    if not drift.get("dataset_drift"):
        return {"lot": lot, "alert": False}
    msg = (f"Drift détecté sur {lot} : {drift['n_drifted']}/{drift['n_columns']} colonnes "
           f"({drift['drift_share']:.0%}) — {', '.join(drift['drifted_columns'][:6])}")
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
