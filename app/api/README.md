# app/api : l'API utilisée par le site

Application FastAPI (`main.py`), lancée sur le port **8001** en local. Documentation interactive : http://localhost:8001/docs. Le front l'appelle via le préfixe `/api` (proxy de Vite).

L'API ne fait pas tourner la pipeline elle-même : elle **lit la base** et **dépose des demandes** (un lot, un entraînement) que les DAG Airflow traitent ensuite.

## Les routes

| Méthode et chemin | Fichier | Rôle |
|---|---|---|
| `GET /health` | `main.py` | État de l'API et champion actuel (affiché dans l'en-tête du site) |
| `GET /lots` | `routes/lots.py` | Liste des lots avec leur statut, leur drift et leurs images nouvelles |
| `POST /lots/upload` | `routes/lots.py` | Ajoute un lot depuis un zip (zone « Nouveau lot ») |
| `GET /lots/annotation-plan` | `routes/lots.py` | Plan d'annotation et budget |
| `GET /lots/similarity` | `routes/lots.py` | Matrice de similarité entre lots |
| `GET /lots/{lot}/images` | `routes/lots.py` | Images d'un lot |
| `POST /lots/{lot}/predict` | `routes/lots.py` | CSV des prédictions du champion pour le lot, au format `labels.csv` |
| `GET /images`, `/images/{id}`, `/images/{id}/file` | `routes/images.py` | Galerie : filtres, fiche d'une image, fichier image |
| `GET /images/{id}/attention?arch=…&attribute=…` | `routes/images.py` | Carte d'attention d'un CNN pour un attribut (image PNG + prédiction) |
| `GET /models`, `/models/architectures`, `/models/champion` | `routes/models.py` | Versions de chaque CNN, schéma des couches, champion |
| `POST /models/train`, `GET /models/train-requests` | `routes/models.py` | Lancer un entraînement et suivre sa progression |
| `GET /drift`, `/drift/{id}/report`, `/alerts`, `/events` | `routes/monitoring.py` | Analyses de drift (statut calibré), alertes, journal de la pipeline |
| `POST /alerts/{id}/acknowledge` | `routes/monitoring.py` | Marquer une alerte comme traitée |
| `GET /telemetry/logs`, `/telemetry/status` | `routes/telemetry.py` | Logs OpenTelemetry (page Logs) : filtres niveau, service, lot, texte, suivi par `after_id` |
| `GET /telemetry/traces`, `/telemetry/traces/{id}` | `routes/telemetry.py` | Traces OpenTelemetry gardées en base et leurs spans (non affichées par le site) |
| `GET /pipeline/health` | `routes/monitoring.py` | Santé de la pipeline : watcher, entraînements en cours, problèmes détectés |
| `GET /models/uncertainty` | `routes/models.py` | Intervalle de confiance à 95 % du F1 de la dernière version de chaque CNN |
| `GET /models/real-performance` | `routes/models.py` | Performance réelle de chaque modèle sur les lots annotés qu'il n'avait jamais vus |
| `GET /annotations/…`, `POST /annotations/{lot}` | `routes/annotations.py` | Enregistrer des annotations |
| `POST /predict` | `routes/predict.py` | Prédire une image envoyée |
| `GET /readmes` | `routes/docs.py` | Tous les README du projet, rendus en HTML (page README) |

## Conventions

- Les imports lourds (torch, services) sont faits **dans** les fonctions : l'API démarre vite.
- Une erreur métier devient un code HTTP clair : `409` pour un conflit (lot déjà présent, entraînement en cours), `422` pour une entrée invalide. Le message s'affiche tel quel dans le site.
- Les schémas de réponse partagés sont dans `app/schemas/api.py`.
