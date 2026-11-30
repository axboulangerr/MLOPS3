"""Détection des lots : utilisé par le DAG `lot_watcher` pour déclencher la pipeline.

Un lot est (re)traité quand son empreinte change :
- nouveau dossier `lotN/` déposé dans app/data ;
- `labels.csv` ajouté ou modifié (retour des annotations du professeur) ;
- images ajoutées/supprimées.
On attend que le dossier soit stable (copie terminée) avant de déclencher.
"""
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass
from pathlib import Path

from app.core.config import Settings, get_settings
from app.core.database import get_conn, init_db, utcnow

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg"}


@dataclass
class LotState:
    name: str
    path: Path
    n_images: int
    has_labels: bool
    fingerprint: str
    last_modified: float


def _lot_sort_key(name: str) -> tuple[int, str]:
    m = re.search(r"(\d+)$", name)
    return (int(m.group(1)) if m else 10**9, name)


def list_lot_dirs(settings: Settings | None = None) -> list[Path]:
    s = settings or get_settings()
    if not s.data_dir.exists():
        return []
    dirs = [p for p in s.data_dir.iterdir() if p.is_dir() and p.name.startswith(s.lot_prefix)]
    return sorted(dirs, key=lambda p: _lot_sort_key(p.name))


def list_images(lot_dir: Path) -> list[Path]:
    return sorted(p for p in lot_dir.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS)


def lot_state(lot_dir: Path, settings: Settings | None = None) -> LotState:
    s = settings or get_settings()
    images = list_images(lot_dir)
    labels = lot_dir / s.labels_filename
    h = hashlib.sha256()
    last_modified = lot_dir.stat().st_mtime
    for p in images:
        st = p.stat()
        h.update(f"{p.name}:{st.st_size}".encode())
        last_modified = max(last_modified, st.st_mtime)
    if labels.exists():
        h.update(b"labels:" + hashlib.sha256(labels.read_bytes()).digest())
        last_modified = max(last_modified, labels.stat().st_mtime)
    return LotState(
        name=lot_dir.name,
        path=lot_dir,
        n_images=len(images),
        has_labels=labels.exists(),
        fingerprint=h.hexdigest()[:16],
        last_modified=last_modified,
    )


def find_changed_lots(settings: Settings | None = None, now: float | None = None) -> list[dict]:
    """Lots nouveaux ou modifiés depuis leur dernier déclenchement (lecture seule)."""
    s = settings or get_settings()
    init_db(s.db_path)
    now = now or time.time()
    with get_conn(s.db_path) as conn:
        known = {r["name"]: r["fingerprint"] for r in conn.execute("SELECT name, fingerprint FROM lots")}
    changed: list[dict] = []
    for lot_dir in list_lot_dirs(s):
        st = lot_state(lot_dir, s)
        if st.n_images == 0:
            continue
        if now - st.last_modified < s.lot_stable_seconds:
            continue  # copie probablement en cours
        if known.get(st.name) == st.fingerprint:
            continue
        reason = "new_lot" if st.name not in known else ("labels_updated" if st.has_labels else "lot_modified")
        changed.append({"lot": st.name, "reason": reason, "fingerprint": st.fingerprint,
                        "path": str(st.path), "n_images": st.n_images, "has_labels": st.has_labels})
    return changed


def mark_lot_queued(lot: dict, settings: Settings | None = None) -> None:
    """À appeler *après* un déclenchement réussi : l'empreinte est alors considérée comme traitée."""
    s = settings or get_settings()
    ts = utcnow()
    with get_conn(s.db_path) as conn:
        conn.execute(
            """INSERT INTO lots(name, path, n_images, has_labels, fingerprint, status, created_at, updated_at)
               VALUES (?,?,?,?,?, 'queued', ?, ?)
               ON CONFLICT(name) DO UPDATE SET n_images=excluded.n_images, has_labels=excluded.has_labels,
                   fingerprint=excluded.fingerprint, status='queued', updated_at=excluded.updated_at""",
            (lot["lot"], lot["path"], lot["n_images"], int(lot["has_labels"]), lot["fingerprint"], ts, ts),
        )


def find_lots_to_process(settings: Settings | None = None, now: float | None = None) -> list[dict]:
    """Détecte et marque immédiatement (usage hors Airflow / tests)."""
    lots = find_changed_lots(settings, now)
    for lot in lots:
        mark_lot_queued(lot, settings)
    return lots
