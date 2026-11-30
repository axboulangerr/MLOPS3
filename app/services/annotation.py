"""Étape « Demander au prof les annotations ».

Pour un lot sans (ou avec peu d') étiquettes, on liste les images à annoter, les plus
« nouvelles » d'abord (faible similarité à An). La demande est écrite :
- dans SQLite (table annotation_requests, lue par l'API / le front / Grafana) ;
- dans app/data/<lot>/annotations_request.csv, gabarit à compléter.

Le professeur renvoie un `labels.csv` (même format que lot0), soit en déposant le fichier
dans le dossier du lot, soit via l'écran d'annotation du front. Le watcher Airflow voit
le changement d'empreinte et relance la pipeline : c'est la boucle de réentraînement.
"""
from __future__ import annotations

import csv

from app.core.attributes import ATTRIBUTE_NAMES
from app.core.config import Settings, get_settings
from app.core.database import get_conn, utcnow
from app.core.logging import get_logger

log = get_logger(__name__)


def request_annotations(lot: str, reason_override: str | None = None, settings: Settings | None = None) -> dict:
    s = settings or get_settings()
    with get_conn(s.db_path) as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                """SELECT i.id, i.filename, c.max_similarity, c.is_novel
                   FROM images i LEFT JOIN semantic_comparisons c ON c.image_id = i.id
                   WHERE i.lot=? AND i.labeled=0""",
                (lot,),
            )
        ]
        if not rows:
            log.info("annotation %s : toutes les images sont étiquetées", lot)
            return {"lot": lot, "n_requested": 0}

        ts = utcnow()
        for r in rows:
            sim = r["max_similarity"]
            priority = 1.0 - sim if sim is not None else 0.5
            if r["is_novel"]:
                priority += 1.0
            reason = reason_override or ("image_nouvelle" if r["is_novel"] else "lot_non_etiquete")
            r["priority"], r["reason"] = round(priority, 4), reason
            conn.execute(
                """INSERT INTO annotation_requests(lot, image_id, priority, reason, status, created_at)
                   VALUES (?,?,?,?, 'pending', ?)
                   ON CONFLICT(image_id) DO UPDATE SET priority=excluded.priority, reason=excluded.reason,
                       status='pending'""",
                (lot, r["id"], r["priority"], reason, ts),
            )
        conn.execute("UPDATE lots SET status='awaiting_annotation', updated_at=? WHERE name=?", (ts, lot))

    rows.sort(key=lambda r: -r["priority"])
    out = s.data_dir / lot / s.annotation_request_filename
    try:
        with out.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["filename", *ATTRIBUTE_NAMES, "priority", "reason"])
            for r in rows:
                w.writerow([r["filename"], *[""] * len(ATTRIBUTE_NAMES), r["priority"], r["reason"]])
    except OSError as exc:  # dossier en lecture seule : la demande reste dans SQLite
        log.warning("impossible d'écrire %s : %s", out, exc)
        out = None

    n_novel = sum(1 for r in rows if r["is_novel"])
    log.info("annotation %s : %d images demandées (%d nouvelles)", lot, len(rows), n_novel)
    return {"lot": lot, "n_requested": len(rows), "n_novel": n_novel, "request_file": str(out) if out else None}


def save_annotations(lot: str, labels: dict[str, dict[str, int]], settings: Settings | None = None) -> str:
    """Fusionne des annotations (venant du front) dans app/data/<lot>/labels.csv."""
    from app.services.ingestion import read_labels

    s = settings or get_settings()
    path = s.data_dir / lot / s.labels_filename
    existing, _ = read_labels(path)
    existing.update(labels)
    tmp = path.with_suffix(".csv.tmp")
    with tmp.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["filename", *ATTRIBUTE_NAMES])
        for fname in sorted(existing):
            w.writerow([fname, *[existing[fname][a] for a in ATTRIBUTE_NAMES]])
    tmp.replace(path)  # écriture atomique : le watcher ne lit jamais un fichier à moitié écrit
    return str(path)
