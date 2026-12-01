"""Étape « Réception des images » : validation, empreinte, split, chargement des étiquettes."""
from __future__ import annotations

import csv
import hashlib
from pathlib import Path

from PIL import Image

from app.core.attributes import ATTRIBUTES, ATTRIBUTE_NAMES
from app.core.config import Settings, get_settings
from app.core.database import get_conn, init_db, utcnow
from app.core.logging import get_logger
from app.services.lots import list_images, lot_state

log = get_logger(__name__)


def assign_split(lot: str, filename: str, sha256: str, mod: int) -> str:
    """Split déterministe : une image garde toujours le même split, d'un run à l'autre.

    Ainsi le champion actuel n'a jamais vu les images de validation, et on peut le
    comparer honnêtement aux nouveaux modèles.
    """
    key = hashlib.md5(f"{lot}/{filename}/{sha256}".encode()).hexdigest()
    return "val" if int(key, 16) % mod == 0 else "train"


def read_labels(labels_path: Path) -> tuple[dict[str, dict[str, int]], list[str]]:
    """Lit labels.csv ; renvoie (étiquettes valides par fichier, erreurs)."""
    labels: dict[str, dict[str, int]] = {}
    errors: list[str] = []
    if not labels_path.exists():
        return labels, errors
    with labels_path.open(newline="") as f:
        reader = csv.DictReader(f)
        missing = [c for c in ["filename", *ATTRIBUTE_NAMES] if c not in (reader.fieldnames or [])]
        if missing:
            return labels, [f"colonnes manquantes dans {labels_path.name}: {missing}"]
        for i, row in enumerate(reader, start=2):
            fname = (row.get("filename") or "").strip()
            raw = {a: str(row.get(a) or "").strip() for a in ATTRIBUTE_NAMES}
            filled = [a for a, v in raw.items() if v != ""]
            if not filled:
                continue  # ligne du gabarit, pas encore annotée : ce n'est pas une erreur
            if len(filled) < len(ATTRIBUTE_NAMES):
                errors.append(f"ligne {i} ({fname}): partiellement remplie, manque "
                              f"{sorted(set(ATTRIBUTE_NAMES) - set(filled))}")
                continue
            try:
                values = {a: int(raw[a]) for a in ATTRIBUTE_NAMES}
            except ValueError:
                errors.append(f"ligne {i} ({fname}): valeur non entière")
                continue
            bad = [a for a, v in values.items() if not 0 <= v < ATTRIBUTES[a]]
            if bad:
                errors.append(f"ligne {i} ({fname}): hors bornes {bad}")
                continue
            labels[fname] = values
    return labels, errors


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


MIME_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


def store_image_file(conn, image_id: int, path: Path, raw: bytes, ts: str) -> None:
    """Copie du fichier image dans SQLite (table image_files) : la base se suffit à elle-même."""
    conn.execute(
        """INSERT INTO image_files(image_id, mime, size, data, stored_at) VALUES (?,?,?,?,?)
           ON CONFLICT(image_id) DO UPDATE SET mime=excluded.mime, size=excluded.size, data=excluded.data,
               stored_at=excluded.stored_at""",
        (image_id, MIME_TYPES.get(path.suffix.lower(), "application/octet-stream"), len(raw), raw, ts),
    )


def backfill_image_files(settings: Settings | None = None) -> int:
    """Stocke en base les fichiers des images ingérées avant l'ajout de la table image_files."""
    s = settings or get_settings()
    init_db(s.db_path)
    n = 0
    with get_conn(s.db_path) as conn:
        rows = conn.execute(
            "SELECT i.id, i.path FROM images i LEFT JOIN image_files f ON f.image_id=i.id WHERE f.image_id IS NULL"
        ).fetchall()
        for r in rows:
            p = Path(r["path"])
            if p.exists():
                store_image_file(conn, r["id"], p, p.read_bytes(), utcnow())
                n += 1
    return n


