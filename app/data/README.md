# app/data : les lots d'images

**C'est le point d'entrée de Léviathan.** Déposer un dossier ici lance toute la pipeline.

## Format d'un lot

```
app/data/
└── lot8/
    ├── fish_00000.png        images des poissons (png ou jpg, 260 × 160)
    ├── fish_00001.png
    ├── …
    └── labels.csv            les annotations (créé vide s'il n'est pas fourni)
```

`labels.csv` peut ne couvrir qu'une partie des images :

```
filename,scale_type,dorsal_type,wing_type,pelvic_type,tail_type,eye_type,has_teeth
fish_00000.png,0,1,1,0,0,1,1
fish_00001.png,,,,,,,            ← pas encore annotée
```

Un lot qui arrive sans `labels.csv` en reçoit un automatiquement : l'en-tête et une ligne vide par
image, prête à remplir (`ensure_labels_template`, `app/services/annotation.py`). Le fichier est écrit
avant que le lot ne devienne visible, donc la pipeline n'est pas relancée pour autant.

Une ligne dont les 7 colonnes sont vides n'est **pas** une annotation : elle est ignorée, et le lot
reste « non étiqueté » tant que rien n'est rempli — aucun entraînement n'est déclenché à tort. Une
ligne *partiellement* remplie est signalée comme une erreur, car c'est presque toujours un oubli.

Pour annoter : bouton **« Annoter »** sur la ligne du lot, page **Lots** du site. On remplit image par
image, ou on colle un tableau (le CSV du bouton « Prédire », ou des colonnes venant d'un tableur).

## Ce qui déclenche la pipeline

| Action | Effet |
|---|---|
| Nouveau dossier `lotN/` | Réception, comparaison aux lots connus, plan d'annotation, prédiction, drift. Pas d'entraînement : il n'y a pas de nouvelle annotation |
| `labels.csv` ajouté ou modifié | Même chose, plus le **réentraînement** des CNN et le choix du champion |

Le watcher Airflow vérifie le dossier chaque minute et attend que les fichiers ne bougent plus depuis 20 s (copie terminée).

Pour ajouter un lot sans toucher aux fichiers : zone **« Nouveau lot »** en bas de la sidebar du site, avec un zip.

## Fichiers écrits par la pipeline

`annotations_request.csv` apparaît dans un lot quand le plan d'annotation demande d'en annoter une partie : nombre d'images à annoter, priorité, images déjà annotées.

`lot0` est le lot de référence fourni annoté ; il ne compte pas dans le budget de 500 annotations.
