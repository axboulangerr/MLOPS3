"""Performance réelle : que valaient les prédictions d'un modèle sur un lot qu'il n'avait jamais vu ?

Quand les annotations d'un lot arrivent, on compare aux vraies classes les prédictions faites par les
modèles qui n'ont **pas** appris sur ce lot (le lot est absent de leur `train_lots`). C'est la seule
mesure sur des données réellement nouvelles : la validation, elle, sert aussi à choisir le champion.

Modèles évalués sur chaque lot :
- ceux qui l'ont prédit et le champion en place à son arrivée (le modèle « en production ») ;
- pour chaque CNN, sa dernière version qui n'avait pas vu ce lot : on compare ainsi tous les candidats
  sur les mêmes images jamais vues, pas seulement le champion.

Sources des prédictions :
- celles stockées par l'étape « Inférence » de la pipeline (table predictions) ;
- à défaut, on recharge les poids et on prédit : le modèle est déterministe, ce sont exactement les
  prédictions qu'il aurait faites.
Une ligne par (lot, modèle) dans `real_performance`, comparée au F1 de validation du même modèle.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import numpy as np

from app.core.attributes import ATTRIBUTE_NAMES
from app.core.config import Settings, get_settings
from app.core.database import get_conn, utcnow
from app.core.logging import get_logger

log = get_logger(__name__)
MIN_IMAGES = 5


def _metrics(y: dict[str, np.ndarray], p: dict[str, np.ndarray]) -> dict[str, float]:
    from sklearn.metrics import f1_score

    out = {f"f1_{a}": float(f1_score(y[a], p[a], average="macro", zero_division=0)) for a in ATTRIBUTE_NAMES}
    out["mean_f1"] = float(np.mean([out[f"f1_{a}"] for a in ATTRIBUTE_NAMES]))
    exact = np.all([y[a] == p[a] for a in ATTRIBUTE_NAMES], axis=0)
    out["exact_match"] = float(exact.mean())
    return out


def _unseen(model: dict, lot: str) -> bool:
    """Le modèle n'a jamais vu ce lot (ni en entraînement, ni en validation)."""
    if not model.get("train_lots"):
        return False  # anciens modèles : on ne sait pas, on s'abstient
    return lot not in json.loads(model["train_lots"])


def _champion_at(conn, when: str) -> int | None:
    """Champion en place à une date donnée (journal des promotions)."""
    row = conn.execute(
        "SELECT details FROM pipeline_events WHERE step='champion' AND status='promoted' AND created_at <= ? "
        "ORDER BY id DESC LIMIT 1", (when,)).fetchone()
    return json.loads(row["details"]).get("model_id") if row else None


def _production_models(conn, lot: str, s: Settings) -> set[int]:
    """Modèles qui ont réellement servi sur ce lot : prédictions stockées et champions à son arrivée."""
    ids = {r[0] for r in conn.execute(
        "SELECT DISTINCT p.model_id FROM predictions p JOIN images i ON i.id=p.image_id WHERE i.lot=?", (lot,))}
    # Champions en place à l'arrivée du lot et à l'arrivée de ses annotations (date du labels.csv).
    lot_row = conn.execute("SELECT created_at FROM lots WHERE name=?", (lot,)).fetchone()
    moments = [lot_row["created_at"]] if lot_row else []
    labels = s.data_dir / lot / s.labels_filename
    if labels.exists():
        moments.append(datetime.fromtimestamp(labels.stat().st_mtime, timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))
    for when in moments:
        champion = _champion_at(conn, when)
        if champion:
            ids.add(champion)
    return ids


def _latest_unseen_per_architecture(conn, lot: str) -> set[int]:
    """Pour chaque CNN, sa version la plus récente qui n'a jamais vu ce lot."""
    latest: dict[str, int] = {}
    for m in conn.execute("SELECT id, architecture, train_lots FROM models ORDER BY id"):
        if _unseen(dict(m), lot):
            latest[m["architecture"]] = m["id"]
    return set(latest.values())


