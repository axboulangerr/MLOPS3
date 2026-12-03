"""Entraînement des 4 CNN candidats + suivi MLflow + enregistrement dans SQLite."""
from __future__ import annotations

import json
import os
import random
import time
from pathlib import Path

import numpy as np

from app.core.attributes import ATTRIBUTE_NAMES
from app.core.config import Settings, get_settings
from app.core.database import get_conn, utcnow
from app.core.logging import get_logger
from app.services.dataset import dataset_version, labeled_rows

log = get_logger(__name__)

MIN_TRAIN, MIN_VAL = 20, 5


# ---------------------------------------------------------------- préparation
def prepare_training(trigger_lot: str | None, force: bool = False, settings: Settings | None = None) -> dict:
    """Décide s'il faut (ré)entraîner : uniquement si les données étiquetées ont changé."""
    s = settings or get_settings()
    version, n_train, n_val = dataset_version(s)
    with get_conn(s.db_path) as conn:
        last = conn.execute(
            "SELECT dataset_version FROM training_runs WHERE status='done' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if n_train < MIN_TRAIN or n_val < MIN_VAL:
            return {"train": False, "reason": f"pas assez d'images étiquetées ({n_train} train / {n_val} val)",
                    "dataset_version": version}
        if last and last["dataset_version"] == version and not force:
            return {"train": False, "reason": "données étiquetées inchangées depuis le dernier entraînement",
                    "dataset_version": version}
        cur = conn.execute(
            """INSERT INTO training_runs(dataset_version, trigger_lot, n_train, n_val, status, started_at)
               VALUES (?,?,?,?, 'running', ?)""",
            (version, trigger_lot, n_train, n_val, utcnow()),
        )
        run_id = cur.lastrowid
    return {"train": True, "training_run_id": run_id, "dataset_version": version, "n_train": n_train, "n_val": n_val}


def training_order(architectures: list[str], settings: Settings | None = None) -> list[str]:
    """Ordre d'entraînement : du meilleur CNN au moins bon (F1 de validation de sa dernière version).

    Le meilleur candidat est réentraîné en premier : c'est lui qui a le plus de chances de devenir
    champion, son nouveau score est connu au plus tôt. Les CNN jamais entraînés passent en dernier,
    dans l'ordre des candidats.
    """
    s = settings or get_settings()
    with get_conn(s.db_path) as conn:
        f1 = {r["architecture"]: r["val_mean_f1"] or 0.0 for r in conn.execute(
            "SELECT architecture, val_mean_f1 FROM models m "
            "WHERE id = (SELECT MAX(id) FROM models WHERE architecture = m.architecture)")}
    rank = {a: i for i, a in enumerate(architectures)}
    return sorted(architectures, key=lambda a: (a not in f1, -f1.get(a, 0.0), rank[a]))


# ---------------------------------------------------------------- évaluation
def predict_proba(model, rows: list[dict], settings: Settings | None = None, batch_size: int = 32):
    """Renvoie {attribut: matrice de probabilités (n, k)} dans l'ordre de `rows`."""
    import torch
    from torch.utils.data import DataLoader

    from app.services.dataset import FishDataset, build_transform

    from app.core.device import resolve_device

    s = settings or get_settings()
    dev = resolve_device()
    pre = getattr(model, "preprocess", "rgb")
    ds = FishDataset(rows, build_transform(False, s, preprocess=pre), with_labels=False, preprocess=pre, settings=s)
    out: dict[str, list] = {a: [] for a in ATTRIBUTE_NAMES}
    model.to(dev).eval()
    with torch.no_grad():
        for x, _ in DataLoader(ds, batch_size=batch_size, shuffle=False,
                               pin_memory=dev.type == "cuda"):
            logits = model(x.to(dev, non_blocking=True))
            for a in ATTRIBUTE_NAMES:
                out[a].append(torch.softmax(logits[a], dim=1).cpu().numpy())
    return {a: np.concatenate(v) if v else np.zeros((0, 0)) for a, v in out.items()}


def compute_metrics(probas: dict[str, np.ndarray], rows: list[dict]) -> dict[str, float]:
    from sklearn.metrics import accuracy_score, f1_score

    metrics: dict[str, float] = {}
    exact = np.ones(len(rows), dtype=bool)
    for a in ATTRIBUTE_NAMES:
        y = np.array([r[a] for r in rows])
        p = probas[a].argmax(axis=1)
        metrics[f"f1_{a}"] = float(f1_score(y, p, average="macro", zero_division=0))
        metrics[f"acc_{a}"] = float(accuracy_score(y, p))
        exact &= y == p
    metrics["mean_f1"] = float(np.mean([metrics[f"f1_{a}"] for a in ATTRIBUTE_NAMES]))
    metrics["exact_match"] = float(exact.mean()) if len(rows) else 0.0
    return metrics


def evaluate(model, rows: list[dict], settings: Settings | None = None) -> dict[str, float]:
    return compute_metrics(predict_proba(model, rows, settings), rows)


# ---------------------------------------------------------------- entraînement
def _seed_everything(seed: int) -> None:
    import torch

    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def _mlflow():
    """Client MLflow si configuré, sinon None (tests / exécution locale sans serveur)."""
    s = get_settings()
    if not s.mlflow_tracking_uri:
        return None
    import mlflow

    mlflow.set_tracking_uri(s.mlflow_tracking_uri)
    mlflow.set_experiment(s.mlflow_experiment)
    return mlflow


def hparams_for(arch: str, settings: Settings, overrides: dict | None = None) -> dict:
    """Hyperparamètres : valeurs de base, puis celles du candidat (app/core/candidates.py), puis surcharges.

    backbone_mult : facteur de lr du tronc par rapport aux têtes (1.0 pour un réseau entraîné de zéro).
    """
    from app.core.candidates import CANDIDATES, candidate_hparams

    hp = {"epochs": settings.epochs, "lr": settings.learning_rate, "backbone_mult": 0.3,
          "batch_size": settings.batch_size, "weight_decay": 1e-4, "label_smoothing": 0.0, "augment": "light",
          "preprocess": "rgb"}
    if arch in CANDIDATES:
        hp.update(candidate_hparams(arch))
    hp.update(overrides or {})
    if os.getenv("FORCE_EPOCHS"):  # tests / essais rapides
        hp["epochs"] = int(os.environ["FORCE_EPOCHS"])
    return hp


def fit_model(arch: str, train_rows: list[dict], hp: dict, settings: Settings | None = None, on_epoch=None):
    """Entraîne une architecture sur `train_rows` et renvoie le modèle (partagé pipeline / benchmark)."""
    import torch
    from torch import nn
    from torch.utils.data import DataLoader

    from app.core.device import move, resolve_device
    from app.models.cnn import build_model
    from app.services.dataset import FishDataset, build_transform

    s = settings or get_settings()
    torch.set_num_threads(s.torch_threads)
    _seed_everything(s.seed)
    dev = resolve_device()
    pre = hp.get("preprocess", "rgb")
    model = build_model(arch, in_channels=1 if pre != "rgb" else 3, preprocess=pre).to(dev)
    tf = build_transform(True, s, strong=hp.get("augment") == "strong", preprocess=pre,
                         augment=hp.get("augment") != "none")
    loader = DataLoader(FishDataset(train_rows, tf, preprocess=pre, settings=s), batch_size=hp["batch_size"],
                        shuffle=True, pin_memory=dev.type == "cuda")
    if hasattr(model, "backbone") and hasattr(model, "heads"):
        params = [
            {"params": model.backbone.parameters(), "lr": hp["lr"] * hp["backbone_mult"]},
            {"params": model.heads.parameters(), "lr": hp["lr"]},
        ]
    else:  # modèle d'un seul bloc (ex. cnn5_oeil_dents) : un seul taux d'apprentissage
        params = [{"params": model.parameters(), "lr": hp["lr"]}]
    opt = torch.optim.AdamW(params, weight_decay=hp["weight_decay"])
    sched = (torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, hp["epochs"]))
             if hp.get("scheduler", "cosine") == "cosine" else None)
    loss_fn = nn.CrossEntropyLoss(label_smoothing=hp.get("label_smoothing", 0.0))
    for epoch in range(hp["epochs"]):
        model.train()
        total, n = 0.0, 0
        for x, y in loader:
            x, y = move(x, dev), move(y, dev)
            opt.zero_grad()
            out = model(x)
            loss = sum(loss_fn(out[a], y[a]) for a in ATTRIBUTE_NAMES)
            loss.backward()
            opt.step()
            total += float(loss) * len(x)
            n += len(x)
        if sched:
            sched.step()
        train_loss = total / max(n, 1)
        log.info("%s epoch %d/%d loss=%.4f", arch, epoch + 1, hp["epochs"], train_loss)
        if on_epoch:
            on_epoch(epoch, train_loss)
    return model


