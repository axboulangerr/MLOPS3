from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field, field_validator

from app.core.attributes import ATTRIBUTES


class AttributePrediction(BaseModel):
    value: int
    confidence: float = Field(ge=0, le=1)


class PredictionResponse(BaseModel):
    model_id: int
    architecture: str
    predictions: dict[str, AttributePrediction]


class AnnotationPayload(BaseModel):
    """{filename: {attribut: classe}} — toutes les colonnes de labels.csv sont requises."""

    labels: dict[str, dict[str, int]]

    @field_validator("labels")
    @classmethod
    def check_labels(cls, v: dict[str, dict[str, int]]):
        for fname, attrs in v.items():
            missing = set(ATTRIBUTES) - set(attrs)
            if missing:
                raise ValueError(f"{fname}: attributs manquants {sorted(missing)}")
            for a, val in attrs.items():
                if a not in ATTRIBUTES:
                    raise ValueError(f"{fname}: attribut inconnu {a}")
                if not 0 <= val < ATTRIBUTES[a]:
                    raise ValueError(f"{fname}: {a}={val} hors bornes [0, {ATTRIBUTES[a] - 1}]")
        return v


class AnnotationSaved(BaseModel):
    lot: str
    n_saved: int
    labels_path: str
    message: str


class HealthResponse(BaseModel):
    status: str
    champion: Optional[dict] = None
