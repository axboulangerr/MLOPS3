"""Banc d'essai des architectures candidates, par validation croisée sur le split *train* uniquement.

Les images de validation (split val) ne sont jamais utilisées ici : elles restent réservées
au choix du champion dans la pipeline, pour que cette sélection reste honnête.

Usage :
    PYTHONPATH=. .venv/bin/python scripts/benchmark_models.py                       # candidats par défaut
    PYTHONPATH=. .venv/bin/python scripts/benchmark_models.py resnet34 'cnn4_efficientnet:{"backbone_mult":1.0}'
Résultats : tableau sur la sortie standard + storage/reports/benchmark_<date>.json
"""
from __future__ import annotations

import json
import sys
import time

import numpy as np

from app.core.config import get_settings
from app.core.database import utcnow
from app.services.dataset import labeled_rows
from app.services.training import evaluate, fit_model, hparams_for

from app.core.candidates import ARCHITECTURES as DEFAULT_CANDIDATES  # noqa: E402

N_FOLDS = 3


def parse(spec: str) -> tuple[str, dict]:
    arch, _, js = spec.partition(":")
    return arch, (json.loads(js) if js else {})


def main(specs: list[str]) -> None:
    s = get_settings()
    rows = labeled_rows("train", s)
    folds = [rows[i::N_FOLDS] for i in range(N_FOLDS)]
    print(f"{len(rows)} images d'entraînement, {N_FOLDS} plis, {s.torch_threads} threads\n", flush=True)
    results = []
    for spec in specs:
        arch, overrides = parse(spec)
        hp = hparams_for(arch, s, overrides)
        scores, exact, t0 = [], [], time.time()
        for k in range(N_FOLDS):
            fit_rows = [r for j, f in enumerate(folds) if j != k for r in f]
            model = fit_model(arch, fit_rows, hp, s)
            m = evaluate(model, folds[k], s)
            scores.append(m["mean_f1"])
            exact.append(m["exact_match"])
        res = {"spec": spec, "arch": arch, "hparams": hp, "cv_mean_f1": float(np.mean(scores)),
               "cv_std_f1": float(np.std(scores)), "cv_exact_match": float(np.mean(exact)),
               "seconds_per_fit": (time.time() - t0) / N_FOLDS}
        results.append(res)
        print(f"{spec:<45} F1 {res['cv_mean_f1']:.3f} ± {res['cv_std_f1']:.3f}  exact {res['cv_exact_match']:.3f}"
              f"  {res['seconds_per_fit']:.0f} s/entraînement", flush=True)

    results.sort(key=lambda r: r["cv_mean_f1"], reverse=True)
    out = s.reports_dir / f"benchmark_{utcnow().replace(' ', 'T').replace(':', '')}.json"
    out.write_text(json.dumps(results, indent=2))
    print(f"\nClassement → {out}")
    for r in results:
        print(f"  {r['cv_mean_f1']:.3f}  {r['spec']}")


if __name__ == "__main__":
    main(sys.argv[1:] or DEFAULT_CANDIDATES)
