"""Description des architectures pour le schéma de la page Modèles.

On fait passer une image vide dans le modèle et on relève la forme de sortie de chaque bloc :
le schéma reflète donc toujours le code réel (app/models/scratch.py, app/models/eye_teeth.py).
"""
from __future__ import annotations

from functools import lru_cache

import torch
from torch import nn

from app.core.attributes import ATTRIBUTES

FAMILIES = {
    "cnn1_vgg": "VGG · convolutions empilées",
    "cnn2_resnet": "ResNet · blocs résiduels",
    "cnn3_mobile": "MobileNet · convolutions séparables",
    "cnn4_inception": "Inception · branches multi-échelles",
    "cnn5_oeil_dents": "Multi-branches · œil et dents",
}


def _conv_label(conv: nn.Conv2d) -> str:
    k = conv.kernel_size[0]
    if conv.groups > 1 and conv.groups == conv.in_channels:
        return f"Conv séparable {k}×{k}"
    return f"Conv {k}×{k}" + (f" /{conv.stride[0]}" if conv.stride[0] > 1 else "")


def _label(module: nn.Module) -> tuple[str, str]:
    """(type de bloc pour le dessin, libellé lisible)."""
    from app.models.scratch import InceptionBlock, InvertedResidual, ResidualBlock

    if isinstance(module, ResidualBlock):
        return "block", "Bloc résiduel"
    if isinstance(module, InvertedResidual):
        return "block", "Bloc inversé + SE"
    if isinstance(module, InceptionBlock):
        return "block", "Inception"
    if isinstance(module, (nn.MaxPool2d, nn.AvgPool2d)):
        return "pool", "Max pooling"
    if isinstance(module, nn.Sequential):
        kids = list(module)
        if any(isinstance(k, (nn.AdaptiveAvgPool2d, nn.AdaptiveMaxPool2d)) for k in kids) and any(
                isinstance(k, nn.Flatten) for k in kids):
            return "flat", "Pool global"
        convs = [k for k in kids if isinstance(k, nn.Conv2d)]
        inner = [k for k in kids if isinstance(k, nn.Sequential)]
        if convs:
            return "conv", _conv_label(convs[0])
        if inner and isinstance(kids[-1], nn.MaxPool2d):
            return "conv", f"{len(inner)} conv 3×3 + pool"
    if isinstance(module, nn.Conv2d):
        return "conv", _conv_label(module)
    return "conv", module.__class__.__name__


def _trace(seq: nn.Sequential, x: torch.Tensor) -> tuple[list[dict], torch.Tensor]:
    """Parcourt un Sequential ; regroupe Conv2d + ReLU pour les modèles écrits « à plat »."""
    layers: list[dict] = []
    for child in seq:
        x = child(x)
        if isinstance(child, (nn.ReLU, nn.Dropout)):
            continue
        if isinstance(child, (nn.AdaptiveAvgPool2d, nn.AdaptiveMaxPool2d)):
            kind, label = ("flat", "Max global") if x.shape[-1] == 1 else ("pool", "Pool adaptatif")
        else:
            kind, label = _label(child)
        shape = list(x.shape[1:]) if x.dim() == 4 else [int(x.shape[1]), 1, 1]
        layers.append({"kind": kind, "label": label, "shape": shape})
    return layers, x


@lru_cache(maxsize=None)
def describe_architecture(arch: str) -> dict:
    from app.models.cnn import build_model

    in_ch = 1 if arch == "cnn5_oeil_dents" else 3
    model = build_model(arch, in_channels=in_ch).eval()
    params = sum(p.numel() for p in model.parameters())
    x = torch.zeros(1, in_ch, 160, 256)
    heads = [{"attribute": a, "classes": k} for a, k in ATTRIBUTES.items()]
    out = {"arch": arch, "family": FAMILIES.get(arch, ""), "params": params, "input": [in_ch, 160, 256],
           "heads": heads, "branches": []}

    with torch.no_grad():
        if hasattr(model, "backbone"):
            layers, feats = _trace(model.backbone, x)
            out["layers"] = layers
            out["dense"] = []  # une tête linéaire par attribut directement après le pool global
            out["features"] = int(feats.shape[1])
        else:  # cnn5 : tronc conv + couches denses, et deux branches dédiées
            net = model.net
            layers, feats = _trace(net.conv, x)
            out["layers"] = layers
            out["features"] = int(feats.flatten(1).shape[1])
            out["dense"] = [m.out_features for m in net.fc if isinstance(m, nn.Linear)]
            out["dense_targets"] = "écailles, nageoires, queue"
            for name, conv, fc in (("Œil", net.eye_conv, net.eye_fc), ("Dents", net.teeth_conv, net.teeth_fc)):
                b_layers, _ = _trace(conv, x)
                out["branches"].append({"name": name, "layers": b_layers, "outputs": fc.out_features})
    return out
