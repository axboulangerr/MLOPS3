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
