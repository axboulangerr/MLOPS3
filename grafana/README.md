# grafana : le tableau de bord de surveillance

Grafana lit **directement la base SQLite** (`storage/mlops.db`) : la pipeline n'a rien à lui envoyer. La tâche `publication_grafana` du DAG vérifie seulement que les tables qu'il interroge sont à jour.

| Fichier | Rôle |
|---|---|
| `build_dashboard.py` | Génère le tableau de bord ; lancer `python grafana/build_dashboard.py` après modification |
| `dashboards/leviathan.json` | Le tableau de bord généré (ne pas modifier à la main) |
| `provisioning/datasources/sqlite.yml` | Déclare la base SQLite comme source de données |
| `provisioning/dashboards/dashboards.yml` | Charge automatiquement les tableaux de bord au démarrage |

Grafana est lancé par Docker Compose (http://localhost:3000). En local sans Docker, il n'est pas démarré : le site couvre l'essentiel (lots, drift, alertes).

## Section « Journal de l'API » (OpenTelemetry)

Tout ce qui se passe côté API y est lisible : chaque requête HTTP et chaque log applicatif.

La chaîne est celle d'OpenTelemetry — `logging` → `LoggerProvider` → `BatchLogRecordProcessor` →
exporteur — avec un exporteur maison qui écrit dans la table **`api_logs`** de `storage/mlops.db`
(`app/core/telemetry.py`). Grafana n'a donc pas de nouvelle source de données à configurer, et la
pipeline reste sur le même principe : *tout passe par SQLite*.

| Panneau | Contenu |
|---|---|
| Requêtes / 5xx / 4xx / latence moyenne / latence p95 / dernier log | état de l'API sur la fenêtre choisie |
| Trafic API par minute | requêtes empilées par classe de statut |
| Latence moyenne par minute | moyenne et maximum |
| Routes les plus appelées | appels, erreurs et latences par route (gabarit `/lots/{name}`) |
| Dernières erreurs de l'API | niveaux ERROR et au-delà, avec le `trace_id` |
| Journal de l'API — flux détaillé | les 500 derniers logs : date, niveau, route, statut, durée, message, attributs |

Quatre variables en haut du tableau de bord filtrent la section : **Fenêtre** (15 min → 7 jours),
**Niveau minimum**, **Route**, **Recherche** (texte libre dans le message).

Le `trace_id` relie les lignes d'une même requête : un log métier et la ligne d'accès qui l'a
déclenché portent la même valeur.

Réglages (`.env`) : `API_LOG_LEVEL`, `API_LOG_RETENTION_DAYS` (purge automatique, 7 jours par
défaut), `API_LOG_EXCLUDE_PATHS` (routes non tracées, `/health` et la doc par défaut). Si
`OTEL_EXPORTER_OTLP_ENDPOINT` est renseigné, les logs **et** les traces partent en plus vers un
collecteur OTLP (Loki, Tempo, SigNoz…) sans rien changer ici.

Les mêmes données sont lisibles en JSON : `GET /logs?level=ERROR&q=lot&route=/lots&limit=200`.
