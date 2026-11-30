# grafana : le tableau de bord de surveillance

Grafana lit **directement la base SQLite** (`storage/mlops.db`) : la pipeline n'a rien à lui envoyer. La tâche `publication_grafana` du DAG vérifie seulement que les tables qu'il interroge sont à jour.

| Fichier | Rôle |
|---|---|
| `build_dashboard.py` | Génère le tableau de bord ; lancer `python grafana/build_dashboard.py` après modification |
| `dashboards/leviathan.json` | Le tableau de bord généré (ne pas modifier à la main) |
| `provisioning/datasources/sqlite.yml` | Déclare la base SQLite comme source de données |
| `provisioning/dashboards/dashboards.yml` | Charge automatiquement les tableaux de bord au démarrage |

Grafana est lancé par Docker Compose (http://localhost:3000). En local sans Docker, il n'est pas démarré : le site couvre l'essentiel (lots, drift, alertes).
