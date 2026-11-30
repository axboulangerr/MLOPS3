"""Ajout d'un lot depuis le front (archive zip)."""
from __future__ import annotations

import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from tests.conftest import REAL_DATA, copy_lot


def make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


PNGS = sorted(REAL_DATA.joinpath("lot0").glob("*.png"))[:3]


@pytest.fixture
def client(env):
    from app.api.main import app

    return TestClient(app)


def test_upload_uses_folder_name_and_keeps_only_images_and_labels(client, env):
    entries = {f"lot9/{p.name}": p.read_bytes() for p in PNGS}
    entries["lot9/labels.csv"] = b"filename\n"
    entries["lot9/notes.txt"] = b"ignore"
    entries["__MACOSX/lot9/._x.png"] = b"junk"
    r = client.post("/lots/upload", files={"file": ("archive.zip", make_zip(entries), "application/zip")})
    assert r.status_code == 201, r.text
    assert r.json()["lot"] == "lot9" and r.json()["n_images"] == 3 and r.json()["has_labels"]
    assert sorted(p.name for p in (env.data_dir / "lot9").iterdir()) == sorted([p.name for p in PNGS] + ["labels.csv"])


def test_upload_flat_zip_gets_next_number_and_blocks_traversal(client, env):
    copy_lot("lot0", env.data_dir, 2, with_labels=False)
    entries = {f"../../{PNGS[0].name}": PNGS[0].read_bytes(), PNGS[1].name: PNGS[1].read_bytes()}
    r = client.post("/lots/upload", files={"file": ("images.zip", make_zip(entries), "application/zip")})
    assert r.status_code == 201, r.text
    assert r.json()["lot"] == "lot1"
    assert (env.data_dir / "lot1" / PNGS[0].name).exists()
    assert not (env.data_dir.parent / PNGS[0].name).exists()


def test_upload_rejects_existing_lot_bad_zip_and_no_images(client, env):
    copy_lot("lot0", env.data_dir, 1, with_labels=False)
    dup = make_zip({f"lot0/{PNGS[0].name}": PNGS[0].read_bytes()})
    assert client.post("/lots/upload", files={"file": ("lot0.zip", dup)}).status_code == 409
    assert client.post("/lots/upload", files={"file": ("x.zip", b"pas un zip")}).status_code == 422
    assert client.post("/lots/upload", files={"file": ("x.zip", make_zip({"a.txt": b"x"}))}).status_code == 422
    bad = make_zip({"lot5/fish.png": b"pas une image"})
    assert client.post("/lots/upload", files={"file": ("x.zip", bad)}).status_code == 422
    assert not (env.data_dir / "lot5").exists()
    assert not [p for p in env.data_dir.iterdir() if p.name.startswith(".upload")]
