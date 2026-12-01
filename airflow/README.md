# airflow : l'orchestration

Trois DAG dans `dags/`. Ils ne contiennent pas de logique métier : chaque tâche appelle une fonction de `app/services/` dans un processus isolé (`run_isolated`). Interface : http://localhost:8080 (admin / admin).

## `lot_watcher` : le déclencheur (chaque minute)

Deux tâches indépendantes :

- **`detecter_et_declencher`** : repère les lots nouveaux ou dont le `labels.csv` a changé, et lance `fish_mlops_pipeline` pour chacun ;
- **`declencher_entrainements`** : transmet à `train_models` les entraînements demandés (table `train_requests`), depuis le site ou par la pipeline d'un lot.

Un lot n'est marqué « pris en charge » qu'une fois le déclenchement réussi : en cas d'échec, il est retenté la minute suivante.

## `fish_mlops_pipeline` : la pipeline d'un lot

```
reception_images ─┬─► stockage_caracteristiques_sqlite ─┬─► comparaison_semantique ─► demande_annotations_prof
                  │                                     └─► inference_production (champion actuel)
                  │                                            ─► evidently_drift ─┬─► publication_grafana
                  │                                                                └─► alerte_drift
                  ├─► evaluation_performance_reelle
                  └─► demande_entrainement ┄┄► DAG train_models (en parallèle, voir plus bas)
```

| Tâche | Fonction appelée |
|---|---|
| `reception_images` | `ingestion.ingest_lot` |
| `stockage_caracteristiques_sqlite` | `features.extract_lot_features` |
| `comparaison_semantique` | `similarity.semantic_comparison` |
| `demande_annotations_prof` | `annotation_plan.sync_annotation_requests` |
| `evaluation_performance_reelle` | `real_performance.evaluate_lot` : prédictions passées comparées aux annotations reçues |
| `demande_entrainement` | `train_requests.request_lot_training` : dépose une demande, n'entraîne pas |
| `inference_production` | `inference.predict_lot` |
| `evidently_drift`, `alerte_drift` | `drift.detect_drift`, `drift.raise_drift_alert` |

Points importants :

- **L'entraînement ne bloque pas les lots** : la pipeline dépose une demande dans `train_requests` et continue avec le champion en place. Un run dure quelques minutes ; le lot suivant n'attend jamais la fin d'un entraînement de plusieurs heures.
- Une demande non forcée qui attend déjà son tour couvre aussi les lots suivants (pas de file d'entraînements en double) : `prepare_training` regarde toutes les annotations au moment où l'entraînement démarre.
- Un seul run de lot à la fois (`max_active_runs=1`) : SQLite et le CPU sont partagés.
- **Bouton « Débloquer »** (en-tête du site, visible quand la pipeline est « bloquée ») : `POST /pipeline/unblock` (`app/services/unblock.py`) passe en « failed », via l'API REST d'Airflow, les tâches figées signalées par l'état de santé (watcher, entraînement d'un CNN) ; Airflow tue alors le processus et la pipeline reprend, les autres CNN continuent. Un signe de vie sans tâche en cours est simplement effacé. L'API REST accepte pour cela l'authentification par mot de passe (`AIRFLOW__API__AUTH_BACKENDS`, identifiants `AIRFLOW_ADMIN_USER` / `AIRFLOW_ADMIN_PASSWORD`).
- **Durée maximale par tâche** : 5 min pour le watcher, 30 min pour une étape, 3 h pour un entraînement. Une tâche figée est tuée (avec son processus isolé) et la pipeline reprend.
- **En local**, `scripts/run_local.sh` utilise LocalExecutor si un PostgreSQL répond sur localhost (`brew services start postgresql@14`) : lots et entraînement tournent en parallèle. Sans PostgreSQL, il retombe sur l'exécuteur séquentiel (SQLite) : une tâche à la fois, et un lot déposé pendant un entraînement n'est traité qu'à la fin de celui-ci. Sous Docker, LocalExecutor.

Lancement manuel (conf du run) :

```
{"lot": "lot2"}                                                           pipeline normale
{"lot": "lot0", "force_retrain": true, "architectures": ["cnn5_oeil_dents"]}   réentraîner un seul CNN
```

## `train_models` : l'entraînement

Déclenché par `lot_watcher` à partir de `train_requests`. Il fait : préparer → entraîner les CNN demandés → choisir le champion → reprédire le lot déclencheur si le champion a changé. Pas de réception ni de drift. Deux origines :

- **page Modèles du site** : entraînement **forcé** (même si les annotations n'ont pas changé) ;
- **pipeline d'un lot** (`conf = {"lot": "lot2", "force": false}`) : entraînement seulement si les données annotées ont changé, sinon les tâches `train_*` sont « skipped ».

Les CNN demandés sont entraînés **du meilleur au moins bon** (F1 de validation de leur dernière version, `training.training_order` ; jamais entraînés en dernier) : `ordre_entrainement` crée au lancement une tâche `train_cnn` par CNN dans cet ordre, affichée « 1. cnn4_inception », « 2. cnn5_oeil_dents »… dans Airflow. Un entraînement à la fois (`max_active_runs=1`), `TRAIN_PARALLELISM` CNN en parallèle (4 par défaut, 1 en local : strictement l'un après l'autre). Si un CNN échoue, les autres restent candidats (`ALL_DONE`). Le statut de la demande est mis à jour à chaque étape pour le suivi en direct sur le site.
