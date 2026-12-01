# app/services : une étape de la pipeline par module

Chaque module correspond à une case du schéma Airflow. Les fonctions sont appelées par les DAG (via `run_isolated`), par l'API et par les tests.

## Arrivée des données

| Module | Étape | Ce qui se passe |
|---|---|---|
| `lots.py` | Détection | Calcule une empreinte par dossier `lotN/` (noms et tailles des images + contenu de `labels.csv`). Un lot nouveau ou modifié, stable depuis `LOT_STABLE_SECONDS`, est confié à la pipeline |
| `upload.py` | Dépôt depuis le site | Extrait un zip dans `app/data/lotN/` : seulement les images et `labels.csv`, à plat, après vérification. Le dossier est renommé d'un coup pour que le watcher ne voie jamais un lot à moitié copié |
| `ingestion.py` | Réception des images | Vérifie chaque image, la copie en base, lui attribue un split train/val stable (par hash), et lit `labels.csv` en validant chaque valeur |
| `preprocessing.py` | Prétraitement | Détoure le poisson, le recadre et le centre (utilisé par le CNN `oeil_dents`) |
| `dataset.py` | Chargement | Lit les images annotées en base pour l'entraînement ; calcule l'**empreinte des données annotées** qui décide s'il faut réentraîner |

## Comparaison et plan d'annotation

**`features.py`** passe chaque image dans le ResNet-18 gelé et stocke son embedding.

**`similarity.py`** compare le lot reçu aux images déjà connues. Une image est **« nouvelle »** si son plus proche voisin connu est plus loin que ne le sont 95 % des images connues entre elles (`NOVELTY_QUANTILE`). Le module calcule aussi la matrice de similarité entre lots affichée sur la page Lots.

**`annotation_plan.py`** répond à la question « combien d'images faire annoter dans chaque lot ? », sous un budget :

1. On ne choisit pas *quelles* images sont annotées, seulement *combien* : le module simule des tirages au hasard et cherche le plus petit nombre qui couvre 90 % des images nouvelles du lot (`COVERAGE_TARGET`).
2. Les lots sont servis du plus rentable au moins rentable (images nouvelles couvertes par image annotée). Un lot servi « couvre » ses voisins : deux lots semblables ne sont pas annotés deux fois.
3. Le résultat est écrit en base et dans `app/data/lotN/annotations_request.csv`.

| Variable | Défaut | Rôle |
|---|---|---|
| `ANNOTATION_BUDGET` | 500 | Images annotables en tout |
| `ANNOTATION_FREE_LOTS` | `lot0` | Lots fournis annotés, hors budget |
| `EXPECTED_LOTS` | 20 | Nombre de lots attendus au total |
| `NOVELTY_MIN_SHARE` | 0.25 | Part minimale d'images nouvelles pour mériter une annotation |
| `COVERAGE_TARGET` | 0.9 | Part des images nouvelles à couvrir |
| `MIN_IMAGES_PER_LOT` | 5 | Plus petite demande pour un lot |

`annotation.py` enregistre des annotations envoyées par l'API dans le `labels.csv` du lot.

## Entraînement et choix du champion

**`training.py`**
- `prepare_training` : réentraîne **seulement si l'empreinte des données annotées a changé** (ou si l'entraînement est forcé). Un lot sans `labels.csv` ne déclenche donc aucun entraînement ;
- `train_architecture` : entraîne un CNN, l'évalue sur la validation, enregistre une **nouvelle version** (`v1`, `v2`…) en base, ses poids dans `storage/models/` et le run dans MLflow.

**`selection.py`** compare les CNN du run au champion en place, **réévalué sur la validation actuelle** (elle grandit avec les lots). Le meilleur candidat ne devient champion que si l'écart est **significatif** : il doit battre le champion dans au moins 95 % des rééchantillonnages appariés de la validation (`CHAMPION_CONFIDENCE`). Sur ~50 images, un demi-point d'écart n'est souvent que du bruit. Le champion est enregistré en base et avec l'alias `champion` dans le registre MLflow.

