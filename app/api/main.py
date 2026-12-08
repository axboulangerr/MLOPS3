"""API de production : prédiction avec le champion, consultation de la base, annotations."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import annotations, docs, images, lots, models, monitoring, predict
from app.core.database import init_db
from app.core.logging import get_logger
from app.core.telemetry import setup_telemetry
from app.schemas.api import HealthResponse
from app.services.selection import get_champion

app = FastAPI(title="Léviathan API", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

# OpenTelemetry : chaque log et chaque requête HTTP part dans la table api_logs
# (section « Journal de l'API » du tableau de bord Grafana).
setup_telemetry(app)
log = get_logger("app.api")


@app.on_event("startup")
def _startup() -> None:
    init_db()
    log.info("API prête — champion : %s", (get_champion() or {}).get("id", "aucun"))


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    champ = get_champion()
    return HealthResponse(
        status="ok",
        champion={k: champ[k] for k in ("id", "architecture", "version", "val_mean_f1", "mlflow_version")} if champ else None,
    )


for r in (lots.router, images.router, annotations.router, models.router, predict.router, monitoring.router,
          docs.router):
    app.include_router(r)
