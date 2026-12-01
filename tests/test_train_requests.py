"""Entraînements à la demande depuis le front."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(env):
    from app.api.main import app

    return TestClient(app)


def test_train_one_model_then_block_until_done(client, env):
    from app.services.train_requests import pending_requests, update_request

    r = client.post("/models/train", json={"architectures": ["cnn5_oeil_dents"]})
    assert r.status_code == 202, r.text
    req = r.json()
    assert req["status"] == "pending" and req["architectures"] == ["cnn5_oeil_dents"]
    assert [p["id"] for p in pending_requests()] == [req["id"]]

    # Une seule demande active à la fois.
    assert client.post("/models/train", json={}).status_code == 409

    update_request(req["id"], status="done", result={"champion": "cnn5_oeil_dents"})
    listed = client.get("/models/train-requests").json()
    assert listed[0]["status"] == "done" and listed[0]["requested"] == ["cnn5_oeil_dents"]


def test_train_all_and_unknown_model(client, env):
    from app.core.candidates import ARCHITECTURES

    assert client.post("/models/train", json={"architectures": ["cnn9_x"]}).status_code == 422
    r = client.post("/models/train", json={"architectures": list(ARCHITECTURES)})
    assert r.status_code == 202 and r.json()["architectures"] is None  # tous = pas de filtre
    assert client.get("/models/train-requests").json()[0]["requested"] == list(ARCHITECTURES)


def test_lot_pipeline_requests_training_without_blocking(client, env):
    """La pipeline d'un lot dépose une demande, même si un entraînement est déjà en cours."""
    from app.services.train_requests import pending_requests, request_lot_training, update_request

    manual = client.post("/models/train", json={}).json()
    update_request(manual["id"], status="running")

    first = request_lot_training("lot1")
    assert first["deduplicated"] is False and first["lot"] == "lot1" and first["force"] is False
    # Une demande non forcée qui attend déjà couvre le lot suivant : pas de file d'entraînements inutiles.
    again = request_lot_training("lot2")
    assert again["deduplicated"] is True and again["id"] == first["id"]
    # Forcée (ou limitée à certains CNN) : toujours une demande à part.
    forced = request_lot_training("lot2", force=True)
    assert forced["deduplicated"] is False and forced["force"] is True
    assert [p["id"] for p in pending_requests()] == [first["id"], forced["id"]]
    # Les demandes du front restent forcées.
    assert manual["force"] is True


def test_training_order_best_first(env):
    """Entraînement du meilleur CNN au moins bon (dernière version de chacun), jamais entraînés à la fin."""
    from app.core.database import get_conn, utcnow
    from app.services.training import training_order

    with get_conn(env.db_path) as conn:
        conn.execute("INSERT INTO training_runs(id, dataset_version, n_train, n_val, status, started_at) "
                     "VALUES (1, 'x', 1, 1, 'done', ?)", (utcnow(),))
        for arch, f1 in (("cnn1_vgg", 0.95), ("cnn1_vgg", 0.80), ("cnn2_resnet", 0.85), ("cnn4_inception", 0.99)):
            conn.execute("INSERT INTO models(training_run_id, architecture, version, checkpoint_path, dataset_version, "
                         "val_mean_f1, val_exact_match, metrics_json, created_at) VALUES (1,?,1,'','x',?,0.5,'{}',?)",
                         (arch, f1, utcnow()))
    # vgg : sa dernière version (0,80) compte, pas la meilleure historique ; mobile et oeil_dents jamais entraînés.
    assert training_order(["cnn1_vgg", "cnn2_resnet", "cnn3_mobile", "cnn4_inception", "cnn5_oeil_dents"]) == [
        "cnn4_inception", "cnn2_resnet", "cnn1_vgg", "cnn3_mobile", "cnn5_oeil_dents"]
    assert training_order(["cnn1_vgg", "cnn2_resnet"]) == ["cnn2_resnet", "cnn1_vgg"]
