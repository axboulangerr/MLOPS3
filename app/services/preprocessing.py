"""Prétraitement des images de poissons pour les 4 CNN : noir et blanc, poisson isolé, recadré, redimensionné.

1. niveaux de gris ;
2. seuillage inversé (traits sombres → blanc) puis fermeture morphologique pour souder les traits ;
3. contours : on garde ceux qui ne touchent pas toute la largeur (le cadre du dessin) et d'aire > 500 ;
4. tout ce qui est hors du poisson devient blanc ; recadrage sur le poisson avec une marge ;
5. redimensionnement en conservant les proportions, complété en blanc et centré, à la taille cible.

Si aucun contour valide n'est trouvé, l'image entière en niveaux de gris est redimensionnée telle quelle.
Utilisé à l'entraînement comme à l'inférence (même fonction), donc sans écart entre les deux.
L'extracteur de caractéristiques (similarité, drift) garde les images couleur d'origine.
"""
from __future__ import annotations

import cv2
import numpy as np
from PIL import Image

PREPROCESS_NAME = "fish_gray_crop_v1"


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


def preprocess_pil(image: Image.Image, target_size: tuple[int, int], margin: int = 5,
                   keep_scale: bool = False) -> Image.Image:
    """Même prétraitement pour une image PIL (upload via l'API)."""
    bgr = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2BGR)
    return Image.fromarray(preprocess_fish_array(bgr, target_size, margin, keep_scale), mode="L")
