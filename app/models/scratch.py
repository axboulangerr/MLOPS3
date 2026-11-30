"""Les 4 CNN de Léviathan, écrits à la main et entraînés de zéro (aucun poids pré-entraîné).

Chaque tronc prend une image C×160×256 (C = 1 en noir et blanc prétraité, cf. preprocessing.py) et renvoie un vecteur de caractéristiques ;
`MultiHeadClassifier` (cnn.py) y ajoute une tête linéaire par attribut.
Les quatre familles sont volontairement différentes, pour que la mise en concurrence ait un sens :

- cnn1_vgg       : convolutions 3×3 empilées + max-pooling (famille VGG)
- cnn2_resnet    : blocs résiduels avec raccourcis (famille ResNet)
- cnn3_mobile    : blocs inversés à convolutions séparables en profondeur + squeeze-excitation
                   (famille MobileNet, très léger)
- cnn4_inception : blocs multi-échelles à branches parallèles 1×1 / 3×3 / 5×5 / pooling
                   (famille Inception : détails fins — dents, œil — et formes globales — queue)

Tous commencent par réduire vite la résolution (convolution de pas 2) pour rester rapides sur CPU.
"""
from __future__ import annotations

import torch
from torch import nn


def conv_bn(cin: int, cout: int, k: int = 3, stride: int = 1, groups: int = 1, act: bool = True) -> nn.Sequential:
    layers: list[nn.Module] = [
        nn.Conv2d(cin, cout, k, stride=stride, padding=k // 2, groups=groups, bias=False),
        nn.BatchNorm2d(cout),
    ]
    if act:
        layers.append(nn.ReLU(inplace=True))
    return nn.Sequential(*layers)


def global_pool() -> nn.Sequential:
    return nn.Sequential(nn.AdaptiveAvgPool2d(1), nn.Flatten())


# --------------------------------------------------------------------------- CNN 1 : VGG
def vgg_net(in_channels: int = 3) -> tuple[nn.Module, int]:
    def stage(cin, cout):
        return nn.Sequential(conv_bn(cin, cout), conv_bn(cout, cout), nn.MaxPool2d(2))

    net = nn.Sequential(
        conv_bn(in_channels, 32, k=5, stride=2),   # 80×128
        stage(32, 48),                   # 40×64
        stage(48, 96),                   # 20×32
        stage(96, 160),                  # 10×16
        stage(160, 256),                 # 5×8
        global_pool(),
    )
    return net, 256


# --------------------------------------------------------------------------- CNN 2 : ResNet
class ResidualBlock(nn.Module):
    def __init__(self, cin: int, cout: int, stride: int = 1):
        super().__init__()
        self.body = nn.Sequential(conv_bn(cin, cout, stride=stride), conv_bn(cout, cout, act=False))
        self.shortcut = (nn.Identity() if stride == 1 and cin == cout
                         else conv_bn(cin, cout, k=1, stride=stride, act=False))
        self.act = nn.ReLU(inplace=True)

    def forward(self, x):
        return self.act(self.body(x) + self.shortcut(x))


def resnet_net(in_channels: int = 3) -> tuple[nn.Module, int]:
    net = nn.Sequential(
        conv_bn(in_channels, 32, k=5, stride=2),        # 80×128
        nn.MaxPool2d(2),                      # 40×64
        ResidualBlock(32, 32),
        ResidualBlock(32, 64, stride=2),      # 20×32
        ResidualBlock(64, 64),
        ResidualBlock(64, 128, stride=2),     # 10×16
        ResidualBlock(128, 128),
        ResidualBlock(128, 256, stride=2),    # 5×8
        global_pool(),
    )
    return net, 256


# --------------------------------------------------------------------------- CNN 3 : MobileNet
class SqueezeExcite(nn.Module):
    def __init__(self, c: int, r: int = 4):
        super().__init__()
        self.gate = nn.Sequential(nn.AdaptiveAvgPool2d(1), nn.Conv2d(c, c // r, 1), nn.ReLU(inplace=True),
                                  nn.Conv2d(c // r, c, 1), nn.Sigmoid())

    def forward(self, x):
        return x * self.gate(x)


class InvertedResidual(nn.Module):
    """Expansion 1×1 → convolution séparable 3×3 → squeeze-excitation → projection 1×1."""

    def __init__(self, cin: int, cout: int, stride: int = 1, expand: int = 4):
        super().__init__()
        mid = cin * expand
        self.body = nn.Sequential(
            conv_bn(cin, mid, k=1),
            conv_bn(mid, mid, k=3, stride=stride, groups=mid),
            SqueezeExcite(mid),
            conv_bn(mid, cout, k=1, act=False),
        )
        self.residual = stride == 1 and cin == cout

    def forward(self, x):
        y = self.body(x)
        return x + y if self.residual else y


def mobile_net(in_channels: int = 3) -> tuple[nn.Module, int]:
    net = nn.Sequential(
        conv_bn(in_channels, 24, k=3, stride=2),                # 80×128
        InvertedResidual(24, 40, stride=2, expand=2), # 40×64
        InvertedResidual(40, 40),
        InvertedResidual(40, 64, stride=2),           # 20×32
        InvertedResidual(64, 64),
        InvertedResidual(64, 96, stride=2),           # 10×16
        InvertedResidual(96, 96),
        InvertedResidual(96, 160, stride=2),          # 5×8
        conv_bn(160, 256, k=1),
        global_pool(),
    )
    return net, 256


# --------------------------------------------------------------------------- CNN 4 : Inception
class InceptionBlock(nn.Module):
    """Quatre branches en parallèle, concaténées : 1×1, 3×3, 5×5 (deux 3×3), max-pool + 1×1."""

    def __init__(self, cin: int, b: int):
        super().__init__()
        self.b1 = conv_bn(cin, b, k=1)
        self.b3 = nn.Sequential(conv_bn(cin, b, k=1), conv_bn(b, b))
        self.b5 = nn.Sequential(conv_bn(cin, b // 2, k=1), conv_bn(b // 2, b), conv_bn(b, b))
        self.bp = nn.Sequential(nn.MaxPool2d(3, stride=1, padding=1), conv_bn(cin, b, k=1))

    def forward(self, x):
        return torch.cat([self.b1(x), self.b3(x), self.b5(x), self.bp(x)], dim=1)


def inception_net(in_channels: int = 3) -> tuple[nn.Module, int]:
    net = nn.Sequential(
        conv_bn(in_channels, 32, k=5, stride=2),     # 80×128
        nn.MaxPool2d(2),                   # 40×64
        conv_bn(32, 64),
        InceptionBlock(64, 24),            # 96 canaux
        nn.MaxPool2d(2),                   # 20×32
        InceptionBlock(96, 32),            # 128
        InceptionBlock(128, 32),           # 128
        nn.MaxPool2d(2),                   # 10×16
        InceptionBlock(128, 48),           # 192
        nn.MaxPool2d(2),                   # 5×8
        InceptionBlock(192, 64),           # 256
        global_pool(),
    )
    return net, 256


SCRATCH_BACKBONES = {
    "cnn1_vgg": vgg_net,
    "cnn2_resnet": resnet_net,
    "cnn3_mobile": mobile_net,
    "cnn4_inception": inception_net,
}
