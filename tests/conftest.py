"""Environnement isolé : copie d'un échantillon de app/data dans un dossier temporaire."""
from __future__ import annotations

import csv
import os
import shutil
from pathlib import Path

import pytest

REAL_DATA = Path(__file__).resolve().parents[1] / "app" / "data"

# Pas de télémétrie dans la vraie base pendant les tests (tests/test_telemetry.py l'active à part).
os.environ["TELEMETRY_STORE"] = "0"
os.environ.pop("OTEL_EXPORTER_OTLP_ENDPOINT", None)


def copy_lot(src: str, dst_dir: Path, n: int, with_labels: bool) -> Path:
    out = dst_dir / src
    out.mkdir(parents=True)
    files = sorted(p for p in (REAL_DATA / src).glob("*.png"))[:n]
    for p in files:
        shutil.copy(p, out / p.name)
    if with_labels:
        with (REAL_DATA / src / "labels.csv").open() as f, (out / "labels.csv").open("w", newline="") as g:
            reader = csv.DictReader(f)
            w = csv.DictWriter(g, fieldnames=reader.fieldnames)
            w.writeheader()
            names = {p.name for p in files}
            for row in reader:
                if row["filename"] in names:
                    w.writerow(row)
    # Fichiers « anciens » : le watcher les considère stables.
    for p in out.iterdir():
        os.utime(p, (1, 1))
    os.utime(out, (1, 1))
    return out


@pytest.fixture
def env(tmp_path, monkeypatch):
    data, storage = tmp_path / "data", tmp_path / "storage"
    data.mkdir()
    monkeypatch.setenv("DATA_DIR", str(data))
    monkeypatch.setenv("STORAGE_DIR", str(storage))
    monkeypatch.delenv("DB_PATH", raising=False)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "")
    monkeypatch.setenv("PRETRAINED", "0")  # pas de téléchargement de poids en test
    monkeypatch.setenv("TRAIN_EPOCHS", "1")
    monkeypatch.setenv("FORCE_EPOCHS", "1")
    monkeypatch.setenv("TORCH_THREADS", "2")
    monkeypatch.setenv("LOT_STABLE_SECONDS", "5")
    from app.core.config import get_settings
    from app.core.database import init_db

    init_db()
    return get_settings()
