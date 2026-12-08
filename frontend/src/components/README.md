# frontend/src/components : les composants du site

## Pages (une par entrée de la sidebar)

| Fichier | Page |
|---|---|
| `LotsView.jsx` | Lots : budget d'annotation (`Budget`), tableau des lots, boutons Prédire (`PredictButton`) et Annoter |
| `LabelsEditor.jsx` | Édition du `labels.csv` d'un lot : une ligne par image, 7 listes déroulantes, ou collage d'un tableau (`parsePaste`) |
| `LotSimilarity.jsx` | Matrice de similarité entre lots, affichée sous le tableau des lots. Le survol d'une case met en avant sa ligne et sa colonne |
| `ImagesView.jsx` | Galerie d'images et fiche détaillée d'une image (annotations, prédiction, nouveauté) |
| `AttentionMaps.jsx` | Dans la fiche image : cartes d'attention des 5 CNN côte à côte pour l'attribut choisi, avec la prédiction de chacun (juste / faux) |
| `ModelsView.jsx` | Cartes des CNN (`CnnCard`) et sous-page d'un CNN (`CnnDetail`) avec le tableau des versions |
| `CompareView.jsx` | Page Performances : les CNN comparés en graphiques SVG, dont la **performance réelle** (validation contre lots jamais vus). Une couleur fixe par CNN (palette validée pour les daltoniens), toujours accompagnée du nom : la couleur n'est jamais le seul repère |
| `DriftView.jsx` | Statut de drift par lot, historique des analyses, alertes avec bouton « Marquer comme traitée » |
| `LogsView.jsx` | Journal de l'API (`GET /logs`, collecté par OpenTelemetry) : filtres niveau / route / recherche, compteurs, suivi en direct toutes les 5 s, attributs et `trace_id` dépliables |
| `ReadmeView.jsx` | Lecture des README du projet, avec sommaire |

## Sous-dossier `models/`

| Fichier | Rôle |
|---|---|
| `ArchitectureDiagram.jsx` | Schéma des couches d'un CNN en SVG. La hauteur d'une boîte suit la résolution de l'image à cette étape, son épaisseur le nombre de canaux. Les formes viennent de l'API (`/models/architectures`) |
| `Training.jsx` | Lancement d'un entraînement (`TrainPanel`, `TrainOneButton`), suivi en direct (`TrainStatus`, `useTraining`) et durée estimée |

## Éléments partagés

| Fichier | Rôle |
|---|---|
| `Sidebar.jsx` | Navigation, compteurs (lots à annoter, alertes), liens vers Airflow / MLflow / Grafana |
| `LotDrop.jsx` | Zone « Nouveau lot » : glisser ou choisir un zip, envoyé à `POST /lots/upload` |
| `ModelNotifications.jsx` | Notifications (nouveau modèle, nouveau champion, pipeline bloquée ou rétablie) : son, notification système, message dans le site ; cloche avec historique et réglages ; indicateur de santé de la pipeline |
| `Tooltip.jsx` | Infobulle des graphiques (`useTooltip`, `TipBody`), au survol comme au clavier |
| `useLoad.jsx` | `useLoad(fn)` charge une donnée de l'API (chargement, erreur, rechargement) ; `Status` affiche l'état |
| `icons.jsx` | Icônes SVG et logo Léviathan |

## Pour ajouter une page

1. Créer `MaPageView.jsx` ici.
2. L'ajouter à la liste `VIEWS` de `App.jsx` (identifiant, libellé, icône) : elle apparaît dans la sidebar et répond à `#identifiant`.
3. Ajouter les appels nécessaires dans `services/api.js`.
