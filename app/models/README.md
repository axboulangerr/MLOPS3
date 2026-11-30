# app/models : les réseaux de neurones

## Les CNN en compétition

Tous sont **écrits à la main et entraînés de zéro** (aucun poids pré-entraîné). Chacun reçoit une image et renvoie, pour chacun des 7 attributs, un score par classe.

| CNN | Fichier | Idée |
|---|---|---|
| `vgg` | `scratch.py` (`vgg_net`) | Convolutions 3×3 empilées puis pooling, comme VGG |
| `resnet` | `scratch.py` (`resnet_net`) | Blocs résiduels : chaque bloc ajoute son entrée à sa sortie, ce qui facilite l'apprentissage en profondeur |
| `mobile` | `scratch.py` (`mobile_net`) | Convolutions séparables (MobileNet) + attention par canal (SE) : peu de paramètres |
| `inception` | `scratch.py` (`inception_net`) | Branches parallèles 1×1, 3×3, 5×5 : regarde plusieurs échelles à la fois |
| `oeil_dents` | `eye_teeth.py` | Modèle de l'équipe : un tronc pour la plupart des attributs, plus deux petites branches dédiées à l'œil et aux dents |

Les quatre premiers suivent le même schéma (`cnn.py`, `MultiHeadClassifier`) : un **tronc** convolutif qui résume l'image en un vecteur, puis **une tête linéaire par attribut**.

Le modèle `oeil_dents` produit au contraire un seul vecteur de sorties ; `FlatLogitsClassifier` le découpe en un score par attribut pour qu'il se comporte comme les autres.

## Les fichiers

| Fichier | Rôle |
|---|---|
| `scratch.py` | Les 4 architectures maison et leurs briques (`conv_bn`, `ResidualBlock`, `InvertedResidual`, `InceptionBlock`) |
| `eye_teeth.py` | La classe `CNN` du notebook de l'équipe, intégrée telle quelle |
| `cnn.py` | `build_model(arch)` construit n'importe quel candidat ; `build_from_checkpoint` recharge une version entraînée ; `FeatureExtractor` |
| `describe.py` | Fait passer une image vide dans un modèle et relève la forme de chaque couche : c'est ce qui dessine le schéma de la page Modèles |

## L'extracteur de caractéristiques

`FeatureExtractor` est un **ResNet-18 pré-entraîné sur ImageNet, gelé**. Il ne sert pas à classer : il transforme chaque image en 512 nombres (un *embedding*). Deux images qui se ressemblent ont des embeddings proches. On s'en sert pour :

- comparer un nouveau lot aux lots déjà connus (`services/similarity.py`) ;
- décider combien d'images annoter (`services/annotation_plan.py`) ;
- détecter un drift (`services/drift.py`).

## Ce que contient un fichier de poids

`storage/models/<empreinte>/<cnn>_v<n>.pt` contient les poids, le nom de l'architecture, le nombre de canaux d'entrée (1 en niveaux de gris, 3 en couleur) et le prétraitement attendu. L'inférence relit ces informations : elle prépare toujours l'image exactement comme à l'entraînement.
