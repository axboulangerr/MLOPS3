"""Changement de champion seulement si l'écart est significatif (bootstrap apparié)."""
from __future__ import annotations

import numpy as np

from app.core.database import get_conn, utcnow


def _models(env):
    with get_conn(env.db_path) as conn:
        conn.execute("INSERT INTO training_runs(id, dataset_version, status, started_at) VALUES (1,'x','running',?)", (utcnow(),))
        conn.execute("INSERT INTO models(id, training_run_id, architecture, version, checkpoint_path, dataset_version, "
                     "val_mean_f1, val_exact_match, metrics_json, is_champion, created_at) "
                     "VALUES (1,1,'cnn1_vgg',1,'champ.pt','x',0.95,0.5,'{}',1,?)", (utcnow(),))
        conn.execute("INSERT INTO training_runs(id, dataset_version, status, started_at) VALUES (2,'y','running',?)", (utcnow(),))
        conn.execute("INSERT INTO models(id, training_run_id, architecture, version, checkpoint_path, dataset_version, "
                     "val_mean_f1, val_exact_match, metrics_json, is_champion, created_at) "
                     "VALUES (2,2,'cnn4_inception',1,'cand.pt','y',0.96,0.5,'{}',0,?)", (utcnow(),))


def _patch(monkeypatch, p_better):
    import app.services.evaluation as ev
    import app.services.selection as sel

    monkeypatch.setattr(sel, "checkpoint_exists", lambda _p: True)
    monkeypatch.setattr("app.models.cnn.build_from_checkpoint", lambda _p: (None, {}))
    monkeypatch.setattr(sel, "evaluate", lambda *_a, **_k: {"mean_f1": 0.95})
    monkeypatch.setattr(sel, "labeled_rows", lambda *_a, **_k: [])
    monkeypatch.setattr(sel, "_register_in_mlflow", lambda *_a, **_k: None)
    monkeypatch.setattr(ev, "paired_comparison", lambda a, b, s=None: {"p_better": p_better})


def test_small_gap_keeps_champion(env, monkeypatch):
    from app.services.selection import get_champion, select_best_model

    _models(env)
    _patch(monkeypatch, 0.65)
    res = select_best_model(2)
    assert not res["changed"] and get_champion()["id"] == 1 and res["comparison"]["p_better"] == 0.65


def test_significant_gap_promotes(env, monkeypatch):
    from app.services.selection import get_champion, select_best_model

    _models(env)
    _patch(monkeypatch, 0.99)
    assert select_best_model(2)["changed"] and get_champion()["id"] == 2


def test_weighted_f1_matches_sklearn():
    from sklearn.metrics import f1_score

    from app.services.evaluation import _weighted_f1

    rng = np.random.default_rng(0)
    y, p = rng.integers(0, 4, 60), rng.integers(0, 4, 60)
    assert abs(_weighted_f1(y, p, 4, np.ones((1, 60)))[0] - f1_score(y, p, average="macro")) < 1e-9
