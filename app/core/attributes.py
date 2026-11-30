"""Schéma des étiquettes : 7 attributs morphologiques par poisson (cf. labels.csv)."""
from __future__ import annotations

# nom de colonne -> nombre de classes
ATTRIBUTES: dict[str, int] = {
    "scale_type": 4,
    "dorsal_type": 2,
    "wing_type": 2,
    "pelvic_type": 2,
    "tail_type": 6,
    "eye_type": 2,
    "has_teeth": 2,
}

ATTRIBUTE_NAMES: list[str] = list(ATTRIBUTES)
LABEL_COLUMNS: list[str] = ["filename", *ATTRIBUTE_NAMES]
