"""Santé de la pipeline et performance réelle."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from app.core.attributes import ATTRIBUTE_NAMES
from app.core.database import get_conn, utcnow
from app.services.health import beat, clear, pipeline_health
from app.services.ingestion import ingest_lot
from app.services.real_performance import evaluate_lot, list_real_performance
from tests.conftest import copy_lot

NOW = datetime.now(timezone.utc)


def training_run(conn):
    conn.execute("INSERT OR IGNORE INTO training_runs(id, dataset_version, status, started_at) VALUES (1,'x','done',?)",
                 (utcnow(),))


def test_watcher_silent_is_blocked(env):
    assert pipeline_health(env)["state"] == "unknown"
    beat("watcher", settings=env)
    assert pipeline_health(env)["state"] == "ok"
    late = pipeline_health(env, now=NOW + timedelta(minutes=15))
    assert late["state"] == "blocked" and "watcher" in late["issues"][0]


def test_training_slow_then_stalled(env):
    beat("watcher", settings=env)
    with get_conn(env.db_path) as conn:  # durée habituelle de vgg : 10 min
        training_run(conn)
        conn.execute("INSERT INTO models(training_run_id, architecture, version, checkpoint_path, dataset_version, "
                     "val_mean_f1, val_exact_match, metrics_json, train_seconds, created_at) "
                     "VALUES (1,'cnn1_vgg',1,'','x',0.7,0.1,'{}',600,?)",
                     ((NOW - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S"),))  # version précédente
    started = (NOW - timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M:%S")
    beat("train:cnn1_vgg", {"epoch": 50, "epochs": 60, "started_at": started}, env)
    h = pipeline_health(env, now=NOW + timedelta(seconds=5))
    assert h["state"] == "slow" and h["trainings"][0]["state"] == "slow"  # 30 min au lieu de 10
    h = pipeline_health(env, now=NOW + timedelta(minutes=20))
    assert h["state"] == "blocked"  # plus aucune époque depuis 20 min
    # Pendant un entraînement vivant, le watcher silencieux est « en pause », pas « bloqué ».
    beat("train:cnn1_vgg", {"epoch": 51, "epochs": 60, "started_at": started}, env)
    with get_conn(env.db_path) as conn:
        old = (NOW - timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M:%S")
        conn.execute("UPDATE heartbeats SET at=? WHERE name='watcher'", (old,))
    h = pipeline_health(env)
    assert h["watcher"]["state"] == "paused" and h["trainings"][0]["state"] == "slow"
    clear("train:cnn1_vgg", env)
    assert pipeline_health(env)["trainings"] == []


def test_stale_training_heartbeat_ignored(env):
    """Un entraînement tué sans effacer son signe de vie ne fait pas croire à une pipeline lente."""
    beat("watcher", settings=env)
    started = (NOW - timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M:%S")
    beat("train:cnn4_inception", {"epoch": 50, "epochs": 60, "started_at": started}, env)
    with get_conn(env.db_path) as conn:  # le modèle a été enregistré après le début de cet entraînement
        training_run(conn)
        conn.execute("INSERT INTO models(training_run_id, architecture, version, checkpoint_path, dataset_version, "
                     "val_mean_f1, val_exact_match, metrics_json, train_seconds, created_at) "
                     "VALUES (1,'cnn4_inception',5,'','x',0.9,0.5,'{}',420,?)",
                     ((NOW - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S"),))
    h = pipeline_health(env, now=NOW)
    assert h["trainings"] == [] and h["state"] == "ok"


def test_real_performance_only_for_unseen_lots(env):
    copy_lot("lot2", env.data_dir, 20, with_labels=True)
    ingest_lot("lot2")
    with get_conn(env.db_path) as conn:
        imgs = [dict(r) for r in conn.execute(f"SELECT id, {', '.join(ATTRIBUTE_NAMES)} FROM images WHERE labeled=1")]
        training_run(conn)
        for mid, lots in ((1, {"lot0": 50}), (2, {"lot0": 50, "lot2": 10})):
            conn.execute("INSERT INTO models(id, training_run_id, architecture, version, checkpoint_path, dataset_version, "
                         "val_mean_f1, val_exact_match, metrics_json, train_lots, created_at) "
                         "VALUES (?,1,'cnn1_vgg',?,'','x',0.9,0.5,'{}',?,?)", (mid, mid, json.dumps(lots), utcnow()))
            for im in imgs:  # prédictions parfaites, stockées par la pipeline
                for a in ATTRIBUTE_NAMES:
                    conn.execute("INSERT INTO predictions(image_id, model_id, attribute, predicted, confidence, created_at) "
                                 "VALUES (?,?,?,?,0.9,?)", (im["id"], mid, a, im[a], utcnow()))
    assert len(imgs) >= 5
    res = evaluate_lot("lot2", env)
    assert [e["model_id"] for e in res["evaluated"]] == [1]  # le modèle 2 a appris sur lot2 : exclu
    rows = list_real_performance(env)
    assert rows[0]["real_f1"] == 1.0 and rows[0]["source"] == "predictions" and rows[0]["val_f1"] == 0.9
    assert rows[0]["production"] is True  # il a prédit le lot : c'est le modèle qui servait


def test_real_performance_covers_every_cnn(env):
    """Chaque CNN est évalué via sa dernière version qui n'a pas vu le lot, pas seulement le champion."""
    from app.services.real_performance import _latest_unseen_per_architecture

    with get_conn(env.db_path) as conn:
        training_run(conn)
        for mid, arch, lots in ((1, "cnn1_vgg", {"lot0": 50}), (2, "cnn1_vgg", {"lot0": 50}),
                                (3, "cnn1_vgg", {"lot0": 50, "lot2": 10}), (4, "cnn2_resnet", {"lot0": 50}),
                                (5, "cnn3_mobile", None)):
            conn.execute("INSERT INTO models(id, training_run_id, architecture, version, checkpoint_path, dataset_version, "
                         "val_mean_f1, val_exact_match, metrics_json, train_lots, created_at) "
                         "VALUES (?,1,?,?,'','x',0.9,0.5,'{}',?,?)",
                         (mid, arch, mid, json.dumps(lots) if lots else None, utcnow()))
        # vgg : v2 (v3 a appris sur lot2) ; resnet : v4 ; mobile : provenance inconnue, exclu.
        assert _latest_unseen_per_architecture(conn, "lot2") == {2, 4}