def evaluate_lot(lot: str, settings: Settings | None = None) -> dict:
    s = settings or get_settings()
    with get_conn(s.db_path) as conn:
        images = [dict(r) for r in conn.execute(
            f"SELECT id, path, {', '.join(ATTRIBUTE_NAMES)} FROM images WHERE lot=? AND labeled=1 ORDER BY id", (lot,))]
        if len(images) < MIN_IMAGES:
            return {"lot": lot, "evaluated": [], "reason": "pas assez d'images annotées"}
        model_ids = _production_models(conn, lot, s) | _latest_unseen_per_architecture(conn, lot)
        models = {r["id"]: dict(r) for r in conn.execute(
            f"SELECT * FROM models WHERE id IN ({','.join('?' * len(model_ids))})", tuple(model_ids))} if model_ids else {}

    ids = [im["id"] for im in images]
    y = {a: np.array([im[a] for im in images]) for a in ATTRIBUTE_NAMES}
    done = []
    for mid, model in models.items():
        if not _unseen(model, lot):
            continue
        preds, source = _stored_predictions(mid, ids, s), "predictions"
        if preds is None:
            preds, source = _recompute(model, images, s), "recomputed"
        if preds is None:
            continue
        m = _metrics(y, preds)
        with get_conn(s.db_path) as conn:
            conn.execute(
                """INSERT INTO real_performance(lot, model_id, n_images, mean_f1, exact_match, metrics_json, source, created_at)
                   VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT(lot, model_id) DO UPDATE SET n_images=excluded.n_images, mean_f1=excluded.mean_f1,
                     exact_match=excluded.exact_match, metrics_json=excluded.metrics_json, source=excluded.source,
                     created_at=excluded.created_at""",
                (lot, mid, len(images), m["mean_f1"], m["exact_match"], json.dumps(m), source, utcnow()))
        done.append({"model_id": mid, "architecture": model["architecture"], "version": model["version"],
                     "n_images": len(images), "real_f1": m["mean_f1"], "val_f1": model["val_mean_f1"], "source": source})
        log.info("performance réelle %s · %s v%s : F1 %.3f (validation %.3f, %d images)", lot, model["architecture"],
                 model["version"], m["mean_f1"], model["val_mean_f1"] or 0, len(images))
    return {"lot": lot, "evaluated": done}


def _stored_predictions(model_id: int, image_ids: list[int], s: Settings) -> dict | None:
    with get_conn(s.db_path) as conn:
        rows = conn.execute(
            f"SELECT image_id, attribute, predicted FROM predictions WHERE model_id=? "
            f"AND image_id IN ({','.join('?' * len(image_ids))})", (model_id, *image_ids)).fetchall()
    table = {(r["image_id"], r["attribute"]): r["predicted"] for r in rows}
    if any((i, a) not in table for i in image_ids for a in ATTRIBUTE_NAMES):
        return None  # prédictions incomplètes : on recalculera
    return {a: np.array([table[(i, a)] for i in image_ids]) for a in ATTRIBUTE_NAMES}


def _recompute(model: dict, images: list[dict], s: Settings) -> dict | None:
    from app.models.cnn import build_from_checkpoint
    from app.services.training import checkpoint_exists, predict_proba

    if not checkpoint_exists(model.get("checkpoint_path")):
        return None
    net, _ = build_from_checkpoint(model["checkpoint_path"])
    probas = predict_proba(net, [{"id": im["id"], "path": im["path"]} for im in images], s)
    return {a: probas[a].argmax(axis=1) for a in ATTRIBUTE_NAMES}


def evaluate_all(settings: Settings | None = None) -> list[dict]:
    """Rattrapage : tous les lots annotés (utile après une mise à jour)."""
    s = settings or get_settings()
    with get_conn(s.db_path) as conn:
        lots = [r[0] for r in conn.execute("SELECT DISTINCT lot FROM images WHERE labeled=1 ORDER BY lot")]
    return [evaluate_lot(lot, s) for lot in lots]


def list_real_performance(settings: Settings | None = None) -> list[dict]:
    s = settings or get_settings()
    with get_conn(s.db_path) as conn:
        rows = [dict(r) for r in conn.execute(
            """SELECT r.lot, r.model_id, r.n_images, r.mean_f1 AS real_f1, r.exact_match AS real_exact, r.metrics_json,
                      r.source, r.created_at, m.architecture, m.version, m.val_mean_f1 AS val_f1,
                      m.val_exact_match AS val_exact, m.metrics_json AS val_metrics_json
               FROM real_performance r JOIN models m ON m.id=r.model_id ORDER BY r.lot, m.id""")]
        production = {lot: _production_models(conn, lot, s) for lot in {r["lot"] for r in rows}}
    for r in rows:
        r["production"] = r["model_id"] in production[r["lot"]]
        r["metrics"] = json.loads(r.pop("metrics_json"))
        r["val_metrics"] = json.loads(r.pop("val_metrics_json") or "{}")
    return rows
