"""Drift calibré : un lot tiré de la même loi est stable, un lot décalé est en drift."""
from __future__ import annotations

import numpy as np
import pandas as pd

from app.services.drift import evaluate_drift

NUM = [f"c{i}" for i in range(10)]
CAT = ["pred_a"]


def frame(n, rng, shift=0.0, conf=0.95, split="val"):
    df = pd.DataFrame(rng.normal(size=(n, len(NUM))), columns=NUM)
    df[NUM[:5]] += shift  # décalage sur la moitié des colonnes
    df["pred_a"] = rng.choice(["0", "1"], size=n).astype(str)
    df["mean_confidence"] = np.clip(rng.normal(conf, 0.02, size=n), 0, 1)
    df["split"] = split
    return df


def test_same_distribution_is_stable(env):
    rng = np.random.default_rng(1)
    ref, cur = frame(300, rng), frame(100, rng)
    res = evaluate_drift(ref, cur, NUM, CAT, env)
    assert res["status"] == "stable" and not res["dataset_drift"]
    assert res["alpha_per_column"] < 0.05 / 10  # correction pour le nombre de colonnes


def test_shifted_lot_is_drift_with_reason(env):
    rng = np.random.default_rng(2)
    res = evaluate_drift(frame(300, rng), frame(100, rng, shift=1.0), NUM, CAT, env)
    assert res["status"] == "drift" and res["dataset_drift"]
    assert res["n_drifted"] >= 5 and "colonnes en écart" in res["reasons"][0]


def test_confidence_drop_alone_is_drift(env):
    rng = np.random.default_rng(3)
    res = evaluate_drift(frame(300, rng, conf=0.95), frame(100, rng, conf=0.80), NUM, CAT, env)
    assert res["confidence"]["drop"] and res["status"] == "drift"
    assert res["n_drifted"] == 0
