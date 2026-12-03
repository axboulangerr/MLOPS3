"""Prétraitement des images de poissons, appliqué à chaque image de chaque lot avant les CNN.

Trois recettes coexistent, désignées par leur nom (c'est ce nom qui est stocké dans le
checkpoint, pour que l'inférence refasse exactement le même traitement que l'entraînement) :

- `fish_frame_inv` (FRAME_INV) — recette en service, appliquée à tous les CNN :
  1. niveaux de gris ;
  2. retrait du cadre : dans les 15 % de bord, toute ligne / colonne nettement plus sombre
     que la médiane de l'image est repassée en blanc (c'est le trait du cadre du dessin) ;
  3. retrait du grain : tout pixel au-dessus de 200 devient blanc pur (fond propre) ;
  4. redimensionnement en conservant les proportions, centré sur un canevas blanc.
  L'inversion des pixels (1 - x/255 : fond à 0, poisson en valeurs fortes) est faite ensuite
  côté tenseur, dans build_transform (app/services/dataset.py).

- `fish_gray_crop_v1` / `fish_crop_inv` — ancienne recette par détourage de contours
  (seuillage inversé, fermeture morphologique, plus grand contour, recadrage). Conservée
  pour que les modèles déjà entraînés avec elle restent rejouables à l'identique.

Utilisé à l'entraînement comme à l'inférence (même fonction), donc sans écart entre les deux.
L'extracteur de caractéristiques (similarité, drift) garde les images couleur d'origine.
"""
from __future__ import annotations

import cv2
import numpy as np
from PIL import Image

PREPROCESS_NAME = "fish_gray_crop_v1"   # ancienne recette : détourage + redimensionnement
CROP_INV_NAME = "fish_crop_inv"         # ancienne recette : détourage sans redimensionnement
FRAME_INV_NAME = "fish_frame_inv"       # recette en service : cadre retiré, grain nettoyé, centré

# Réglages de la recette FRAME_INV.
FRAME_MARGIN_ECART = 15    # écart minimal à la médiane pour qu'une ligne / colonne soit un cadre
FRAME_ZONE = 0.15          # part de l'image, à chaque bord, où l'on cherche le cadre
GRAIN_THRESHOLD = 200      # au-dessus : grain du papier → blanc pur


def resize_with_padding(gray: np.ndarray, target_size: tuple[int, int], fill: int = 255) -> np.ndarray:
    """Redimensionne en gardant les proportions puis complète en blanc ; target_size = (hauteur, largeur)."""
    th, tw = target_size
    h, w = gray.shape[:2]
    scale = min(th / h, tw / w)
    nh, nw = max(1, round(h * scale)), max(1, round(w * scale))
    interp = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
    resized = cv2.resize(gray, (nw, nh), interpolation=interp)
    canvas = np.full((th, tw), fill, dtype=np.uint8)
    y0, x0 = (th - nh) // 2, (tw - nw) // 2
    canvas[y0:y0 + nh, x0:x0 + nw] = resized
    return canvas


def center_on_canvas(gray: np.ndarray, target_size: tuple[int, int], fill: int = 255) -> np.ndarray:
    """Centre l'image sur un fond blanc sans la redimensionner (taille réelle du poisson conservée)."""
    th, tw = target_size
    h, w = min(gray.shape[0], th), min(gray.shape[1], tw)
    canvas = np.full((th, tw), fill, dtype=np.uint8)
    y0, x0 = (th - h) // 2, (tw - w) // 2
    canvas[y0:y0 + h, x0:x0 + w] = gray[:h, :w]
    return canvas