**`evaluation.py`** évalue un modèle image par image sur la validation actuelle : **intervalle de confiance à 95 %** du F1 (bootstrap vectorisé, 2 000 rééchantillonnages) et **comparaison appariée** de deux modèles, utilisée par `selection.py`.

**`real_performance.py`** mesure la **performance réelle** : quand les annotations d'un lot arrivent, les prédictions des modèles qui n'avaient jamais vu ce lot (absent de leur `train_lots`) sont comparées à la vérité. Si les prédictions stockées manquent (champion de l'époque), elles sont recalculées avec ses poids. Résultat dans `real_performance`, comparé au F1 de validation dans la page Performances.

**`health.py`** surveille la **santé de la pipeline** à partir des signes de vie de la table `heartbeats` : le watcher en laisse un à chaque passage, chaque entraînement à chaque époque. Watcher silencieux depuis 10 min → bloqué (sauf pendant un entraînement vivant : en local, Airflow n'exécute qu'une tâche à la fois, le watcher est alors « en pause ») ; entraînement sans nouvelle époque → bloqué ; deux fois plus long que d'habitude → anormalement long.

**`attention.py`** produit les **cartes d'attention** de la fiche image : pour un CNN (dernière version) et un attribut, la zone de l'image qui a décidé de la prédiction. Méthode HiResCAM (variante exacte de Grad-CAM) sur la dernière couche convolutive qui a encore une résolution ; pour oeil_dents, l'œil et les dents utilisent leur branche dédiée. Calcul à la demande (0,1 à 1 s), modèles et cartes gardés en mémoire.

**`train_requests.py`** gère les entraînements lancés depuis la page Modèles : un CNN précis ou tous, un seul à la fois.

## Production et surveillance

**`inference.py`** prédit chaque image d'un lot avec le champion (étape de la pipeline) et produit le CSV du bouton « Prédire », au même format que `labels.csv` (`filename` + une colonne par attribut) ; le modèle utilisé figure dans le nom du fichier.

**`drift.py`** compare le lot reçu aux images ayant servi à l'entraînement, sur 21 colonnes : statistiques d'image (luminosité, contraste, part d'encre, contours), 10 composantes principales des embeddings, classes prédites par le champion. Evidently produit le rapport HTML ; la décision est **calibrée sur les données** :

1. **Correction pour le nombre de tests** : chaque colonne est testée au risque 5 % ÷ 21. Sans cette correction, 21 tests à 5 % signalent en moyenne une colonne par lot, même sans aucun changement.
2. **Écart dû au hasard** : on tire 200 pseudo-lots de même taille *dans la référence* (donc sans drift) et on relève la part de colonnes signalées. Son 95e centile est la marge du hasard.
3. **Statut** :
   - **stable** : écart dans la marge du hasard ;
   - **à surveiller** : écart réel mais limité (moins de 20 % des colonnes) — pas d'alerte ;
   - **drift** : au moins 20 % des colonnes en écart, **ou** confiance du champion nettement plus basse que sur ses images de validation.

La confiance du lot est comparée à celle des images de **validation**, jamais vues à l'entraînement : sur ses images d'entraînement, le champion est presque toujours certain, et la comparaison signalait une baisse partout.

Seul le statut **drift** crée une **alerte** et relance le plan d'annotation : c'est la boucle « Alerte drift → annotation → réception » du schéma. Une alerte peut être marquée comme traitée depuis la page Drift.

| Variable | Défaut | Rôle |
|---|---|---|
| `DRIFT_ALPHA` | 0.05 | Risque de fausse alerte par lot, réparti sur les colonnes |
| `DRIFT_SHARE_THRESHOLD` | 0.2 | Part de colonnes en écart à partir de laquelle on parle de drift |
| `DRIFT_NULL_DRAWS` | 200 | Pseudo-lots tirés pour estimer la marge du hasard |
