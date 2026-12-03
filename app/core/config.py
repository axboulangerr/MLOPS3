"""Configuration centrale, pilotée par variables d'environnement.

Les mêmes chemins sont utilisés en local et dans les conteneurs (Airflow, API) :
le dépôt est monté sur /opt/project, donc PROJECT_ROOT suffit à tout résoudre.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(os.getenv("PROJECT_ROOT", Path(__file__).resolve().parents[2]))


def _env_int(name: str, default: int) -> int:
    return int(os.getenv(name, default))


def _env_float(name: str, default: float) -> float:
    return float(os.getenv(name, default))


@dataclass(frozen=True)
class Settings:
    # Données : chaque sous-dossier `lot*` de DATA_DIR est un lot d'images.
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("DATA_DIR", PROJECT_ROOT / "app" / "data")))
    lot_prefix: str = field(default_factory=lambda: os.getenv("LOT_PREFIX", "lot"))
    labels_filename: str = "labels.csv"
    annotation_request_filename: str = "annotations_request.csv"

    # Stockage : base SQLite métier, checkpoints, rapports Evidently.
    storage_dir: Path = field(default_factory=lambda: Path(os.getenv("STORAGE_DIR", PROJECT_ROOT / "storage")))

    # MLflow
    mlflow_tracking_uri: str = field(default_factory=lambda: os.getenv("MLFLOW_TRACKING_URI", ""))
    mlflow_experiment: str = field(default_factory=lambda: os.getenv("MLFLOW_EXPERIMENT", "fish-attributes"))
    registered_model_name: str = field(default_factory=lambda: os.getenv("MLFLOW_MODEL_NAME", "fish-attributes-classifier"))

    # Entraînement
    image_height: int = field(default_factory=lambda: _env_int("IMAGE_HEIGHT", 160))
    image_width: int = field(default_factory=lambda: _env_int("IMAGE_WIDTH", 256))
    epochs: int = field(default_factory=lambda: _env_int("TRAIN_EPOCHS", 12))
    batch_size: int = field(default_factory=lambda: _env_int("TRAIN_BATCH_SIZE", 16))
    learning_rate: float = field(default_factory=lambda: _env_float("TRAIN_LR", 1e-3))
    val_fraction_mod: int = field(default_factory=lambda: _env_int("VAL_SPLIT_MOD", 5))  # 1 image sur 5 en validation
    seed: int = field(default_factory=lambda: _env_int("SEED", 42))
    torch_threads: int = field(default_factory=lambda: _env_int("TORCH_THREADS", 2))
    # Périphérique de calcul : auto (GPU CUDA si disponible), cuda, cuda:0 ou cpu — voir app/core/device.py
    torch_device: str = field(default_factory=lambda: os.getenv("TORCH_DEVICE", "auto"))

    # Comparaison sémantique / drift
    novelty_quantile: float = field(default_factory=lambda: _env_float("NOVELTY_QUANTILE", 0.05))
    # Drift calibré (app/services/drift.py) : risque d'erreur par lot, part minimale de colonnes en écart,
    # nombre de pseudo-lots tirés dans la référence pour estimer l'écart dû au hasard.
    # Changement de champion seulement si le candidat bat le champion dans au moins cette part des
    # rééchantillonnages appariés de la validation (app/services/evaluation.py).
    champion_confidence: float = field(default_factory=lambda: _env_float("CHAMPION_CONFIDENCE", 0.95))
    drift_alpha: float = field(default_factory=lambda: _env_float("DRIFT_ALPHA", 0.05))
    drift_share_threshold: float = field(default_factory=lambda: _env_float("DRIFT_SHARE_THRESHOLD", 0.2))
    drift_null_draws: int = field(default_factory=lambda: _env_int("DRIFT_NULL_DRAWS", 200))
    pca_components: int = field(default_factory=lambda: _env_int("DRIFT_PCA_COMPONENTS", 10))

    # Watcher : un lot n'est pris que si ses fichiers sont stables depuis N secondes.
    lot_stable_seconds: int = field(default_factory=lambda: _env_int("LOT_STABLE_SECONDS", 20))

    # API REST d'Airflow (bouton « Débloquer » du site) : mêmes identifiants que l'interface.
    airflow_api_url: str = field(default_factory=lambda: os.getenv("AIRFLOW_API_URL", "http://127.0.0.1:8080/api/v1"))
    airflow_user: str = field(default_factory=lambda: os.getenv("AIRFLOW_ADMIN_USER", "admin"))
    airflow_password: str = field(default_factory=lambda: os.getenv("AIRFLOW_ADMIN_PASSWORD", "admin"))

    @property
    def db_path(self) -> Path:
        return Path(os.getenv("DB_PATH", self.storage_dir / "mlops.db"))

    @property
    def models_dir(self) -> Path:
        return self.storage_dir / "models"

    @property
    def reports_dir(self) -> Path:
        return self.storage_dir / "reports"

    def ensure_dirs(self) -> None:
        for d in (self.storage_dir, self.models_dir, self.reports_dir):
            d.mkdir(parents=True, exist_ok=True)


def get_settings() -> Settings:
    s = Settings()
    s.ensure_dirs()
    return s
