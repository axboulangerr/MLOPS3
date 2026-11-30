"""Modèles : un tronc + une tête par attribut (MultiHeadClassifier).

Les 4 CNN en compétition (CNN 1 à 4 du schéma) sont écrits à la main et entraînés de zéro :
voir app/models/scratch.py et la liste dans app/core/candidates.py.

Les troncs torchvision ci-dessous ne sont plus candidats. On les garde pour deux usages :
relire les anciens checkpoints, et l'extracteur de caractéristiques (FeatureExtractor) qui sert
à la comparaison sémantique et au drift, pas à la classification.
"""
from __future__ import annotations

import os

import torch
from torch import nn

from app.core.attributes import ATTRIBUTES
from app.core.logging import get_logger

log = get_logger(__name__)

from app.models.scratch import SCRATCH_BACKBONES  # noqa: E402


def _use_pretrained() -> bool:
    return os.getenv("PRETRAINED", "1") == "1"


class MultiHeadClassifier(nn.Module):
    def __init__(self, backbone: nn.Module, feat_dim: int, attributes: dict[str, int] = ATTRIBUTES, dropout=0.2):
        super().__init__()
        self.backbone = backbone
        self.dropout = nn.Dropout(dropout)
        self.heads = nn.ModuleDict({name: nn.Linear(feat_dim, n) for name, n in attributes.items()})

    def forward(self, x: torch.Tensor) -> dict[str, torch.Tensor]:
        feats = self.dropout(self.backbone(x))
        return {name: head(feats) for name, head in self.heads.items()}


class SimpleCNN(nn.Module):
    def __init__(self, out_dim: int = 256):
        super().__init__()

        def block(cin, cout):
            return nn.Sequential(
                nn.Conv2d(cin, cout, 3, padding=1, bias=False),
                nn.BatchNorm2d(cout),
                nn.ReLU(inplace=True),
                nn.Conv2d(cout, cout, 3, padding=1, bias=False),
                nn.BatchNorm2d(cout),
                nn.ReLU(inplace=True),
                nn.MaxPool2d(2),
            )

        self.features = nn.Sequential(block(3, 32), block(32, 64), block(64, 128), block(128, out_dim))
        self.pool = nn.AdaptiveAvgPool2d(1)

    def forward(self, x):
        return torch.flatten(self.pool(self.features(x)), 1)


def _load_tv(fn, weights_enum):
    weights = weights_enum.DEFAULT if _use_pretrained() else None
    try:
        return fn(weights=weights)
    except Exception as exc:  # pas d'accès réseau : on retombe sur une init aléatoire
        log.warning("poids pré-entraînés indisponibles (%s), init aléatoire", exc)
        return fn(weights=None)


def _strip_fc(m):  # ResNet, RegNet
    dim = m.fc.in_features
    m.fc = nn.Identity()
    return m, dim


def _strip_classifier(m):  # MobileNetV3, EfficientNet, DenseNet : la tête entière saute
    first = m.classifier if isinstance(m.classifier, nn.Linear) else next(
        x for x in m.classifier if isinstance(x, nn.Linear))
    m.classifier = nn.Identity()
    return m, first.in_features


def _strip_convnext(m):  # ConvNeXt : on garde LayerNorm + Flatten, on retire le Linear final
    dim = m.classifier[2].in_features
    m.classifier[2] = nn.Identity()
    return m, dim


# nom -> (constructeur torchvision, poids, retrait de la tête)
TORCHVISION_BACKBONES = {
    "cnn2_resnet18": ("resnet18", "ResNet18_Weights", _strip_fc),
    "cnn3_mobilenet_v3": ("mobilenet_v3_small", "MobileNet_V3_Small_Weights", _strip_classifier),
    "cnn4_efficientnet": ("efficientnet_b0", "EfficientNet_B0_Weights", _strip_classifier),
    "resnet34": ("resnet34", "ResNet34_Weights", _strip_fc),
    "resnet50": ("resnet50", "ResNet50_Weights", _strip_fc),
    "densenet121": ("densenet121", "DenseNet121_Weights", _strip_classifier),
    "regnet_y_800mf": ("regnet_y_800mf", "RegNet_Y_800MF_Weights", _strip_fc),
    "mobilenet_v3_large": ("mobilenet_v3_large", "MobileNet_V3_Large_Weights", _strip_classifier),
    "convnext_tiny": ("convnext_tiny", "ConvNeXt_Tiny_Weights", _strip_convnext),
}


def build_backbone(arch: str, in_channels: int = 3) -> tuple[nn.Module, int]:
    from torchvision import models as tvm

    if arch in SCRATCH_BACKBONES:
        return SCRATCH_BACKBONES[arch](in_channels)
    if arch == "cnn1_simple":  # ancien CNN maison (checkpoints historiques)
        return SimpleCNN(256), 256
    if arch not in TORCHVISION_BACKBONES:
        raise ValueError(f"Architecture inconnue : {arch} (attendu : {list(SCRATCH_BACKBONES)})")
    fn, weights, strip = TORCHVISION_BACKBONES[arch]
    return strip(_load_tv(getattr(tvm, fn), getattr(tvm, weights)))


def build_model(arch: str, in_channels: int = 3, preprocess: str = "rgb") -> nn.Module:
    if arch == "cnn5_oeil_dents":  # modèle de l'équipe : entrée 1 canal, sortie à plat découpée par attribut
        from app.models.eye_teeth import CNN, FlatLogitsClassifier

        model = FlatLogitsClassifier(CNN())
        model.preprocess = preprocess
        return model
    backbone, dim = build_backbone(arch, in_channels)
    model = MultiHeadClassifier(backbone, dim)
    model.preprocess = preprocess  # prétraitement attendu en entrée (lu par l'inférence)
    return model


def build_from_checkpoint(path: str, map_location: str = "cpu") -> tuple[MultiHeadClassifier, dict]:
    ckpt = torch.load(path, map_location=map_location, weights_only=False)
    prev = os.environ.get("PRETRAINED")
    os.environ["PRETRAINED"] = "0"  # les poids viennent du checkpoint, inutile de télécharger
    try:
        model = build_model(ckpt["architecture"], ckpt.get("in_channels", 3), ckpt.get("preprocess", "rgb"))
    finally:
        if prev is None:
            os.environ.pop("PRETRAINED", None)
        else:
            os.environ["PRETRAINED"] = prev
    model.load_state_dict(ckpt["state_dict"])
    model.eval()
    return model, ckpt


class FeatureExtractor(nn.Module):
    """ResNet-18 ImageNet gelé : embeddings 512-d pour la comparaison sémantique et le drift."""

    name = "resnet18_imagenet"

    def __init__(self):
        super().__init__()
        backbone, self.dim = build_backbone("cnn2_resnet18")
        self.backbone = backbone.eval()
        for p in self.backbone.parameters():
            p.requires_grad_(False)

    @torch.no_grad()
    def forward(self, x):
        return nn.functional.normalize(self.backbone(x), dim=1)