def remove_frame(gray: np.ndarray, ecart: int = FRAME_MARGIN_ECART, zone: float = FRAME_ZONE) -> np.ndarray:
    """Efface le cadre du dessin : près des bords, les lignes / colonnes nettement sombres passent en blanc.

    On compare chaque ligne (resp. colonne) à la médiane des lignes (resp. colonnes) : le trait du
    cadre fait chuter la moyenne de sa ligne, pas le poisson qui n'occupe qu'une partie de la largeur.
    Seuls les bords (`zone` de chaque côté) sont examinés, pour ne jamais toucher au poisson.
    """
    out = gray.copy()
    h, w = out.shape[:2]
    lignes = out.mean(axis=1)
    colonnes = out.mean(axis=0)
    ref_l = np.median(lignes)
    ref_c = np.median(colonnes)

    for y in range(h):
        if (y < h * zone or y > h * (1 - zone)) and lignes[y] < ref_l - ecart:
            out[y, :] = 255
    for x in range(w):
        if (x < w * zone or x > w * (1 - zone)) and colonnes[x] < ref_c - ecart:
            out[:, x] = 255
    return out


def preprocess_frame_array(img_bgr: np.ndarray, target_size: tuple[int, int],
                           ecart: int = FRAME_MARGIN_ECART, zone: float = FRAME_ZONE,
                           grain_threshold: int = GRAIN_THRESHOLD) -> np.ndarray:
    """Recette FRAME_INV : gris → cadre retiré → grain blanchi → centré sur canevas blanc."""
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY) if img_bgr.ndim == 3 else img_bgr
    gray = remove_frame(gray, ecart, zone)   # renvoie déjà une copie
    gray[gray > grain_threshold] = 255
    return resize_with_padding(gray, target_size)


def preprocess_fish_array(img_bgr: np.ndarray, target_size: tuple[int, int], margin: int = 5,
                          keep_scale: bool = False) -> np.ndarray:
    """keep_scale=True : recette du notebook de l'équipe (centrage sans redimensionnement)."""
    fit = center_on_canvas if keep_scale else resize_with_padding
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)

    _, binary = cv2.threshold(gray, 220, 255, cv2.THRESH_BINARY_INV)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    closed = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)

    contours, _ = cv2.findContours(closed, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    h, w = gray.shape
    valid = [c for c in contours
             if cv2.boundingRect(c)[2] < w - 10 and cv2.contourArea(c) > 500]

    if not valid:
        return fit(gray, target_size)

    mask = np.zeros_like(gray)
    cv2.drawContours(mask, valid, -1, 255, -1)

    extracted = gray.copy()
    extracted[mask == 0] = 255

    x, y, bw, bh = cv2.boundingRect(np.vstack(valid))
    x0, y0 = max(x - margin, 0), max(y - margin, 0)
    x1, y1 = min(x + bw + margin, w), min(y + bh + margin, h)
    cropped = extracted[y0:y1, x0:x1]
    return fit(cropped, target_size)


def preprocess_fish_image(image_path: str, target_size: tuple[int, int], margin: int = 5,
                          keep_scale: bool = False) -> np.ndarray:
    img = cv2.imread(str(image_path))
    if img is None:
        raise FileNotFoundError(image_path)
    return preprocess_fish_array(img, target_size, margin, keep_scale)


# --------------------------------------------------------------- aiguillage par nom de recette
RECIPES: tuple[str, ...] = (FRAME_INV_NAME, CROP_INV_NAME, PREPROCESS_NAME)


def apply_recipe(img_bgr: np.ndarray, recipe: str, target_size: tuple[int, int]) -> np.ndarray:
    """Applique la recette désignée par son nom. Seul endroit où les noms sont interprétés."""
    if recipe == FRAME_INV_NAME:
        return preprocess_frame_array(img_bgr, target_size)
    return preprocess_fish_array(img_bgr, target_size, keep_scale=recipe == CROP_INV_NAME)


def preprocess_file(image_path: str, recipe: str, target_size: tuple[int, int]) -> np.ndarray:
    """Prétraite une image d'un lot (chemin sur disque) selon la recette demandée."""
    img = cv2.imread(str(image_path))
    if img is None:
        raise FileNotFoundError(image_path)
    return apply_recipe(img, recipe, target_size)


def preprocess_pil(image: Image.Image, recipe: str, target_size: tuple[int, int]) -> Image.Image:
    """Même prétraitement pour une image PIL (upload via l'API)."""
    bgr = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2BGR)
    return Image.fromarray(apply_recipe(bgr, recipe, target_size), mode="L")
