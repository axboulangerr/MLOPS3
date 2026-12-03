"""Enchaîne toutes les étapes du DAG sur un petit échantillon (sans Airflow ni MLflow)."""
from __future__ import annotations

import pytest

pytest.importorskip("torch")

from app.core.database import get_conn  # noqa: E402
from app.services.annotation import request_annotations  # noqa: E402
from app.services.drift import detect_drift, raise_drift_alert  # noqa: E402
from app.services.features import extract_lot_features  # noqa: E402
from app.services.inference import predict_lot  # noqa: E402
from app.services.ingestion import ingest_lot  # noqa: E402
from app.services.selection import get_champion, select_best_model  # noqa: E402
from app.services.similarity import semantic_comparison  # noqa: E402
from app.services.training import prepare_training, train_architecture  # noqa: E402
from tests.conftest import copy_lot  # noqa: E402


def run_lot(lot, archs):
    ingest_lot(lot)
    extract_lot_features(lot)
    comp = semantic_comparison(lot)
    annot = request_annotations(lot)
    plan = prepare_training(lot)
    if plan["train"]:
        for a in archs:
            train_architecture(a, plan["training_run_id"], plan["dataset_version"])
    sel = select_best_model(plan.get("training_run_id") if plan["train"] else None)
    pred = predict_lot(lot)
    drift = detect_drift(lot)
    alert = raise_drift_alert(drift)
    return dict(comp=comp, annot=annot, plan=plan, sel=sel, pred=pred, drift=drift, alert=alert)


def test_full_pipeline(env, tmp_path):
    copy_lot("lot0", env.data_dir, 60, with_labels=True)
    copy_lot("lot2", env.data_dir, 20, with_labels=False)

    r0 = run_lot("lot0", ["cnn1_vgg", "cnn4_inception"])
    assert r0["plan"]["train"] and r0["sel"]["changed"]
    assert r0["annot"]["n_requested"] == 0
    assert r0["pred"]["n_predicted"] == 60
    champ = get_champion()
    assert champ and champ["architecture"] in {"cnn1_vgg", "cnn4_inception"}
    assert champ["version"] == 1 and champ["config"].startswith("sans cadre, inversé")
    assert champ["n_train"] + champ["n_val"] == 60 and '"lot0"' in champ["train_lots"]
    assert champ["checkpoint_path"].endswith("_v1.pt")

    # Bouton « Prédire » : CSV exactement au format labels.csv (relu par l'ingestion sans erreur)
    from app.services.inference import predictions_csv
    from app.services.ingestion import read_labels

    content, info = predictions_csv("lot0")
    lines = content.strip().splitlines()
    assert lines[0] == "filename,scale_type,dorsal_type,wing_type,pelvic_type,tail_type,eye_type,has_teeth"
    assert len(lines) == 61 and info["n_rows"] == 60 and info["model"]
    (tmp_csv := tmp_path / "pred.csv").write_text(content, newline="")
    labels, errors = read_labels(tmp_csv)
    assert len(labels) == 60 and not errors

    r2 = run_lot("lot2", ["cnn1_vgg"])
    assert not r2["plan"]["train"]  # aucune nouvelle étiquette : pas de réentraînement
    assert r2["annot"]["n_requested"] == 20  # le prof doit annoter le lot
    assert r2["pred"]["n_predicted"] == 20
    assert r2["comp"]["reference_size"] == 60
    assert "drift_share" in r2["drift"]
    assert (env.data_dir / "lot2" / "annotations_request.csv").exists()

    with get_conn(env.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM predictions").fetchone()[0] == 80 * 7
        assert conn.execute("SELECT COUNT(*) FROM drift_reports").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM image_features").fetchone()[0] == 80

    # Cartes d'attention : une par CNN entraîné, pour n'importe quel attribut.
    from app.services.attention import attention_map, latest_versions

    assert set(latest_versions()) == {"cnn1_vgg", "cnn4_inception"}
    with get_conn(env.db_path) as conn:
        image_id = conn.execute("SELECT id FROM images WHERE lot='lot0' LIMIT 1").fetchone()[0]
    for arch in ("cnn1_vgg", "cnn4_inception"):
        att = attention_map(image_id, arch, "tail_type")
        assert att["image"].startswith("data:image/png;base64,") and 0 <= att["predicted"] < 6
        assert att["label"] is not None and att["correct"] == (att["label"] == att["predicted"])
    with pytest.raises(LookupError):
        attention_map(image_id, "cnn3_mobile", "eye_type")  # jamais entraîné ici
