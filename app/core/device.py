"""Choix du périphérique de calcul (GPU CUDA si disponible, sinon CPU).

Un seul endroit décide où tournent les réseaux : entraînement, évaluation, extraction de
caractéristiques et inférence. Le réglage vient de `TORCH_DEVICE` :

| Valeur | Effet |
|---|---|
| `auto` (défaut) | GPU CUDA s'il est utilisable, sinon CPU |
| `cuda`, `cuda:0` | GPU imposé ; erreur claire si CUDA est absent |
| `cpu` | CPU imposé (conteneur API, tests, machine sans carte) |

Le conteneur API est construit avec PyTorch CPU : `auto` y renvoie donc naturellement `cpu`,
sans configuration particulière.
"""
from __future__ import annotations

import functools
import os

from app.core.logging import get_logger

log = get_logger(__name__)


@functools.lru_cache(maxsize=4)
def resolve_device(requested: str | None = None):
    """Renvoie le `torch.device` à utiliser. Le résultat est mis en cache et journalisé une fois."""
    import torch

    want = (requested or os.getenv("TORCH_DEVICE", "auto")).strip().lower()
    available = torch.cuda.is_available()

    if want in ("", "auto"):
        if not available:
            log.info("calcul sur CPU (aucun GPU CUDA disponible)")
            return torch.device("cpu")
        dev = torch.device("cuda")
    elif want.startswith("cuda"):
        if not available:
            raise RuntimeError(
                f"TORCH_DEVICE={want} mais CUDA est indisponible : vérifier l'installation PyTorch CUDA "
                "et le passage du GPU au conteneur (voir docker-compose.yml)."
            )
        dev = torch.device(want)
    else:
        log.info("calcul sur %s (TORCH_DEVICE=%s)", want, want)
        return torch.device(want)

    idx = dev.index or 0
    props = torch.cuda.get_device_properties(idx)
    log.info(
        "calcul sur GPU %s (%s, %.1f Go, capacité %d.%d, torch %s / CUDA %s)",
        idx, props.name, props.total_memory / 1024**3, props.major, props.minor,
        torch.__version__, torch.version.cuda,
    )
    return dev


def is_cuda(device=None) -> bool:
    return (device or resolve_device()).type == "cuda"


def describe() -> dict:
    """Résumé lisible du matériel utilisé (exposé par l'API et journalisé au démarrage)."""
    import torch

    dev = resolve_device()
    out = {"device": str(dev), "torch": torch.__version__, "cuda_available": torch.cuda.is_available()}
    if dev.type == "cuda":
        props = torch.cuda.get_device_properties(dev.index or 0)
        out |= {"gpu_name": props.name, "gpu_memory_gb": round(props.total_memory / 1024**3, 1),
                "capability": f"{props.major}.{props.minor}", "cuda_version": torch.version.cuda}
    return out


def move(batch, device=None):
    """Déplace un tenseur, ou un dict/liste/tuple de tenseurs, vers le périphérique."""
    dev = device or resolve_device()
    if isinstance(batch, dict):
        return {k: move(v, dev) for k, v in batch.items()}
    if isinstance(batch, (list, tuple)):
        return type(batch)(move(v, dev) for v in batch)
    return batch.to(dev, non_blocking=True) if hasattr(batch, "to") else batch
