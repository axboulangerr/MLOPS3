"""Bouton « Débloquer » : actions sur Airflow (simulé) selon l'état de santé."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.core.database import get_conn
from app.services import unblock
from app.services.health import beat

OLD = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")


@pytest.fixture
def airflow(monkeypatch):
    calls = {"failed": [], "running": {}, "order": []}

    def fake_call(s, method, path, body=None):
        if method == "GET" and "xcomEntries" in path:
            return {"value": calls["order"]}
        if method == "GET":
            dag = path.split("/")[2]
            return {"task_instances": calls["running"].get(dag, [])}
        calls["failed"].append((path, body["new_state"]))
        return {}

    monkeypatch.setattr(unblock, "_call", fake_call)
    return calls


def _age(name):
    with get_conn() as conn:
        conn.execute("UPDATE heartbeats SET at=? WHERE name=?", (OLD, name))


def test_nothing_to_do_when_not_blocked(env, airflow):
    beat("watcher", settings=env)
    res = unblock.unblock_pipeline(env)
    assert res["actions"] == [] and airflow["failed"] == []


def test_stalled_training_task_is_failed_and_others_continue(env, airflow):
    beat("watcher", settings=env)
    beat("train:cnn1_vgg", {"epoch": 30, "epochs": 60, "started_at": OLD}, env)
    _age("train:cnn1_vgg")
    airflow["order"] = [{"arch": a} for a in ("cnn4_inception", "cnn5_oeil_dents", "cnn1_vgg")]
    airflow["running"]["train_models"] = [  # vgg (3e de l'ordre) en cours, libellé pas encore calculé
        {"dag_id": "train_models", "dag_run_id": "train__3__x", "task_id": "train_cnn", "map_index": 2,
         "rendered_map_index": None}]
    res = unblock.unblock_pipeline(env)
    assert airflow["failed"] == [("/dags/train_models/dagRuns/train__3__x/taskInstances/train_cnn/2", "failed")]
    assert "cnn1_vgg" in res["actions"][0]
    with get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM heartbeats WHERE name='train:cnn1_vgg'").fetchone()[0] == 0


def test_stale_heartbeat_without_task_is_cleared(env, airflow):
    beat("watcher", settings=env)
    beat("train:cnn5_oeil_dents", {"epoch": 17, "epochs": 50, "started_at": OLD}, env)
    _age("train:cnn5_oeil_dents")
    res = unblock.unblock_pipeline(env)
    assert airflow["failed"] == [] and "périmé" in res["actions"][0]


def test_frozen_watcher_task_is_failed(env, airflow):
    beat("watcher", settings=env)
    _age("watcher")
    airflow["running"]["lot_watcher"] = [
        {"dag_id": "lot_watcher", "dag_run_id": "scheduled__2026-12-01T05:32:00+00:00",
         "task_id": "detecter_et_declencher", "map_index": -1}]
    unblock.unblock_pipeline(env)
    assert airflow["failed"] == [
        ("/dags/lot_watcher/dagRuns/scheduled__2026-12-01T05%3A32%3A00%2B00%3A00/taskInstances/detecter_et_declencher", "failed")]
