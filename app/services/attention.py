"""Cartes d'attention (HiResCAM, variante de Grad-CAM) : quelle zone de l'image a décidé de la
prédiction d'un attribut ?

Principe : on garde l'activation de la dernière couche convolutive qui a encore une résolution
spatiale, on calcule le gradient du score de la classe prédite par rapport à cette activation, et on
multiplie gradient et activation point par point (somme sur les canaux) ; les zones positives sont
celles qui ont poussé vers cette classe. Résultat ramené à la taille de l'image et superposé en couleur.

Pourquoi HiResCAM plutôt que Grad-CAM : Grad-CAM moyenne le gradient sur toute l'image, ce qui
s'annule pour un modèle terminé par des couches denses ou un max pooling (oeil_dents). HiResCAM est
exact dans ces cas, et identique à Grad-CAM pour les CNN terminés par un pooling moyen global.

Couche observée :
- CNN maison (vgg, resnet, mobile, inception) : dernier bloc du tronc avant le pooling global ;
- oeil_dents : branche « œil » pour eye_type, branche « dents » pour has_teeth, tronc sinon.
Chaque CNN est pris dans sa dernière version entraînée, et voit l'image avec son propre
prétraitement (couleur redimensionnée, ou poisson recadré pour oeil_dents).
"""
from __future__ import annotations

import base64
import io
from collections import OrderedDict
from functools import lru_cache

import numpy as np
from PIL import Image

from app.core.attributes import ATTRIBUTES
from app.core.config import Settings, get_settings
from app.core.database import get_conn

_CACHE: OrderedDict = OrderedDict()  # (image, checkpoint, attribut) -> résultat
_CACHE_SIZE = 512


def latest_versions(settings: Settings | None = None) -> dict[str, dict]:
    """Dernière version de chaque CNN candidat dont les poids existent encore."""
    from app.core.candidates import ARCHITECTURES
    from app.services.training import checkpoint_exists

    s = settings or get_settings()
    out = {}
    with get_conn(s.db_path) as conn:
        for arch in ARCHITECTURES:
            for r in conn.execute("SELECT id, version, checkpoint_path, is_champion FROM models WHERE architecture=? "
                                  "ORDER BY version DESC", (arch,)):
                if checkpoint_exists(r["checkpoint_path"]):
                    out[arch] = dict(r)
                    break
    return out


@lru_cache(maxsize=8)
def _load(checkpoint: str):
    from torch import nn

    from app.models.cnn import build_from_checkpoint

    model, _ = build_from_checkpoint(checkpoint)
    for m in model.modules():  # Grad-CAM a besoin des activations intactes
        if isinstance(m, nn.ReLU):
            m.inplace = False
    return model.eval()


def _target_sequence(model, attribute: str):
    """Suite de couches dont on observe la dernière sortie spatiale."""
    net = getattr(model, "net", None)
    if net is not None and hasattr(net, "eye_conv"):  # oeil_dents
        if attribute == "eye_type":
            return net.eye_conv
        if attribute == "has_teeth":
            return net.teeth_conv
        return net.conv
    return model.backbone


def _target_layer(seq, x):
    """Dernier module de `seq` dont la sortie a encore une résolution (H, W > 1)."""
    import torch

    target = None
    with torch.no_grad():
        for child in seq:
            x = child(x)
            if x.dim() == 4 and x.shape[-1] > 1 and x.shape[-2] > 1:
                target = child
    return target


def _smooth(cam: np.ndarray, sigma: float = 3.0) -> np.ndarray:
    """Léger flou gaussien : une couche à max pooling donne des points isolés, peu lisibles."""
    from scipy.ndimage import gaussian_filter

    return gaussian_filter(cam, sigma=sigma)


def _overlay(base: Image.Image, cam: np.ndarray) -> Image.Image:
    """Image en gris atténué + chaleur orange → rouge, opacité proportionnelle à l'attention."""
    gray = np.asarray(base.convert("L"), dtype=np.float32) / 255.0
    bg = 0.35 + 0.65 * gray  # fond atténué pour que la chaleur ressorte
    rgb = np.stack([bg, bg, bg], axis=-1)
    warm_lo, warm_hi = np.array([1.0, 0.78, 0.25]), np.array([0.85, 0.12, 0.10])
    heat = warm_lo[None, None, :] * (1 - cam[..., None]) + warm_hi[None, None, :] * cam[..., None]
    alpha = (np.clip((cam - 0.15) / 0.85, 0, 1) ** 1.2 * 0.75)[..., None]  # le bruit faible reste invisible
    out = rgb * (1 - alpha) + heat * alpha
    return Image.fromarray((np.clip(out, 0, 1) * 255).astype(np.uint8))


def attention_map(image_id: int, arch: str, attribute: str, settings: Settings | None = None) -> dict:
    import torch
    import torch.nn.functional as F

    from app.services.dataset import build_transform, load_input

    s = settings or get_settings()
    if attribute not in ATTRIBUTES:
        raise ValueError(f"attribut inconnu : {attribute}")
    version = latest_versions(s).get(arch)
    if not version:
        raise LookupError(f"aucune version entraînée disponible pour {arch}")
    with get_conn(s.db_path) as conn:
        row = conn.execute("SELECT path, labeled, " + attribute + " AS label FROM images WHERE id=?",
                           (image_id,)).fetchone()
    if not row:
        raise LookupError("image inconnue")

    key = (image_id, version["checkpoint_path"], attribute)
    if key in _CACHE:
        _CACHE.move_to_end(key)
        return _CACHE[key]

    model = _load(version["checkpoint_path"])
    pre = getattr(model, "preprocess", "rgb")
    inp = load_input(row["path"], pre, s)
    x = build_transform(False, s, preprocess=pre)(inp).unsqueeze(0)
    layer = _target_layer(_target_sequence(model, attribute), x)

    store = {}
    handle = layer.register_forward_hook(lambda _m, _i, out: store.__setitem__("act", out))
    try:
        logits = model(x)[attribute]
        probs = torch.softmax(logits, dim=1)[0]
        cls = int(probs.argmax())
        act = store["act"]
        grad, = torch.autograd.grad(logits[0, cls], act)
    finally:
        handle.remove()

    cam = F.relu((grad * act).sum(dim=1, keepdim=True))
    cam = F.interpolate(cam, size=(s.image_height, s.image_width), mode="bilinear", align_corners=False)[0, 0]
    cam = _smooth(cam.detach().numpy())
    cam = cam / cam.max() if cam.max() > 0 else cam

    base = inp.resize((s.image_width, s.image_height)) if inp.size != (s.image_width, s.image_height) else inp
    buf = io.BytesIO()
    _overlay(base, cam).save(buf, format="PNG", optimize=True)
    label = row["label"] if row["labeled"] else None
    result = {
        "image_id": image_id, "arch": arch, "version": version["version"], "is_champion": bool(version["is_champion"]),
        "attribute": attribute, "predicted": cls, "confidence": float(probs[cls]),
        "label": label, "correct": None if label is None else label == cls,
        "image": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(),
    }
    _CACHE[key] = result
    if len(_CACHE) > _CACHE_SIZE:
        _CACHE.popitem(last=False)
    return result
