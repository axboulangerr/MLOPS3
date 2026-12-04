from __future__ import annotations

import io

from fastapi import APIRouter, File, HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError

from app.core import telemetry
from app.schemas.api import PredictionResponse
from app.services.inference import predict_image

router = APIRouter(tags=["predict"])

MAX_BYTES = 10 * 1024 * 1024


@router.post("/predict", response_model=PredictionResponse)
async def predict(file: UploadFile = File(...)) -> PredictionResponse:
    data = await file.read()
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "image trop volumineuse")
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except (UnidentifiedImageError, OSError):
        raise HTTPException(422, "fichier image illisible")
    try:
        res = predict_image(image)
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))
    telemetry.record_predictions("api", res["architecture"], 1,
                                 [p["confidence"] for p in res["predictions"].values()])
    return PredictionResponse(**res)
