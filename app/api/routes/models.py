from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.database import get_conn

router = APIRouter(prefix="/models", tags=["models"])


@router.get("")
def list_models() -> list[dict]:
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            """SELECT m.id, m.training_run_id, m.architecture, m.version, m.config, m.mlflow_run_id, m.mlflow_version,
                      m.dataset_version, m.val_mean_f1, m.val_exact_match, m.metrics_json, m.train_seconds,
                      m.is_champion, m.created_at, m.n_train, m.n_val, m.train_lots
               FROM models m ORDER BY m.id DESC""")]
    for r in rows:
        r["metrics"] = json.loads(r.pop("metrics_json") or "{}")
        r["train_lots"] = json.loads(r["train_lots"] or "{}")
    return rows


@router.get("/architectures")
def architectures() -> list[dict]:
    """Schéma des couches des CNN candidats (formes réelles relevées sur une image vide)."""
    from app.core.candidates import ARCHITECTURES
    from app.models.describe import describe_architecture

    return [describe_architecture(a) for a in ARCHITECTURES]


@router.get("/champion")
def champion() -> dict:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM models WHERE is_champion=1 LIMIT 1").fetchone()
    if not row:
        raise HTTPException(404, "aucun champion")
    out = dict(row)
    out["metrics"] = json.loads(out.pop("metrics_json") or "{}")
    return out


class TrainBody(BaseModel):
    architectures: list[str] | None = None  # None ou [] : tous les CNN candidats


@router.post("/train", status_code=202)
def request_training(body: TrainBody) -> dict:
    """Demande un entraînement (forcé) d'un ou plusieurs CNN ; démarre sous une minute via Airflow."""
    from app.services.train_requests import TrainRequestError, create_request

    try:
        return create_request(body.architectures)
    except TrainRequestError as e:
        raise HTTPException(status_code=409 if "en cours" in str(e) else 422, detail=str(e)) from e


@router.get("/train-requests")
def train_requests(limit: int = 5) -> list[dict]:
    from app.services.train_requests import list_requests

    return list_requests(min(max(limit, 1), 50))


@router.get("/real-performance")
def real_performance() -> list[dict]:
    """Performance réelle de chaque modèle sur les lots annotés qu'il n'avait jamais vus."""
    from app.services.real_performance import list_real_performance

    return list_real_performance()


@router.get("/uncertainty")
def uncertainty() -> list[dict]:
    """Intervalle de confiance à 95 % du F1 (bootstrap sur la validation) de la dernière version de chaque CNN."""
    from app.services.evaluation import uncertainty_latest

    return uncertainty_latest()
