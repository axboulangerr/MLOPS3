from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.services.ingestion import ingest_lot, read_labels
from tests.conftest import copy_lot


@pytest.fixture
def client(env):
    from app.api.main import app

    with TestClient(app) as c:
        yield c


def test_health_without_champion(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["champion"] is None


def test_lots_and_images(client, env):
    copy_lot("lot2", env.data_dir, 3, with_labels=False)
    ingest_lot("lot2")
    assert [l["name"] for l in client.get("/lots").json()] == ["lot2"]
    imgs = client.get("/lots/lot2/images").json()
    assert len(imgs) == 3
    assert client.get(f"/images/{imgs[0]['id']}/file").status_code == 200


def test_annotation_writes_labels_csv(client, env):
    copy_lot("lot2", env.data_dir, 3, with_labels=False)
    good = {"fish_00000.png": {"scale_type": 1, "dorsal_type": 0, "wing_type": 1, "pelvic_type": 0,
                               "tail_type": 5, "eye_type": 1, "has_teeth": 0}}
    r = client.post("/annotations/lot2", json={"labels": good})
    assert r.status_code == 200, r.text
    labels, errors = read_labels(env.data_dir / "lot2" / "labels.csv")
    assert labels == good and not errors


@pytest.mark.parametrize("payload", [
    {"fish_00000.png": {"scale_type": 7, "dorsal_type": 0, "wing_type": 1, "pelvic_type": 0, "tail_type": 5,
                        "eye_type": 1, "has_teeth": 0}},
    {"fish_00000.png": {"scale_type": 1}},
    {"../../etc/passwd": {"scale_type": 1, "dorsal_type": 0, "wing_type": 1, "pelvic_type": 0, "tail_type": 5,
                          "eye_type": 1, "has_teeth": 0}},
])
def test_annotation_rejects_bad_payload(client, env, payload):
    copy_lot("lot2", env.data_dir, 3, with_labels=False)
    assert client.post("/annotations/lot2", json={"labels": payload}).status_code == 422


def test_predict_without_champion_returns_503(client):
    from pathlib import Path

    img = next((Path(__file__).resolve().parents[1] / "app" / "data" / "lot0").glob("*.png"))
    r = client.post("/predict", files={"file": ("x.png", img.read_bytes(), "image/png")})
    assert r.status_code == 503


def test_images_stored_in_db_and_browsable(client, env):
    copy_lot("lot0", env.data_dir, 4, with_labels=True)
    copy_lot("lot2", env.data_dir, 3, with_labels=False)
    ingest_lot("lot0")
    ingest_lot("lot2")
    from app.core.database import get_conn

    with get_conn(env.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM image_files").fetchone()[0] == 7

    res = client.get("/images").json()
    assert res["total"] == 7 and res["stats"]["n_stored"] == 7
    assert client.get("/images", params={"labeled": "true"}).json()["total"] == 4
    unlabeled = client.get("/images", params={"labeled": "false", "lot": "lot2"}).json()
    assert unlabeled["total"] == 3 and unlabeled["items"][0]["labels"] is None

    img = res["items"][0]
    assert img["labels"] and set(img["labels"]) >= {"scale_type", "tail_type"}
    detail = client.get(f"/images/{img['id']}").json()
    assert detail["filename"] == img["filename"]

    # Le fichier est servi depuis la base même si l'original disparaît du dossier.
    (env.data_dir / "lot0" / img["filename"]).unlink()
    r = client.get(f"/images/{img['id']}/file")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content[:4] == b"\x89PNG"


def test_preprocessed_image_endpoint(client, env):
    import io

    import numpy as np
    from PIL import Image

    from app.core.candidates import SCRATCH_DEFAULTS

    copy_lot("lot2", env.data_dir, 2, with_labels=False)
    ingest_lot("lot2")
    img_id = client.get("/images").json()["items"][0]["id"]

    detail = client.get(f"/images/{img_id}").json()
    assert detail["preprocess"] == {"recipe": SCRATCH_DEFAULTS["preprocess"],
                                    "height": env.image_height, "width": env.image_width}

    r = client.get(f"/images/{img_id}/preprocessed")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.headers["x-preprocess-recipe"] == SCRATCH_DEFAULTS["preprocess"]
    normale = np.array(Image.open(io.BytesIO(r.content)))
    assert normale.shape == (env.image_height, env.image_width) and normale.dtype == np.uint8
    assert (normale == 255).mean() > 0.3                     # fond blanc

    inv = np.array(Image.open(io.BytesIO(client.get(f"/images/{img_id}/preprocessed?inverted=true").content)))
    assert (normale.astype(int) + inv.astype(int) == 255).all()   # exactement l'inverse

    # L'ancienne recette reste servable, une recette inconnue est refusée.
    assert client.get(f"/images/{img_id}/preprocessed?recipe=fish_crop_inv").status_code == 200
    assert client.get(f"/images/{img_id}/preprocessed?recipe=nawak").status_code == 422
    assert client.get("/images/999999/preprocessed").status_code == 404
