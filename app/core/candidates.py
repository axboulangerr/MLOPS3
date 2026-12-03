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
    # Prétraitement appliqué à chaque image de chaque lot (app/services/preprocessing.py) :
    # noir et blanc, cadre du dessin retiré, grain blanchi, image centrée, pixels inversés.
    # Historique : "fish_gray_crop_v1" (détourage par contours) avait été essayé en v2 et
    # s'était montré moins bon que la couleur sur les 3 CNN mesurés
    # (F1 0,65/0,70/0,64 contre 0,72/0,73/0,65) ; "fish_frame_inv" est une autre recette,
    # à remesurer sur le prochain cycle d'entraînement.
    "preprocess": "fish_frame_inv",
}

CANDIDATES: dict[str, dict] = {
    "cnn1_vgg": {},
    "cnn2_resnet": {},
    "cnn3_mobile": {},
    "cnn4_inception": {},
    # Modèle de l'équipe (app/models/eye_teeth.py) : branches dédiées à l'œil et aux dents.
    # Recette du notebook tp2 (le prétraitement image est désormais celui de SCRATCH_DEFAULTS) :
    # pas d'augmentation, Adam lr 1e-3 constant, sans weight decay ni label smoothing,
    # batch 16, 50 époques.
    "cnn5_oeil_dents": {"augment": "none", "lr": 1e-3, "weight_decay": 0.0,
                        "label_smoothing": 0.0, "scheduler": "none", "batch_size": 16, "epochs": 50},
}

ARCHITECTURES: list[str] = list(CANDIDATES)


def candidate_hparams(arch: str) -> dict:
    return {**SCRATCH_DEFAULTS, **CANDIDATES.get(arch, {})}
