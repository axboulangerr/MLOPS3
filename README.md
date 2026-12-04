# Léviathan : pipeline MLOps de classification d'attributs de poissons

[![CI](https://github.com/axboulangerr/MLOPS3/actions/workflows/ci.yml/badge.svg)](https://github.com/axboulangerr/MLOPS3/actions/workflows/ci.yml)

Chaque dessin de poisson (`app/data/lotN/*.png`, 260×160) est annoté selon 7 attributs morphologiques
(`labels.csv`) :

| Attribut | Classes |
|---|---|
| `scale_type` | 4 |
| `tail_type` | 6 |
| `dorsal_type`, `wing_type`, `pelvic_type`, `eye_type`, `has_teeth` | 2 |

**Déposer un dossier `lotN/` dans `app/data` lance automatiquement toute la pipeline.**
Il en va de même quand on dépose un `labels.csv` dans un lot existant.

## Démarrage

```bash
cp .env.example .env
make up            # ou : docker compose up -d --build
```

Le premier build prend quelques minutes : il installe PyTorch CPU et télécharge les poids ImageNet dans l'image.

| Service | URL | Identifiants |
|---|---|---|
| Airflow | http://localhost:8080 | admin / admin |
| MLflow | http://localhost:5001 | — |
| Grafana | http://localhost:3000 | admin / admin |
| Front (lots, images, modèles, drift) | http://localhost:8088 | — |
| API FastAPI | http://localhost:8000/docs | — |
| Jaeger (traces OpenTelemetry) | http://localhost:16686 | — |
| Prometheus (métriques OpenTelemetry) | http://localhost:9090 | — |

Au démarrage, le DAG `lot_watcher` trouve `lot0`, `lot1` et `lot2` et lance une exécution de
`fish_mlops_pipeline` par lot. Les exécutions passent une par une (`max_active_runs=1`).

## Architecture (cf. schéma)

```
app/data/lotN/  ──(lot_watcher, toutes les minutes)──▶  fish_mlops_pipeline(conf={"lot": "lotN"})

reception_images ─┬─▶ stockage_caracteristiques_sqlite ─▶ comparaison_semantique ─▶ demande_annotations_prof
                  │      (ResNet-18 gelé → embeddings 512-d en SQLite)  (An vs Nn)
                  ├─▶ inference_production (champion actuel) ─▶ evidently_drift ─┬▶ publication_grafana
                  │                                                              └▶ alerte_drift ──┐
                  └─▶ demande_entrainement (table train_requests, ne bloque pas le lot)            │
                                ┆                                                                  │
                                ▼  DAG train_models, en parallèle                                  │
                      preparer_entrainement ─▶ train_cnn1 … train_cnn5 (MLflow)                     │
                                ─▶ choix_meilleur_modele (alias « champion ») ─▶ reprédiction du lot│
                                                                                                   │
     demande d'annotation ◀──────────────────────────────────────────────────────────────────┘
     le prof dépose labels.csv (ou annote dans le front) ─▶ lot_watcher ─▶ reception_images   (boucle « Alerte Drift »)
```

| Bloc du schéma | Implémentation |
|---|---|
| Arrivée dataset | `airflow/dags/lot_watcher_dag.py` + `app/services/lots.py` : empreinte (images + `labels.csv`) ; on attend que la copie soit finie (`LOT_STABLE_SECONDS`) |
| Réception des images | `app/services/ingestion.py` : validation PIL, sha256, split train/val déterministe, lecture et contrôle de `labels.csv` |
| Stockage du DC SQLite + CNN de caractéristiques | `app/services/features.py` : embeddings ResNet-18 ImageNet + statistiques d'image dans `image_features` |
| Comparaison sémantique An / Nn | `app/services/similarity.py` : similarité cosinus au plus proche voisin connu ; seuil de nouveauté = quantile 5 % des similarités internes à An |
| Demander au prof les annotations | `app/services/annotation.py` : table `annotation_requests` + `app/data/lotN/annotations_request.csv`, les images les plus nouvelles en premier |
| CNN 1-4 | `app/models/cnn.py` : petit CNN maison, ResNet-18, MobileNetV3-Small, EfficientNet-B0, avec une tête par attribut. Entraînement dans `app/services/training.py` |
| MLflow | serveur `mlflow` (backend SQLite, artefacts servis) : un run par CNN |
| Enregistrement des modèles dans la BDD SQLite | table `models` : checkpoint, F1 macro par attribut, run MLflow |
| Choix du meilleur modèle | `app/services/selection.py` : les 4 candidats **et le champion en place** sont évalués sur la même validation. Le gagnant est enregistré dans le Model Registry avec l'alias `champion` |
| Inférence / Prédiction en production | `app/services/inference.py` (lot entier, table `predictions`, avec confiance) + API `POST /predict` |
| Evidently IA | `app/services/drift.py` : `DataDriftPreset` sur les stats d'image, la PCA des embeddings et les prédictions/confiances du champion. Rapport HTML dans `storage/reports/` |
| Grafana | datasource SQLite et dashboard « Léviathan » provisionnés (`grafana/`) |
| OpenTelemetry | `app/core/telemetry.py` : une trace par étape et par requête de l'API, logs rattachés à leur trace (page **Logs** du site), métriques. Collecteur, Jaeger et Prometheus dans `docker/otel/` |
| Alerte Drift → Réception | `raise_drift_alert` : table `alerts` + webhook optionnel (`ALERT_WEBHOOK_URL`) + nouvelle demande d'annotation. Le `labels.csv` du prof relance la pipeline, qui demande un réentraînement (DAG `train_models`) |

Le réentraînement n'a lieu que si les données étiquetées ont changé (`dataset_version`).
Un lot non étiqueté passe donc par la prédiction et le drift, sans réentraînement.
Pour forcer : `make trigger LOT=lot0`, ou un déclenchement manuel avec `{"lot": "lot0", "force_retrain": true}`.

## Plan d'annotation (budget de 500 images)

On peut faire annoter 500 images au total, hors lot0, réparties sur une vingtaine de lots. On choisit
**combien** d'images annoter dans un lot, pas **lesquelles**. `app/services/annotation_plan.py` fixe ce
nombre lot par lot ; la page **Lots** l'affiche et `app/data/<lot>/annotations_request.csv` le transmet
au professeur (`lot, images_a_annoter, priorite, …`).

1. Les images déjà annotées forment l'ensemble couvert. Une image est **nouvelle** si aucune image
   couverte ne lui ressemble (embeddings CNN, même seuil que la comparaison sémantique).
2. Taille d'échantillon : on simule des tirages aléatoires d'images (on ne les choisit pas) et on retient
   le plus petit nombre k qui couvre `COVERAGE_TARGET` (90 %) des images nouvelles du lot dans 80 % des
   tirages. Un lot homogène demande donc peu d'images, même s'il est entièrement nouveau.
3. Glouton : on sert d'abord le lot qui couvre le plus d'images nouvelles par image annotée, s'il a au
   moins `NOVELTY_MIN_SHARE` (25 %) d'images nouvelles. Ses images comptent ensuite comme couvertes, puis
   on réévalue les autres lots : deux lots semblables ne sont pas annotés deux fois.
4. Si le budget restant est inférieur à k, on alloue ce qui reste (au moins `MIN_IMAGES_PER_LOT`),
   sinon le lot passe « en attente ».

| Statut | Sens |
|---|---|
| Annoté | images annotées, plus rien d'utile à ajouter (lot0 hors budget) |
| À annoter · n°k | nombre d'images à faire annoter, par ordre de priorité |
| Pas besoin | déjà couvert par les lots annotés ou prévus |
| En attente (budget) | nouveau, mais le budget restant est épuisé |
| Analyse en cours | caractéristiques CNN pas encore calculées |

Un lot partiellement annoté est réévalué : s'il reste des images nouvelles non couvertes, le plan en
redemande quelques-unes. Réglages dans `.env` : `ANNOTATION_BUDGET`, `ANNOTATION_FREE_LOTS`,
`EXPECTED_LOTS`, `NOVELTY_MIN_SHARE`, `COVERAGE_TARGET`, `MIN_IMAGES_PER_LOT`.

## Arborescence et documentation

Chaque dossier a son propre README, qui explique son rôle et son fonctionnement. Ils sont aussi lisibles dans le site, page **README**.

| Dossier | Contenu |
|---|---|
| [app/](app/README.md) | Le cœur Python et le trajet d'un lot dans la pipeline |
| [app/core/](app/core/README.md) | Configuration, base SQLite, attributs, CNN candidats |
| [app/models/](app/models/README.md) | Les 5 CNN et l'extracteur de caractéristiques |
| [app/services/](app/services/README.md) | Une étape de la pipeline par module : réception, plan d'annotation, entraînement, drift… |
| [app/api/](app/api/README.md) | Les routes de l'API utilisées par le site |
| [app/data/](app/data/README.md) | Le format d'un lot et ce qui déclenche la pipeline |
| [airflow/](airflow/README.md) | Les 3 DAG : surveillance des lots, pipeline, entraînement à la demande |
| [frontend/](frontend/README.md) | Le site : pages, organisation du code |
| [frontend/src/components/](frontend/src/components/README.md) | Chaque composant du site |
| [scripts/](scripts/README.md) | Lancer sans Docker, contournements macOS |
| [tests/](tests/README.md) | Ce que vérifie chaque fichier de tests |
| [grafana/](grafana/README.md) | Le tableau de bord de surveillance |
| [docker/](docker/README.md) | Les images Docker |
| `.github/workflows/ci.yml` | Intégration continue : tests Python et compilation du front à chaque push |

`storage/` (non versionné) contient la base `mlops.db`, les poids entraînés, les rapports Evidently et les données MLflow.

## Ajouter un lot

1. Copier le dossier : `cp -r ~/nouveau_lot app/data/lot3`.
2. Moins d'une minute plus tard, `lot_watcher` déclenche `fish_mlops_pipeline` (visible dans Airflow).
3. Si le lot n'a pas de `labels.csv` : prédictions du champion, rapport de drift et demande d'annotation
   (`app/data/lot3/annotations_request.csv`, à compléter puis renommer en `labels.csv`).
4. Quand le `labels.csv` est déposé, la pipeline repart et demande un réentraînement, qui tourne à part
   (DAG `train_models`) : nouveau champion s'il est meilleur, puis reprédiction du lot. Les lots déposés
   entre-temps sont traités sans attendre la fin de l'entraînement.

## Tests

```bash
make venv && make test
```
