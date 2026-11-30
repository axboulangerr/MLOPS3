from __future__ import annotations

import numpy as np
import pytest

from app.services.similarity import compare, novelty_threshold


def _unit(x):
    return x / np.linalg.norm(x, axis=1, keepdims=True)


def test_novelty_detects_out_of_distribution():
    rng = np.random.default_rng(0)
    ref = _unit(rng.normal(size=(50, 16)) + np.r_[5, np.zeros(15)])
    near = _unit(rng.normal(size=(5, 16)) + np.r_[5, np.zeros(15)])
    far = _unit(rng.normal(size=(5, 16)) + np.r_[np.zeros(15), 5])
    thr = novelty_threshold(ref, 0.05)
    res = compare(np.vstack([near, far]), ref, thr)
    assert res["is_novel"][5:].all()
    assert res["is_novel"][:5].sum() <= 2


@pytest.mark.parametrize("arch", ["cnn1_vgg", "cnn2_resnet", "cnn3_mobile", "cnn4_inception", "cnn5_oeil_dents"])
def test_architectures_output_one_head_per_attribute(arch, monkeypatch):
    torch = pytest.importorskip("torch")
    monkeypatch.setenv("PRETRAINED", "0")
    from app.core.attributes import ATTRIBUTES
    from app.models.cnn import build_model

    channels = 1 if arch == "cnn5_oeil_dents" else 3
    model = build_model(arch, in_channels=channels).eval()
    limit = 12_000_000 if arch == "cnn5_oeil_dents" else 3_000_000  # réseaux maison, entraînés de zéro
    assert sum(p.numel() for p in model.parameters()) < limit
    with torch.no_grad():
        out = model(torch.randn(2, channels, 160, 256))
    assert {k: v.shape[1] for k, v in out.items()} == ATTRIBUTES


def test_lot_similarity_matrix_separates_distinct_lots(env):
    from app.core.database import get_conn, utcnow
    from app.services.features import to_blob
    from app.services.similarity import lot_similarity_matrix

    rng = np.random.default_rng(1)
    centers = {"lot0": np.r_[5, np.zeros(15)], "lot1": np.r_[5, np.zeros(15)], "lot2": np.r_[np.zeros(15), 5]}
    with get_conn(env.db_path) as conn:
        for lot, c in centers.items():
            conn.execute("INSERT INTO lots(name, path, created_at, updated_at) VALUES (?,?,?,?)", (lot, lot, utcnow(), utcnow()))
            for i, e in enumerate(_unit(rng.normal(size=(30, 16)) + c)):
                cur = conn.execute("INSERT INTO images(lot, filename, path, sha256, split, ingested_at) VALUES (?,?,?,?,?,?)",
                                   (lot, f"{i}.png", "x", "h", "train", utcnow()))
                conn.execute("INSERT INTO image_features(image_id, backbone, dim, embedding, computed_at) VALUES (?,?,?,?,?)",
                             (cur.lastrowid, "test", 16, to_blob(e), utcnow()))
    res = lot_similarity_matrix(env)
    score = {(p["lot_a"], p["lot_b"]): p["score"] for p in res["pairs"]}
    assert res["lots"] == ["lot0", "lot1", "lot2"]
    assert score[("lot0", "lot1")] > 0.7
    assert score[("lot0", "lot2")] < 0.1 and score[("lot1", "lot2")] < 0.1
