"""Étape « Choix du meilleur modèle » (via MLflow) .

Les candidats du run et le champion en place sont comparés sur le *même* jeu de
validation courant (le champion est ré-évalué, car la validation grandit avec les lots).

Le meilleur candidat ne remplace le champion que si l'écart est **significatif** : il doit le battre
dans au moins CHAMPION_CONFIDENCE (95 %) des rééchantillonnages appariés de la validation
(evaluation.paired_comparison). Sur ~50 images, un demi-point d'écart n'est souvent que du bruit :
changer de champion pour si peu ferait varier les prédictions sans raison.
Le gagnant devient champion : flag SQLite + alias `champion` dans le Model Registry MLflow.
"""
from __future__ import annotations

import json

from app.core.config import Settings, get_settings
from app.core.database import get_conn, utcnow
from app.core.logging import get_logger
from app.services.dataset import labeled_rows
from app.services.training import _mlflow, checkpoint_exists, evaluate, mark_training_run

log = get_logger(__name__)


def get_champion(settings: Settings | None = None) -> dict | None:
    s = settings or get_settings()
    with get_conn(s.db_path) as conn:
        row = conn.execute("SELECT * FROM models WHERE is_champion=1 ORDER BY id DESC LIMIT 1").fetchone()
    return dict(row) if row else None


def _register_in_mlflow(model_row: dict, settings: Settings) -> str | None:
    mlflow = _mlflow()
    if not mlflow or not model_row.get("mlflow_run_id"):
        return None
    from mlflow.tracking import MlflowClient

    mv = mlflow.register_model(f"runs:/{model_row['mlflow_run_id']}/model", settings.registered_model_name)
    client = MlflowClient()
    client.set_registered_model_alias(settings.registered_model_name, "champion", mv.version)
    client.set_model_version_tag(settings.registered_model_name, mv.version, "architecture",
                                 model_row["architecture"])
    return str(mv.version)


def select_best_model(training_run_id: int | None, settings: Settings | None = None) -> dict:
    from app.models.cnn import build_from_checkpoint

    s = settings or get_settings()
    champion = get_champion(s)
    if training_run_id is None:
        return {"changed": False, "champion": champion, "reason": "pas de nouvel entraînement"}

    with get_conn(s.db_path) as conn:
        candidates = [dict(r) for r in conn.execute(
            "SELECT * FROM models WHERE training_run_id=? AND val_mean_f1 IS NOT NULL", (training_run_id,))]
    if not candidates:
        mark_training_run(training_run_id, "failed", s)
        raise RuntimeError(f"Aucun modèle entraîné pour le run {training_run_id}")

    scored = [{"id": c["id"], "architecture": c["architecture"], "mean_f1": c["val_mean_f1"], "row": c}
              for c in candidates]
    # Seuls les 4 CNN candidats concourent : un ancien champion d'une autre architecture
    # (ex. un modèle fine-tuné retiré de la liste) n'est pas reconduit.
    from app.core.candidates import CANDIDATES

    if champion and champion["architecture"] not in CANDIDATES:
        log.info("champion actuel #%s (%s) hors candidats : remplacé", champion["id"], champion["architecture"])
        champion = None
    if champion and checkpoint_exists(champion["checkpoint_path"]):
        model, _ = build_from_checkpoint(champion["checkpoint_path"])
        m = evaluate(model, labeled_rows("val", s), s)
        log.info("champion actuel #%s (%s) ré-évalué : mean_f1=%.4f", champion["id"], champion["architecture"],
                 m["mean_f1"])
        scored.append({"id": champion["id"], "architecture": champion["architecture"], "mean_f1": m["mean_f1"],
                       "row": champion, "incumbent": True})

    scored.sort(key=lambda c: c["mean_f1"], reverse=True)
    best = scored[0]
    comparison = None
    incumbent = next((c for c in scored if c.get("incumbent")), None)
    if incumbent and best is not incumbent:
        from app.services.evaluation import paired_comparison

        comparison = paired_comparison(best["id"], incumbent["id"], s)
        if comparison["p_better"] < s.champion_confidence:
            log.info("%s (%.4f) devant le champion (%.4f) mais écart non significatif (P=%.2f < %.2f) : champion conservé",
                     best["architecture"], best["mean_f1"], incumbent["mean_f1"], comparison["p_better"],
                     s.champion_confidence)
            best = incumbent
    leaderboard = [{k: v for k, v in c.items() if k != "row"} for c in scored]
    changed = not best.get("incumbent", False)

    if changed:
        version = _register_in_mlflow(best["row"], s)
        with get_conn(s.db_path) as conn:
            conn.execute("UPDATE models SET is_champion=0")
            conn.execute("UPDATE models SET is_champion=1, mlflow_version=? WHERE id=?", (version, best["id"]))
            conn.execute(
                "INSERT INTO pipeline_events(lot, step, status, details, created_at) VALUES (NULL,?,?,?,?)",
                ("champion", "promoted", json.dumps({"model_id": best["id"], "arch": best["architecture"],
                                                      "mean_f1": best["mean_f1"]}), utcnow()),
            )
        log.info("nouveau champion : #%s %s (mean_f1=%.4f)", best["id"], best["architecture"], best["mean_f1"])
    else:
        log.info("le champion en place reste meilleur (#%s)", best["id"])

    mark_training_run(training_run_id, "done", s)
    return {"changed": changed, "champion": get_champion(s), "leaderboard": leaderboard, "comparison": comparison}
