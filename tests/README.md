# tests : vérifier la pipeline

```
.venv/bin/python -m pytest -q
```

Chaque test tourne dans un **environnement jetable** (`conftest.py`, fixture `env`) : dossier de données et base SQLite temporaires, MLflow désactivé, une seule époque d'entraînement (`FORCE_EPOCHS=1`). Les vraies données de `app/data` et la vraie base ne sont jamais modifiées : les tests copient quelques images de `app/data/lot0`.

| Fichier | Ce qui est vérifié |
|---|---|
| `test_lots_ingestion.py` | Détection des lots (une seule fois, après la fin de la copie, à nouveau quand `labels.csv` arrive), validation de `labels.csv`, split stable, réception |
| `test_models_similarity.py` | Détection des images nouvelles ; chaque CNN produit une sortie par attribut ; la matrice sépare des lots différents |
| `test_annotation_plan.py` | Plan d'annotation : un échantillon par lot nouveau, lot mis en attente quand le budget est épuisé, plus d'images demandées pour un lot plus varié |
| `test_preprocessing.py` | Détourage et recadrage des poissons ; un CNN accepte une image à un seul canal |
| `test_pipeline_e2e.py` | Toute la pipeline d'un lot : réception, entraînement, versions, champion, prédiction, CSV |
| `test_api.py` | Routes de l'API sur une base de test : santé, lots, images, annotations, prédiction sans champion |
| `test_upload.py` | Dépôt d'un lot en zip : nommage, fichiers ignorés, chemins piégés, refus |
| `test_train_requests.py` | Demandes d'entraînement depuis le site : un CNN, tous, une seule à la fois |
| `test_telemetry.py` | OpenTelemetry : une trace par étape (lot, tâche Airflow, échec), logs rattachés à la trace même dans le processus isolé, routes `/telemetry`, métriques OTLP, rien quand c'est coupé |
| `test_drift_calibration.py` | Drift calibré sur des données synthétiques : même loi → stable, décalage → drift, baisse de confiance seule → drift |
| `test_health_realperf.py` | Santé de la pipeline (watcher muet, entraînement lent puis figé, watcher en pause pendant un entraînement) ; performance réelle limitée aux lots jamais vus |
| `test_selection_significance.py` | Champion conservé si l'écart n'est pas significatif, remplacé sinon ; F1 du bootstrap identique à scikit-learn |
| `test_docs.py` | Page README : découverte des fichiers et rendu Markdown sans HTML exécutable |