def ingest_lot(lot: str, settings: Settings | None = None) -> dict:
    s = settings or get_settings()
    init_db(s.db_path)
    lot_dir = s.data_dir / lot
    if not lot_dir.is_dir():
        raise FileNotFoundError(f"Lot introuvable : {lot_dir}")

    # Lot déposé à la main sans labels.csv : on crée le gabarit ici, avant de calculer l'empreinte,
    # pour que celle qui est enregistrée corresponde au dossier final (sinon le watcher relancerait
    # la pipeline au tour suivant, en croyant que les annotations ont changé).
    from app.services.annotation import ensure_labels_template

    template_created = ensure_labels_template(lot_dir, s)

    labels, label_errors = read_labels(lot_dir / s.labels_filename)
    for e in label_errors:
        log.warning("labels %s — %s", lot, e)

    n_ok, n_invalid, n_labeled = 0, 0, 0
    invalid: list[str] = []
    ts = utcnow()
    state = lot_state(lot_dir, s)
    with get_conn(s.db_path) as conn:
        conn.execute(
            """INSERT INTO lots(name, path, n_images, has_labels, fingerprint, status, created_at, updated_at)
               VALUES (?,?,?,?,?, 'ingesting', ?, ?)
               ON CONFLICT(name) DO UPDATE SET status='ingesting', updated_at=excluded.updated_at""",
            (lot, str(lot_dir), state.n_images, int(state.has_labels), state.fingerprint, ts, ts),
        )
        if template_created:
            # Le watcher avait enregistré l'empreinte d'avant le gabarit : on la remet à jour, sinon
            # il croirait au tour suivant que les annotations ont changé et relancerait la pipeline.
            conn.execute("UPDATE lots SET fingerprint=? WHERE name=?", (state.fingerprint, lot))
        for img_path in list_images(lot_dir):
            try:
                with Image.open(img_path) as im:
                    im.verify()
                with Image.open(img_path) as im:
                    width, height = im.size
            except Exception as exc:  # image corrompue : on la signale, on continue
                n_invalid += 1
                invalid.append(img_path.name)
                log.warning("image invalide %s/%s : %s", lot, img_path.name, exc)
                continue
            raw = img_path.read_bytes()
            sha = hashlib.sha256(raw).hexdigest()
            split = assign_split(lot, img_path.name, sha, s.val_fraction_mod)
            lab = labels.get(img_path.name)
            label_values = [lab[a] if lab else None for a in ATTRIBUTE_NAMES]
            conn.execute(
                f"""INSERT INTO images(lot, filename, path, sha256, width, height, split, {", ".join(ATTRIBUTE_NAMES)},
                        labeled, ingested_at)
                    VALUES (?,?,?,?,?,?,?, {", ".join("?" * len(ATTRIBUTE_NAMES))}, ?, ?)
                    ON CONFLICT(lot, filename) DO UPDATE SET
                        path=excluded.path, sha256=excluded.sha256, width=excluded.width, height=excluded.height,
                        split=excluded.split, {", ".join(f"{a}=excluded.{a}" for a in ATTRIBUTE_NAMES)},
                        labeled=excluded.labeled""",
                (lot, img_path.name, str(img_path), sha, width, height, split, *label_values, int(lab is not None), ts),
            )
            image_id = conn.execute("SELECT id FROM images WHERE lot=? AND filename=?", (lot, img_path.name)).fetchone()[0]
            store_image_file(conn, image_id, img_path, raw, ts)
            n_ok += 1
            n_labeled += int(lab is not None)

        # Les images désormais annotées ne sont plus « à demander au prof ».
        conn.execute(
            """UPDATE annotation_requests SET status='done'
               WHERE lot=? AND image_id IN (SELECT id FROM images WHERE lot=? AND labeled=1)""",
            (lot, lot),
        )
        conn.execute(
            "UPDATE lots SET n_images=?, n_labeled=?, has_labels=?, status='ingested', updated_at=? WHERE name=?",
            (n_ok, n_labeled, int(n_labeled > 0), utcnow(), lot),
        )
    summary = {
        "lot": lot,
        "n_images": n_ok,
        "n_invalid": n_invalid,
        "invalid_files": invalid,
        "n_labeled": n_labeled,
        "label_errors": label_errors,
        "fully_labeled": n_ok > 0 and n_labeled == n_ok,
    }
    log.info("ingestion %s", summary)
    return summary
