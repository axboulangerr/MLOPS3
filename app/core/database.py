"""Base SQLite métier (lots, images, caractéristiques CNN, modèles, prédictions, drift, alertes).

Elle est partagée par Airflow (écriture), l'API (lecture/écriture des annotations)
et Grafana (lecture). Mode WAL + busy_timeout pour supporter les tâches parallèles.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from app.core.attributes import ATTRIBUTE_NAMES
from app.core.config import get_settings

_LABEL_COLS = ",\n    ".join(f"{a} INTEGER" for a in ATTRIBUTE_NAMES)

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS lots (
    name TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    n_images INTEGER NOT NULL DEFAULT 0,
    n_labeled INTEGER NOT NULL DEFAULT 0,
    has_labels INTEGER NOT NULL DEFAULT 0,
    fingerprint TEXT,
    status TEXT NOT NULL DEFAULT 'detected',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lot TEXT NOT NULL REFERENCES lots(name),
    filename TEXT NOT NULL,
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    width INTEGER,
    height INTEGER,
    split TEXT NOT NULL,
    {_LABEL_COLS},
    labeled INTEGER NOT NULL DEFAULT 0,
    ingested_at TEXT NOT NULL,
    UNIQUE(lot, filename)
);

CREATE TABLE IF NOT EXISTS image_files (
    image_id INTEGER PRIMARY KEY REFERENCES images(id) ON DELETE CASCADE,
    mime TEXT NOT NULL,
    size INTEGER NOT NULL,
    data BLOB NOT NULL,
    stored_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS image_features (
    image_id INTEGER PRIMARY KEY REFERENCES images(id),
    backbone TEXT NOT NULL,
    dim INTEGER NOT NULL,
    embedding BLOB NOT NULL,
    brightness REAL,
    contrast REAL,
    ink_ratio REAL,
    edge_density REAL,
    computed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS semantic_comparisons (
    image_id INTEGER PRIMARY KEY REFERENCES images(id),
    lot TEXT NOT NULL,
    nearest_image_id INTEGER,
    max_similarity REAL,
    centroid_similarity REAL,
    novelty_threshold REAL,
    is_novel INTEGER NOT NULL DEFAULT 0,
    computed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS annotation_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lot TEXT NOT NULL,
    image_id INTEGER NOT NULL REFERENCES images(id),
    priority REAL NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    UNIQUE(image_id)
);

-- Entraînements demandés depuis le front ; le DAG lot_watcher les déclenche (DAG train_models).
CREATE TABLE IF NOT EXISTS train_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    architectures TEXT,            -- JSON [arch, …] ; NULL = tous les CNN candidats
    status TEXT NOT NULL,          -- pending → queued → running → done | skipped | failed
    airflow_run_id TEXT,
    training_run_id INTEGER,
    result TEXT,                   -- JSON : champion, classement, ou raison d'un saut / échec
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Performance réelle : un modèle évalué sur un lot qu'il n'a jamais vu, une fois ce lot annoté.
CREATE TABLE IF NOT EXISTS real_performance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lot TEXT NOT NULL,
    model_id INTEGER NOT NULL,
    n_images INTEGER NOT NULL,
    mean_f1 REAL NOT NULL,
    exact_match REAL NOT NULL,
    metrics_json TEXT NOT NULL,
    source TEXT NOT NULL,            -- predictions (stockées par la pipeline) | recomputed (poids rechargés)
    created_at TEXT NOT NULL,
    UNIQUE(lot, model_id)
);

-- Signes de vie de la pipeline : watcher (chaque minute), entraînements (chaque époque).
CREATE TABLE IF NOT EXISTS heartbeats (
    name TEXT PRIMARY KEY,           -- watcher | train:<cnn>
    at TEXT NOT NULL,
    details TEXT
);

CREATE TABLE IF NOT EXISTS training_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_version TEXT NOT NULL,
    trigger_lot TEXT,
    n_train INTEGER,
    n_val INTEGER,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS models (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    training_run_id INTEGER REFERENCES training_runs(id),
    architecture TEXT NOT NULL,
    mlflow_run_id TEXT,
    mlflow_version TEXT,
    checkpoint_path TEXT NOT NULL,
    dataset_version TEXT NOT NULL,
    val_mean_f1 REAL,
    val_exact_match REAL,
    metrics_json TEXT,
    train_seconds REAL,
    is_champion INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    image_id INTEGER NOT NULL REFERENCES images(id),
    model_id INTEGER NOT NULL REFERENCES models(id),
    attribute TEXT NOT NULL,
    predicted INTEGER NOT NULL,
    confidence REAL NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(image_id, model_id, attribute)
);

CREATE TABLE IF NOT EXISTS drift_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lot TEXT NOT NULL,
    model_id INTEGER,
    dataset_drift INTEGER NOT NULL,
    drift_share REAL NOT NULL,
    n_drifted_columns INTEGER NOT NULL,
    n_columns INTEGER NOT NULL,
    mean_confidence REAL,
    report_path TEXT,
    details_json TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lot TEXT,
    kind TEXT NOT NULL,
    severity TEXT NOT NULL,
    message TEXT NOT NULL,
    acknowledged INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pipeline_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lot TEXT,
    run_id TEXT,
    step TEXT NOT NULL,
    status TEXT NOT NULL,
    details TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_images_lot ON images(lot);
CREATE INDEX IF NOT EXISTS idx_predictions_model ON predictions(model_id);
CREATE INDEX IF NOT EXISTS idx_events_lot ON pipeline_events(lot);
"""

