# airflow : l'orchestration

Trois DAG dans `dags/`. Ils ne contiennent pas de logique métier : chaque tâche appelle une fonction de `app/services/` dans un processus isolé (`run_isolated`). Interface : http://localhost:8080 (admin / admin).

## `lot_watcher` : le déclencheur (chaque minute)

Deux tâches indépendantes :

- **`detecter_et_declencher`** : repère les lots nouveaux ou dont le `labels.csv` a changé, et lance `fish_mlops_pipeline` pour chacun ;
- **`declencher_entrainements`** : transmet à `train_models` les entraînements demandés depuis le site (table `train_requests`).

Un lot n'est marqué « pris en charge » qu'une fois le déclenchement réussi : en cas d'échec, il est retenté la minute suivante.

## `fish_mlops_pipeline` : la pipeline d'un lot

```
reception_images ─┬─► stockage_caracteristiques_sqlite ─► comparaison_semantique ─► demande_annotations_prof
                  │
                  └─► preparer_entrainement ─► train_cnn1_vgg … train_cnn5_oeil_dents
                                                  └─► enregistrement_modeles_sqlite ─► choix_meilleur_modele
                                                         ─► inference_production ─► evidently_drift ─┬─► publication_grafana
                                                                                                   └─► alerte_drift
```

| Tâche | Fonction appelée |
|---|---|
| `reception_images` | `ingestion.ingest_lot` |
| `stockage_caracteristiques_sqlite` | `features.extract_lot_features` |
| `comparaison_semantique` | `similarity.semantic_comparison` |
| `demande_annotations_prof` | `annotation_plan.sync_annotation_requests` |
| `evaluation_performance_reelle` | `real_performance.evaluate_lot` : prédictions passées comparées aux annotations reçues |
| `preparer_entrainement` | `training.prepare_training` : décide s'il faut réentraîner |
| `train_<cnn>` | `training.train_architecture` (une tâche par CNN candidat) |
| `choix_meilleur_modele` | `selection.select_best_model` |
| `inference_production` | `inference.predict_lot` |
| `evidently_drift`, `alerte_drift` | `drift.detect_drift`, `drift.raise_drift_alert` |

Points importants :

- **Pas de nouvelles annotations, pas d'entraînement** : les tâches `train_*` sont alors « skipped » et le champion en place prédit le lot.
- Si un CNN échoue, les autres restent candidats (`ALL_DONE` sur l'enregistrement).
- Un seul run à la fois (`max_active_runs=1`) : SQLite et le CPU sont partagés.
- **Durée maximale par tâche** : 5 min pour le watcher, 30 min pour une étape, 3 h pour un entraînement. Une tâche figée est tuée (avec son processus isolé) et la pipeline reprend.
- **En local** (exécuteur séquentiel, base SQLite), Airflow n'exécute qu'une tâche à la fois : pendant un entraînement, le watcher attend. Un lot déposé à ce moment est détecté à la fin de l'entraînement. Sous Docker (LocalExecutor), les tâches tournent en parallèle.

Lancement manuel (conf du run) :

```
{"lot": "lot2"}                                                           pipeline normale
{"lot": "lot0", "force_retrain": true, "architectures": ["cnn5_oeil_dents"]}   réentraîner un seul CNN
```

## `train_models` : l'entraînement à la demande

Déclenché depuis la page Modèles du site (via `lot_watcher`). Il ne fait que : préparer → entraîner les CNN demandés → choisir le champion. Pas de réception, pas d'inférence, pas de drift. L'entraînement est **forcé** : il a lieu même si les annotations n'ont pas changé. Le statut de la demande est mis à jour à chaque étape pour le suivi en direct sur le site.
