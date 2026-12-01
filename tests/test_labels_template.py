"""Gabarit labels.csv créé à l'ajout d'un lot, et édition ligne par ligne depuis le front."""
from __future__ import annotations

from app.core.attributes import ATTRIBUTE_NAMES
from app.services.annotation import ensure_labels_template, save_annotations
from app.services.ingestion import ingest_lot, read_labels
from app.services.lots import find_lots_to_process
from tests.conftest import copy_lot

FULL = dict.fromkeys(ATTRIBUTE_NAMES, 0)


def test_template_created_with_one_empty_row_per_image(env):
    lot = copy_lot("lot2", env.data_dir, 5, with_labels=False)
    assert ensure_labels_template(lot, env) is True
    text = (lot / "labels.csv").read_text()
    assert text.splitlines()[0] == "filename," + ",".join(ATTRIBUTE_NAMES)
    assert len(text.splitlines()) == 6  # en-tête + 5 images
    assert text.splitlines()[1].endswith("," * len(ATTRIBUTE_NAMES))


def test_template_not_overwritten(env):
    lot = copy_lot("lot0", env.data_dir, 5, with_labels=True)
    before = (lot / "labels.csv").read_text()
    assert ensure_labels_template(lot, env) is False
    assert (lot / "labels.csv").read_text() == before


def test_empty_rows_are_not_labels_nor_errors(env):
    lot = copy_lot("lot2", env.data_dir, 5, with_labels=False)
    ensure_labels_template(lot, env)
    labels, errors = read_labels(lot / "labels.csv")
    assert labels == {} and errors == []


def test_partially_filled_row_is_reported(env):
    lot = copy_lot("lot2", env.data_dir, 2, with_labels=False)
    (lot / "labels.csv").write_text(
        "filename," + ",".join(ATTRIBUTE_NAMES) + "\nfish_x.png,1," + "," * (len(ATTRIBUTE_NAMES) - 2) + "\n")
    labels, errors = read_labels(lot / "labels.csv")
    assert labels == {} and len(errors) == 1 and "partiellement" in errors[0]


def test_ingestion_creates_template_without_retriggering_pipeline(env):
    copy_lot("lot2", env.data_dir, 5, with_labels=False)
    assert find_lots_to_process(env)[0]["reason"] == "new_lot"
    summary = ingest_lot("lot2", env)
    assert summary["n_labeled"] == 0 and summary["label_errors"] == []
    assert (env.data_dir / "lot2" / "labels.csv").exists()
    # L'empreinte enregistrée tient compte du gabarit : pas de second déclenchement.
    assert find_lots_to_process(env) == []


def test_zip_without_labels_arrives_with_its_template(env):
    """Le gabarit est déposé avant le renommage : le lot arrive complet, en une seule empreinte."""
    from tests.test_upload import PNGS, make_zip
    from app.services.upload import import_lot_zip

    raw = make_zip({f"lot7/{p.name}": p.read_bytes() for p in PNGS})
    res = import_lot_zip(raw, "lot7.zip", env)
    assert res["lot"] == "lot7" and res["has_labels"] is False
    labels_file = env.data_dir / "lot7" / "labels.csv"
    assert labels_file.exists()
    assert len(labels_file.read_text().splitlines()) == len(PNGS) + 1
    assert read_labels(labels_file) == ({}, [])   # gabarit vide : aucune étiquette, aucune erreur


def test_saving_one_image_keeps_the_other_rows(env):
    lot = copy_lot("lot2", env.data_dir, 5, with_labels=False)
    ensure_labels_template(lot, env)
    names = sorted(p.name for p in lot.glob("*.png"))
    save_annotations("lot2", {names[0]: FULL}, env)
    labels, errors = read_labels(lot / "labels.csv")
    assert errors == [] and list(labels) == [names[0]]          # une seule image annotée
    assert len((lot / "labels.csv").read_text().splitlines()) == 6  # les 5 lignes sont conservées