# Traces et logs OpenTelemetry (app/core/telemetry.py), lus par la page « Logs » du site.
# Horodatages UTC à la milliseconde ; identifiants au format W3C (hexadécimal).
TELEMETRY_SCHEMA = """
CREATE TABLE IF NOT EXISTS telemetry_spans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id TEXT NOT NULL,
    span_id TEXT NOT NULL,
    parent_span_id TEXT,             -- NULL : span racine de la trace
    name TEXT NOT NULL,
    service TEXT NOT NULL,           -- leviathan-pipeline | leviathan-api
    kind TEXT,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    duration_ms REAL NOT NULL,
    status TEXT NOT NULL,            -- unset | ok | error
    status_message TEXT,
    lot TEXT,
    attributes TEXT                  -- JSON
);

CREATE TABLE IF NOT EXISTS telemetry_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    level TEXT NOT NULL,             -- INFO | WARNING | ERROR | CRITICAL
    logger TEXT NOT NULL,
    message TEXT NOT NULL,
    service TEXT NOT NULL,
    trace_id TEXT,
    span_id TEXT,
    lot TEXT
);

CREATE INDEX IF NOT EXISTS idx_tspans_trace ON telemetry_spans(trace_id);
CREATE INDEX IF NOT EXISTS idx_tspans_start ON telemetry_spans(start_time);
CREATE INDEX IF NOT EXISTS idx_tlogs_trace ON telemetry_logs(trace_id);
CREATE INDEX IF NOT EXISTS idx_tlogs_created ON telemetry_logs(created_at);
"""
SCHEMA += TELEMETRY_SCHEMA


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = Path(db_path or get_settings().db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=60)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=60000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def get_conn(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = connect(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# Colonnes ajoutées après coup : appliquées aux bases existantes (ALTER TABLE idempotent).
MIGRATIONS = {
    "models": {
        "version": "INTEGER",          # n° de version par architecture : cnn1_vgg v1, v2…
        "config": "TEXT",              # configuration lisible, ex. « couleur » / « noir et blanc »
        "n_train": "INTEGER",          # images annotées utilisées pour l'entraînement
        "n_val": "INTEGER",            # images annotées utilisées pour la validation
        "train_lots": "TEXT",          # JSON {lot: nb d'images annotées utilisées}
    },
    "drift_reports": {
        "status": "TEXT",              # stable | watch (à surveiller) | drift
        "share_threshold": "REAL",     # part de colonnes à partir de laquelle on parle de drift
        "null_share": "REAL",          # part de colonnes en écart attendue par hasard (95e centile)
        "ref_confidence": "REAL",      # confiance du champion sur ses images de validation
        "confidence_floor": "REAL",    # en dessous : baisse de confiance significative
    },
    "train_requests": {
        "lot": "TEXT",                 # lot dont l'arrivée a demandé l'entraînement ; NULL = bouton du front
        "force": "INTEGER",            # 1 : entraîner même si les données annotées n'ont pas changé
    },
}


def init_db(db_path: Path | None = None) -> None:
    with get_conn(db_path) as conn:
        conn.executescript(SCHEMA)
        for table, cols in MIGRATIONS.items():
            existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            for col, typ in cols.items():
                if col not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")


def log_event(lot: str | None, step: str, status: str, details: str = "", run_id: str | None = None) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO pipeline_events(lot, run_id, step, status, details, created_at) VALUES (?,?,?,?,?,?)",
            (lot, run_id, step, status, details, utcnow()),
        )


def set_lot_status(lot: str, status: str) -> None:
    with get_conn() as conn:
        conn.execute("UPDATE lots SET status=?, updated_at=? WHERE name=?", (status, utcnow(), lot))
