# Projet docpipe — mise en situation (groupe de 6)

Pipeline sur images de pages (`course-v1`, 12 classes FR/EN) : classification, tableau (bbox + cellules), KIE, estimation de qualité QUEST, SQLite + dashboard. Évaluation avec `tools/score.py` (fourni, ne pas modifier).

Avant toute modification de code, charger le skill `project-conventions`, puis le skill de la tâche concernée :

| Tâche | Skill |
|---|---|
| OCR, lecture des données, pipeline | `ocr` |
| Classification (F1 macro) | `document-classification` |
| Détection de tableau (IoU, F1 présence) | `table-detection` |
| Structure + contenu (GriTS-Con) | `table-structure` |
| Champs clés (P/R/F1) | `kie-extraction` |
| Estimation de qualité | `quest-quality-estimation` |
| SQLite + tableau de bord | `sqlite-dashboard` |
| Score + analyse d'erreurs | `evaluate-and-analyze` |

Règles clés : ne pas casser `src/docpipe/schemas.py` ; toujours renvoyer une confiance ; OCR via le cache ; ne pas régler sur la validation ni le test ; `pytest -q` et un run sur 5 pages avant de déclarer une tâche terminée.
