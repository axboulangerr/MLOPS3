"""Chargement des images depuis SQLite pour l'entraînement / l'inférence."""
from __future__ import annotations

import hashlib

import torch
from PIL import Image
from torch.utils.data import Dataset

from app.core.attributes import ATTRIBUTE_NAMES
from app.core.config import Settings, get_settings
from app.core.database import get_conn

IMAGENET_MEAN = [0.485, 0.456, 0.406]
IMAGENET_STD = [0.229, 0.224, 0.225]


RGB = "rgb"    # images couleur d'origine (extracteur de caractéristiques)
GRAY = "gray"  # image d'origine convertie en niveaux de gris, sans recadrage
# Anciennes recettes par détourage de contours (modèles déjà entraînés avec elles).
CROP = "fish_gray_crop_v1"
CROP_INV = "fish_crop_inv"
# Recette en service pour les 5 CNN : cadre du dessin retiré, grain blanchi, image centrée
# (app/services/preprocessing.py), puis pixels inversés (1 - x) : fond = 0, poisson = valeurs
# fortes, ce dont ont besoin les branches œil / dents qui finissent par un max pooling global.
FRAME_INV = "fish_frame_inv"
# Recettes dont la sortie est déjà noir et blanc, à la bonne taille, et doit être inversée.
INVERTED = {CROP_INV, FRAME_INV}


class Invert:
    """Tenseur dans [0, 1] → 1 - x (fond blanc à 0)."""

    def __call__(self, x):
        return 1.0 - x


def build_transform(train: bool, settings: Settings | None = None, strong: bool = False, preprocess: str = RGB,
                    augment: bool = True):
    """Transformations tensorielles. `strong` : augmentation forte (entraînement de zéro sur peu d'images).

    preprocess = RGB : image couleur redimensionnée, normalisation ImageNet (3 canaux).
    Sinon : l'image arrive déjà prétraitée (noir et blanc, recadrée, à la bonne taille, cf.
    app/services/preprocessing.py) ; normalisation sur 1 canal.
    Le miroir horizontal est sans risque : aucun des 7 attributs ne dépend du sens du poisson.
    augment=False : aucune augmentation, même à l'entraînement (recette du CNN 5).
    """
    from torchvision import transforms as T

    s = settings or get_settings()
    size = (s.image_height, s.image_width)
    gray = preprocess != RGB                    # entrée sur 1 canal
    already_sized = preprocess not in (RGB, GRAY)  # le recadrage noir et blanc fournit déjà la bonne taille
    ops = [] if already_sized else [T.Resize(size)]
    if not augment:
        pass
    elif train and strong:
        ops += [
            T.RandomHorizontalFlip(),
            T.RandomAffine(degrees=8, translate=(0.06, 0.06), scale=(0.88, 1.12), shear=5, fill=255 if gray else 245),
            T.ColorJitter(brightness=0.25, contrast=0.25),
            T.RandomApply([T.GaussianBlur(3, sigma=(0.1, 1.0))], p=0.3),
        ]
    elif train:
        ops += [
            T.RandomAffine(degrees=4, translate=(0.03, 0.03), scale=(0.95, 1.05), fill=245),
            T.ColorJitter(brightness=0.15, contrast=0.15),
        ]
    if preprocess in INVERTED:
        ops += [T.ToTensor(), Invert()]
    else:
        ops += [T.ToTensor(), T.Normalize([0.5], [0.5]) if gray else T.Normalize(IMAGENET_MEAN, IMAGENET_STD)]
    return T.Compose(ops)


def load_image(path: str) -> Image.Image:
    with Image.open(path) as im:
        return im.convert("RGB")


def load_input(path: str, preprocess: str = RGB, settings: Settings | None = None) -> Image.Image:
    """Image d'entrée d'un modèle : couleur d'origine, ou prétraitée en noir et blanc (1 canal)."""
    if preprocess == RGB:
        return load_image(path)
    if preprocess == GRAY:
        with Image.open(path) as im:
            return im.convert("L")
    from app.services.preprocessing import preprocess_file

    s = settings or get_settings()
    return Image.fromarray(preprocess_file(path, preprocess, (s.image_height, s.image_width)), mode="L")


class FishDataset(Dataset):
    def __init__(self, rows: list[dict], transform, with_labels: bool = True, preprocess: str = RGB,
                 settings: Settings | None = None):
        self.rows = rows
        self.transform = transform
        self.with_labels = with_labels
        self.preprocess = preprocess
        self.settings = settings
        self._cache: dict[int, Image.Image] = {}  # le prétraitement est fait une fois par image

    def __len__(self):
        return len(self.rows)

    def _input(self, idx: int) -> Image.Image:
        if idx not in self._cache:
            self._cache[idx] = load_input(self.rows[idx]["path"], self.preprocess, self.settings)
        return self._cache[idx]

    def __getitem__(self, idx):
        row = self.rows[idx]
        x = self.transform(self._input(idx))
        if not self.with_labels:
            return x, row["id"]
        y = {a: torch.tensor(int(row[a]), dtype=torch.long) for a in ATTRIBUTE_NAMES}
        return x, y


def labeled_rows(split: str | None = None, settings: Settings | None = None) -> list[dict]:
    s = settings or get_settings()
    q = "SELECT * FROM images WHERE labeled=1"
    args: tuple = ()
    if split:
        q += " AND split=?"
        args = (split,)
    with get_conn(s.db_path) as conn:
        return [dict(r) for r in conn.execute(q + " ORDER BY lot, filename", args)]


def lot_rows(lot: str, settings: Settings | None = None) -> list[dict]:
    s = settings or get_settings()
    with get_conn(s.db_path) as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM images WHERE lot=? ORDER BY filename", (lot,))]


def dataset_version(settings: Settings | None = None) -> tuple[str, int, int]:
    """Version des données étiquetées = hash (image, étiquettes). Change dès qu'une annotation arrive."""
    rows = labeled_rows(settings=settings)
    h = hashlib.sha256()
    for r in rows:
        h.update(f"{r['sha256']}:{','.join(str(r[a]) for a in ATTRIBUTE_NAMES)}:{r['split']}".encode())
    n_train = sum(r["split"] == "train" for r in rows)
    return h.hexdigest()[:12], n_train, len(rows) - n_train
