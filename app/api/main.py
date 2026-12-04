"""API de production : prédiction avec le champion, consultation de la base, annotations."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import annotations, docs, images, lots, models, monitoring, predict, telemetry as telemetry_routes
from app.core import telemetry
from app.core.database import init_db
from app.schemas.api import HealthResponse
from app.services.selection import get_champion

app = FastAPI(title="Léviathan API", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.on_event("startup")
def _startup() -> None:
    init_db()


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    champ = get_champion()
    return HealthResponse(
        status="ok",
        champion={k: champ[k] for k in ("id", "architecture", "version", "val_mean_f1", "mlflow_version")} if champ else None,
    )


for r in (lots.router, images.router, annotations.router, models.router, predict.router, monitoring.router,
          docs.router, telemetry_routes.router):
    app.include_router(r)

# OpenTelemetry : une trace par requête (hors appels de suivi répétés), cf. app/core/telemetry.py.
telemetry.instrument_fastapi(app)
