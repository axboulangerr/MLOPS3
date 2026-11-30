"""CNN 5 — « œil et dents » : modèle fourni par l'équipe, intégré tel quel (entraîné de zéro).

Trois branches sur une image en niveaux de gris 1×160×256 :
- `conv` + `fc` : tronc principal pour écailles, nageoires dorsale/pectorale/pelvienne et queue ;
- `eye_conv` : petites convolutions en pleine résolution puis max global → type d'œil ;
- `teeth_conv` : idem avec deux sous-échantillonnages → présence de dents.
Le max global détecte un petit motif où qu'il soit dans l'image, là où une moyenne le dilue.

Seules adaptations : `__init__` (les doubles soulignés avaient sauté au copier-coller), et
SIZES / EYE / TEETH dérivés de app/core/attributes.py (même ordre que labels.csv).
`FlatLogitsClassifier` découpe la sortie à plat en un score par attribut, comme les autres CNN.
"""
from __future__ import annotations

import torch
from torch import nn

from app.core.attributes import ATTRIBUTES, ATTRIBUTE_NAMES

SIZES = [ATTRIBUTES[a] for a in ATTRIBUTE_NAMES]   # [4, 2, 2, 2, 6, 2, 2]
EYE = ATTRIBUTE_NAMES.index("eye_type")             # 5
TEETH = ATTRIBUTE_NAMES.index("has_teeth")          # 6
EYE_START = sum(SIZES[:EYE])                        # 16
assert EYE == len(SIZES) - 2 and TEETH == len(SIZES) - 1, "œil et dents doivent être les deux derniers attributs"


class CNN(nn.Module):
    def __init__(self, dropout=0.0):
        super().__init__()
        self.conv = nn.Sequential(
            nn.Conv2d(1, 16, 3, padding=1), nn.ReLU(),
            nn.Conv2d(16, 16, 3, padding=1), nn.ReLU(), nn.MaxPool2d(2),
            nn.Conv2d(16, 32, 3, padding=1), nn.ReLU(), nn.MaxPool2d(2),
            nn.Conv2d(32, 64, 3, padding=1), nn.ReLU(), nn.MaxPool2d(2),
            nn.AdaptiveAvgPool2d((20, 32))
        )
        self.drop = nn.Dropout(dropout)
        self.fc = nn.Sequential(
            nn.Linear(64 * 20 * 32, 256), nn.ReLU(),
            nn.Linear(256, 64), nn.ReLU(),
            nn.Linear(64, sum(SIZES) - SIZES[EYE] - SIZES[TEETH])
        )

        self.eye_conv = nn.Sequential(
            nn.Conv2d(1, 8, 3, padding=1), nn.ReLU(),
            nn.Conv2d(8, 16, 3, padding=1), nn.ReLU(),
            nn.Conv2d(16, 16, 3, padding=1), nn.ReLU(),
            nn.AdaptiveMaxPool2d(1)
        )
        self.eye_fc = nn.Linear(16, SIZES[EYE])

        self.teeth_conv = nn.Sequential(
            nn.Conv2d(1, 16, 3, padding=1), nn.ReLU(),
            nn.Conv2d(16, 16, 3, padding=1), nn.ReLU(), nn.MaxPool2d(2),
            nn.Conv2d(16, 32, 3, padding=1), nn.ReLU(), nn.MaxPool2d(2),
            nn.Conv2d(32, 32, 3, padding=1), nn.ReLU(),
            nn.AdaptiveMaxPool2d(1)
        )
        self.teeth_fc = nn.Linear(32, SIZES[TEETH])

    def forward(self, x):
        out = self.fc(self.drop(self.conv(x).flatten(1)))
        eye = self.eye_fc(self.eye_conv(x).flatten(1))
        teeth = self.teeth_fc(self.teeth_conv(x).flatten(1))
        return torch.cat([out[:, :EYE_START], eye, teeth], dim=1)


class FlatLogitsClassifier(nn.Module):
    """Adapte un modèle à sortie unique (somme des classes) au format {attribut: scores} de la pipeline."""

    def __init__(self, net: nn.Module):
        super().__init__()
        self.net = net
        self.splits = SIZES

    def forward(self, x: torch.Tensor) -> dict[str, torch.Tensor]:
        parts = torch.split(self.net(x), self.splits, dim=1)
        return dict(zip(ATTRIBUTE_NAMES, parts))
