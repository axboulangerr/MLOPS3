"""Les 4 CNN en compétition dans la pipeline (CNN 1 à 4 du schéma) et leurs hyperparamètres.

Module volontairement léger (pas de torch) : le DAG Airflow l'importe à chaque analyse.
Tous sont écrits à la main (app/models/scratch.py) et entraînés de zéro.
"""
from __future__ import annotations

# Réglages communs à l'entraînement de zéro : long, régularisé, augmentation forte.
SCRATCH_DEFAULTS = {
    "epochs": 60,
    "lr": 2e-3,
    "backbone_mult": 1.0,
    "weight_decay": 5e-4,
    "label_smoothing": 0.1,
    "augment": "strong",
    # Noir et blanc, poisson isolé et recadré, redimensionné avec marges blanches
    # (app/services/preprocessing.py, identique à l'entraînement et à l'inférence).
    "preprocess": "fish_gray_crop_v1",
}

CANDIDATES: dict[str, dict] = {
    "cnn1_vgg": {},
    "cnn2_resnet": {},
    "cnn3_mobile": {},
    "cnn4_inception": {},
}

ARCHITECTURES: list[str] = list(CANDIDATES)


def candidate_hparams(arch: str) -> dict:
    return {**SCRATCH_DEFAULTS, **CANDIDATES.get(arch, {})}