def describe_config(hp: dict) -> str:
    """Libellé lisible de la configuration d'entraînement (affiché à côté du numéro de version)."""
    pre = hp.get("preprocess", "rgb")
    parts = [{"rgb": "couleur", "gray": "niveaux de gris", "fish_crop_inv": "recadré inversé",
              "fish_frame_inv": "sans cadre, inversé"}.get(pre, "noir et blanc recadré")]
    parts.append(f"{hp['epochs']} époques")
    if hp.get("augment") == "strong":
        parts.append("augmentation forte")
    elif hp.get("augment") == "none":
        parts.append("sans augmentation")
    return " · ".join(parts)


def next_model_version(arch: str, settings: Settings) -> int:
    with get_conn(settings.db_path) as conn:
        row = conn.execute("SELECT MAX(version) FROM models WHERE architecture=?", (arch,)).fetchone()
    return (row[0] or 0) + 1


def lots_breakdown(rows: list[dict]) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in rows:
        out[r["lot"]] = out.get(r["lot"], 0) + 1
    return dict(sorted(out.items()))


def train_architecture(arch: str, training_run_id: int, version: str, settings: Settings | None = None) -> dict:
    import torch

    from app.core.device import describe

    s = settings or get_settings()
    hardware = describe()
    train_rows, val_rows = labeled_rows("train", s), labeled_rows("val", s)
    hp = hparams_for(arch, s)
    model_version = next_model_version(arch, s)
    config = describe_config(hp)

    mlflow = _mlflow()
    run_ctx = mlflow.start_run(run_name=f"{arch}-v{model_version}") if mlflow else None
    mlflow_run_id = run_ctx.info.run_id if run_ctx else None
    t0 = time.time()
    try:
        if mlflow:
            mlflow.set_tags({"architecture": arch, "model_version": model_version, "config": config,
                             "dataset_version": version, "training_run_id": training_run_id,
                             "device": hardware["device"], "gpu": hardware.get("gpu_name", "-")})
            mlflow.log_params({
                "architecture": arch, **hp, "image_size": f"{s.image_height}x{s.image_width}",
                "n_train": len(train_rows), "n_val": len(val_rows), "pretrained": os.getenv("PRETRAINED", "1"),
                **{f"hw_{k}": v for k, v in hardware.items()},
            })
        from app.services.health import beat

        started = utcnow()
        beat(f"train:{arch}", {"epoch": 0, "epochs": hp["epochs"], "started_at": started}, s)

        def on_epoch(e, loss):
            # Signe de vie à chaque époque : la page du site repère un entraînement figé ou trop long.
            beat(f"train:{arch}", {"epoch": e + 1, "epochs": hp["epochs"], "started_at": started}, s)
            if mlflow:
                mlflow.log_metric("train_loss", loss, step=e)

        model = fit_model(arch, train_rows, hp, s, on_epoch)

        metrics = evaluate(model, val_rows, s)
        train_seconds = time.time() - t0

        # Checkpoint enregistré sur CPU : le conteneur API (PyTorch CPU) doit pouvoir le relire.
        model = model.to("cpu")
        ckpt_dir = s.models_dir / version
        ckpt_dir.mkdir(parents=True, exist_ok=True)
        ckpt_path = ckpt_dir / f"{arch}_v{model_version}.pt"
        torch.save({"architecture": arch, "state_dict": model.state_dict(), "dataset_version": version,
                    "preprocess": model.preprocess, "in_channels": 1 if model.preprocess != "rgb" else 3,
                    "metrics": metrics, "image_size": [s.image_height, s.image_width]}, ckpt_path)

        if mlflow:
            mlflow.log_metrics({f"val_{k}": v for k, v in metrics.items()})
            mlflow.log_metric("train_seconds", train_seconds)
            mlflow.log_artifact(str(ckpt_path), artifact_path="checkpoint")
            import mlflow.pytorch

            mlflow.pytorch.log_model(model, artifact_path="model")
    finally:
        from app.services.health import clear

        clear(f"train:{arch}", s)
        if mlflow:
            mlflow.end_run()

    with get_conn(s.db_path) as conn:
        cur = conn.execute(
            """INSERT INTO models(training_run_id, architecture, version, config, mlflow_run_id, checkpoint_path,
                   dataset_version, val_mean_f1, val_exact_match, metrics_json, train_seconds, n_train, n_val,
                   train_lots, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (training_run_id, arch, model_version, config, mlflow_run_id, str(ckpt_path), version,
             metrics["mean_f1"], metrics["exact_match"], json.dumps(metrics), train_seconds, len(train_rows),
             len(val_rows), json.dumps(lots_breakdown(train_rows)), utcnow()),
        )
        model_id = cur.lastrowid
    log.info("%s terminé : mean_f1=%.4f exact=%.4f (%.0fs)", arch, metrics["mean_f1"], metrics["exact_match"],
             train_seconds)
    return {"model_id": model_id, "architecture": arch, "version": model_version, "config": config,
            "n_train": len(train_rows), "n_val": len(val_rows), "mlflow_run_id": mlflow_run_id,
            "val_mean_f1": metrics["mean_f1"], "val_exact_match": metrics["exact_match"],
            "checkpoint_path": str(ckpt_path)}


def mark_training_run(training_run_id: int, status: str, settings: Settings | None = None) -> None:
    s = settings or get_settings()
    with get_conn(s.db_path) as conn:
        conn.execute("UPDATE training_runs SET status=?, finished_at=? WHERE id=?", (status, utcnow(), training_run_id))


def checkpoint_exists(path: str) -> bool:
    return Path(path).exists()
