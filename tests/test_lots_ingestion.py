from __future__ import annotations

from app.core.database import get_conn
from app.services.ingestion import assign_split, ingest_lot, read_labels
from app.services.lots import find_lots_to_process
from tests.conftest import copy_lot


def test_watcher_detects_new_lot_once(env):
    copy_lot("lot0", env.data_dir, 10, with_labels=True)
    first = find_lots_to_process(env)
    assert [x["lot"] for x in first] == ["lot0"] and first[0]["reason"] == "new_lot"
    assert find_lots_to_process(env) == []  # empreinte inchangée : pas de double déclenchement


def test_watcher_waits_for_copy_to_finish(env):
    lot = copy_lot("lot2", env.data_dir, 5, with_labels=False)
    (lot / "fish_new.png").write_bytes((lot / "fish_00000.png").read_bytes())  # fichier tout juste écrit
    assert find_lots_to_process(env) == []


def test_watcher_retriggers_when_labels_arrive(env):
    lot = copy_lot("lot2", env.data_dir, 5, with_labels=False)
    assert find_lots_to_process(env)[0]["reason"] == "new_lot"
    (lot / "labels.csv").write_text("filename,scale_type,dorsal_type,wing_type,pelvic_type,tail_type,eye_type,has_teeth\n"
                                    "fish_00000.png,1,0,1,0,2,1,0\n")
    import os

    os.utime(lot / "labels.csv", (1, 1))
    os.utime(lot, (1, 1))
    res = find_lots_to_process(env)
    assert res and res[0]["reason"] == "labels_updated"


def test_read_labels_rejects_out_of_range(tmp_path):
    p = tmp_path / "labels.csv"
    p.write_text("filename,scale_type,dorsal_type,wing_type,pelvic_type,tail_type,eye_type,has_teeth\n"
                 "a.png,0,1,0,0,5,0,1\n"
                 "b.png,9,1,0,0,5,0,1\n"
                 "c.png,,1,0,0,5,0,1\n")
    labels, errors = read_labels(p)
    assert list(labels) == ["a.png"] and len(errors) == 2


def test_split_is_deterministic():
    assert assign_split("lot0", "f.png", "abc", 5) == assign_split("lot0", "f.png", "abc", 5)


def test_ingest_lot(env):
    copy_lot("lot0", env.data_dir, 12, with_labels=True)
    copy_lot("lot2", env.data_dir, 6, with_labels=False)
    a = ingest_lot("lot0", env)
    b = ingest_lot("lot2", env)
    assert a["n_images"] == 12 and a["fully_labeled"]
    assert b["n_images"] == 6 and b["n_labeled"] == 0
    ingest_lot("lot0", env)  # idempotent
    with get_conn(env.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM images").fetchone()[0] == 18
