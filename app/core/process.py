"""Exécution isolée des étapes de la pipeline.

Sur macOS, un processus *forké* (ce que fait le task runner d'Airflow) se bloque dès qu'il
importe ou utilise numpy/OpenBLAS ou PyTorch (pools de threads, libdispatch). On exécute
donc chaque étape dans un interpréteur Python neuf (multiprocessing « spawn »), en ne
passant que le *nom* de la fonction : rien de lourd n'est importé dans le processus forké.
Sous Linux/Docker : import et appel directs.
Forcer le comportement : TORCH_ISOLATE=1 (toujours isoler) ou 0 (jamais).
"""
from __future__ import annotations

import importlib
import multiprocessing as mp
import os
import sys
from typing import Any


def _should_isolate() -> bool:
    flag = os.getenv("TORCH_ISOLATE")
    if flag is not None:
        return flag == "1"
    return sys.platform == "darwin"


def _call(target: str, args: tuple, kwargs: dict) -> Any:
    module, _, name = target.partition(":")
    return getattr(importlib.import_module(module), name)(*args, **kwargs)


def _call_traced(target: str, args: tuple, kwargs: dict, carrier: dict) -> Any:
    """Dans le Python neuf : les logs de l'étape restent rattachés à sa trace et à son lot."""
    from app.core import telemetry

    with telemetry.continue_from(carrier):
        return _call(target, args, kwargs)


def run_isolated(target: str, *args: Any, **kwargs: Any) -> Any:
    """Appelle `target` (« module:fonction ») dans un Python neuf sur macOS, directement ailleurs.

    L'appel est tracé par OpenTelemetry (une trace par étape) quand un collecteur est configuré.
    """
    from app.core import telemetry

    with telemetry.step(target, args) as carrier:
        if not _should_isolate():
            res = _call(target, args, kwargs)
        else:
            with mp.get_context("spawn").Pool(1) as pool:
                res = pool.apply(_call_traced, (target, args, kwargs, carrier))
    telemetry.record_result(target, res)
    return res
