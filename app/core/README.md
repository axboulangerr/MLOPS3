# app/core : le socle commun

Ces modules n'importent pas torch (sauf `process.py` indirectement) : Airflow peut les charger à chaque analyse de DAG sans ralentir.

## Les fichiers

| Fichier | Ce qu'il fait |
|---|---|
| `config.py` | Toute la configuration, lue dans les variables d'environnement (`Settings`, `get_settings()`) |
| `database.py` | Schéma de la base SQLite, connexion (`get_conn`), migrations, journal des étapes (`log_event`) |
| `attributes.py` | Les 7 attributs à prédire et leur nombre de classes |
| `candidates.py` | La liste des CNN en compétition et leurs hyperparamètres d'entraînement |
| `process.py` | `run_isolated` : lance une étape lourde dans un processus Python neuf |
| `logging.py` | Format des logs |
| `telemetry.py` | OpenTelemetry : logs et traces de l'API → table `api_logs` (section « Journal de l'API » de Grafana) |

## Les 7 attributs (`attributes.py`)

`scale_type` (4 classes), `dorsal_type`, `wing_type`, `pelvic_type` (2), `tail_type` (6), `eye_type`, `has_teeth` (2). Chaque CNN a une sortie par attribut ; le score principal est le **F1 macro moyen** sur les 7.

## Les CNN candidats (`candidates.py`)

`CANDIDATES` associe chaque CNN à ses réglages, qui complètent `SCRATCH_DEFAULTS` :

- `cnn1_vgg`, `cnn2_resnet`, `cnn3_mobile`, `cnn4_inception` : images couleur, 60 époques, augmentation forte ;
- `cnn5_oeil_dents` : recette du notebook de l'équipe (poisson recadré, pixels inversés, sans augmentation, 50 époques).

Ajouter ou retirer un nom ici suffit : le DAG crée une tâche `train_<nom>` par entrée, et la page Modèles affiche une carte par entrée.

## La base SQLite (`database.py`)

Mode WAL (lectures et écritures en parallèle). Les tables, dans l'ordre du trajet d'un lot :

| Table | Contenu |
|---|---|
| `lots` | Un lot par dossier : nombre d'images, empreinte, statut dans la pipeline |
| `images`, `image_files` | Les images (attributs annotés ou non, split train/val) et leurs fichiers binaires |
| `image_features` | Les embeddings ResNet-18 et quelques statistiques d'image |
| `semantic_comparisons` | Pour chaque image : similarité au plus proche voisin connu, image « nouvelle » ou non |
| `annotation_requests` | Le plan d'annotation : combien d'images demander dans chaque lot |
| `train_requests` | Les entraînements demandés depuis le site |
| `training_runs`, `models` | Les entraînements et chaque version de chaque CNN (scores, poids, images utilisées) |
| `predictions` | Les prédictions du champion pour chaque image |
| `drift_reports`, `alerts` | Les analyses Evidently et les alertes de drift |
| `pipeline_events` | Le journal de toutes les étapes, affiché dans Grafana |
| `api_logs` | Le journal de l'API collecté par OpenTelemetry : requêtes, erreurs, latences, `trace_id` |

`MIGRATIONS` ajoute les colonnes apparues après coup (`ALTER TABLE`), pour ne jamais devoir recréer la base.

## Pourquoi `run_isolated` (`process.py`)

Sur macOS, Airflow lance ses tâches par *fork*. Or torch, numpy et OpenMP se bloquent souvent dans un processus forké. `run_isolated("module:fonction", …)` démarre donc un interpréteur neuf (*spawn*), y importe la fonction et renvoie son résultat. Toutes les tâches du DAG passent par là.

## Variables d'environnement principales (`config.py`)

| Variable | Défaut | Rôle |
|---|---|---|
| `DATA_DIR` | `app/data` | Où le watcher cherche les lots |
| `STORAGE_DIR` | `storage` | Base, modèles, rapports |
| `MLFLOW_TRACKING_URI` | vide | Serveur MLflow (vide : pas de suivi, utile en test) |
| `IMAGE_HEIGHT` × `IMAGE_WIDTH` | 160 × 256 | Taille d'entrée des CNN |
| `VAL_SPLIT_MOD` | 5 | Une image sur 5 en validation (par hash, donc stable) |
| `TORCH_THREADS` | 2 | Threads CPU pour l'entraînement |
| `NOVELTY_QUANTILE` | 0.05 | Seuil de nouveauté de la comparaison sémantique |
| `DRIFT_ALPHA`, `DRIFT_SHARE_THRESHOLD`, `DRIFT_NULL_DRAWS` | 0.05, 0.2, 200 | Calibrage du drift (voir `app/services/README.md`) |
| `LOT_STABLE_SECONDS` | 20 | Délai sans modification avant de traiter un lot (copie terminée) |
| `API_LOG_LEVEL`, `API_LOG_RETENTION_DAYS`, `API_LOG_EXCLUDE_PATHS` | INFO, 7, `/health,/docs…` | Journal de l'API : niveau, purge, routes non tracées |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | vide | Export OTLP supplémentaire (Loki, Tempo…) ; vide : SQLite seulement |

Les réglages du budget d'annotation (`ANNOTATION_BUDGET`, `EXPECTED_LOTS`…) sont décrits dans `app/services/README.md`.
