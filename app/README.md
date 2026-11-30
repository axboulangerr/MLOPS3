# app : le cœur Python de Léviathan

Tout le code métier vit ici. Il est utilisé par trois « clients » qui ne contiennent presque pas de logique :

- les **DAG Airflow** (`airflow/dags/`) appellent les fonctions de `services/` à chaque étape de la pipeline ;
- l'**API FastAPI** (`api/`) lit la base et expose les actions du site (prédire, déposer un lot, entraîner) ;
- les **tests** (`tests/`) appellent les mêmes fonctions sur des données temporaires.

## Organisation

| Dossier | Rôle |
|---|---|
| `core/` | Socle commun : configuration, base SQLite, liste des attributs et des CNN candidats, exécution isolée |
| `models/` | Les réseaux de neurones : les 4 CNN écrits à la main, le CNN « œil et dents » de l'équipe, l'extracteur de caractéristiques |
| `services/` | Une fonction par étape de la pipeline : réception, caractéristiques, comparaison, plan d'annotation, entraînement, choix du champion, inférence, drift |
| `api/` | L'API HTTP utilisée par le front (port 8001 en local) |
| `schemas/` | Les schémas Pydantic des réponses de l'API |
| `data/` | Les lots d'images déposés (`lot0/`, `lot1/`…), point d'entrée de toute la pipeline |

## Le trajet d'un lot

```
app/data/lotN/ déposé
   │  services/lots.py          le watcher Airflow repère le dossier (ou un labels.csv modifié)
   ▼
services/ingestion.py           images validées et copiées en base, labels.csv lu
   ├─► services/features.py     embeddings ResNet-18 (512 valeurs par image) stockés en base
   │      └─► services/similarity.py      images « nouvelles » par rapport aux lots connus
   │             └─► services/annotation_plan.py   combien d'images faire annoter (budget 500)
   └─► services/training.py     (ré)entraînement des CNN si les données annotées ont changé
          └─► services/selection.py       meilleur modèle = champion (MLflow)
                 └─► services/inference.py   prédiction du lot par le champion
                        └─► services/drift.py   Evidently : le lot ressemble-t-il aux données d'entraînement ?
```

Chaque flèche correspond à une tâche du DAG `fish_mlops_pipeline` (voir `airflow/README.md`).

## Où sont les données produites ?

Tout ce qui est généré va dans `storage/` (ignoré par git) :

- `storage/mlops.db` : la base SQLite métier, lue par l'API et par Grafana ;
- `storage/models/<empreinte>/<cnn>_v<n>.pt` : les poids entraînés, un fichier par version ;
- `storage/reports/` : les rapports HTML d'Evidently ;
- `storage/mlflow/` : le suivi des entraînements et le registre de modèles MLflow.
