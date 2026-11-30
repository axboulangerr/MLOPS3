"""Plan d'annotation sous budget, sur des embeddings synthétiques (3 « styles » d'images)."""
from __future__ import annotations

import numpy as np

from app.core.database import get_conn, utcnow
from app.services.annotation_plan import plan_annotations
from app.services.features import to_blob

STYLE = {"A": np.r_[5, np.zeros(15)], "B": np.r_[np.zeros(15), 5], "C": np.r_[np.zeros(7), 5, np.zeros(8)]}


def _add_lot(conn, rng, lot, style, n, labeled):
    conn.execute("INSERT INTO lots(name, path, created_at, updated_at) VALUES (?,?,?,?)", (lot, lot, utcnow(), utcnow()))
    emb = rng.normal(size=(n, 16)) + STYLE[style]
    for i, e in enumerate(emb / np.linalg.norm(emb, axis=1, keepdims=True)):
        cur = conn.execute(
            "INSERT INTO images(lot, filename, path, sha256, split, labeled, ingested_at) VALUES (?,?,?,?,?,?,?)",
            (lot, f"{i}.png", "x", "h", "train", int(labeled), utcnow()))
        conn.execute("INSERT INTO image_features(image_id, backbone, dim, embedding, computed_at) VALUES (?,?,?,?,?)",
                     (cur.lastrowid, "test", 16, to_blob(e), utcnow()))


def test_plan_allocates_a_sample_per_novel_lot(env, monkeypatch):
    monkeypatch.setenv("ANNOTATION_BUDGET", "500")
    rng = np.random.default_rng(0)
    with get_conn(env.db_path) as conn:
        _add_lot(conn, rng, "lot0", "A", 40, labeled=True)    # référence annotée, hors budget
        _add_lot(conn, rng, "lot1", "A", 30, labeled=False)   # même style que lot0 → inutile
        _add_lot(conn, rng, "lot2", "B", 40, labeled=False)   # nouveau style → un échantillon suffit
        _add_lot(conn, rng, "lot3", "B", 30, labeled=False)   # même style que lot2 → inutile une fois lot2 prévu
        _add_lot(conn, rng, "lot4", "C", 40, labeled=False)   # autre style nouveau → échantillon

    plan = plan_annotations(env)
    lots = plan["lots"]
    assert lots["lot0"]["decision"] == "annotated"
    assert lots["lot1"]["decision"] == "not_needed" and lots["lot3"]["decision"] == "not_needed"
    for name in ("lot2", "lot4"):
        assert lots[name]["decision"] == "to_annotate"
        assert 5 <= lots[name]["to_annotate"] < 40  # un échantillon, pas le lot entier
    assert plan["budget"]["planned"] == lots["lot2"]["to_annotate"] + lots["lot4"]["to_annotate"]


def test_budget_exhausted_puts_lot_on_hold(env, monkeypatch):
    rng = np.random.default_rng(1)
    with get_conn(env.db_path) as conn:
        _add_lot(conn, rng, "lot0", "A", 30, labeled=True)
        _add_lot(conn, rng, "lot2", "B", 40, labeled=True)    # annoté : compte dans le budget
        _add_lot(conn, rng, "lot4", "C", 40, labeled=False)
    monkeypatch.setenv("ANNOTATION_BUDGET", "42")            # 40 dépensées : il en reste 2 < 5 minimum
    plan = plan_annotations(env)
    assert plan["budget"]["spent"] == 40
    assert plan["lots"]["lot2"]["decision"] == "annotated"
    assert plan["lots"]["lot4"]["decision"] == "on_hold"

    monkeypatch.setenv("ANNOTATION_BUDGET", "48")            # il en reste 8 : allocation partielle
    lot4 = plan_annotations(env)["lots"]["lot4"]
    assert lot4["decision"] == "to_annotate" and lot4["to_annotate"] <= 8


def test_images_needed_grows_with_lot_diversity():
    from app.services.annotation_plan import images_needed

    rng = np.random.default_rng(2)
    tight = rng.normal(size=(60, 16)) * 0.05 + STYLE["A"]
    spread = rng.normal(size=(60, 16)) * 1.5 + STYLE["A"]
    tight, spread = (x / np.linalg.norm(x, axis=1, keepdims=True) for x in (tight, spread))
    novel = np.ones(60, dtype=bool)
    assert images_needed(tight, novel, 0.95, 0.9) < images_needed(spread, novel, 0.95, 0.9)
