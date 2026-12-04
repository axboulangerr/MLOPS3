# docker/otel : OpenTelemetry

Le code émet sa télémétrie avec `app/core/telemetry.py`. Deux destinations, indépendantes :

| Destination | Quand | Ce qui y va | Où le voir |
|---|---|---|---|
| Base SQLite (`telemetry_spans`, `telemetry_logs`) | toujours (`TELEMETRY_STORE=0` pour couper) | traces et logs `app.*` | page **Logs** du site, avec ou sans Docker |
| Collecteur OTLP (`otel-collector`) | si `OTEL_EXPORTER_OTLP_ENDPOINT` est défini (Docker Compose le fait) | traces, métriques, métriques natives d'Airflow | Jaeger, Prometheus, Grafana |

## Ce qui est produit

- **Traces** : une par étape de pipeline (`run_isolated`), avec le lot, le DAG, la tâche et le run Airflow ; une par requête de l'API (hors appels de suivi que le site répète, comme `/health`).
- **Logs** : ceux des modules `app.*`, avec la trace et le span en cours, et le lot. Sur macOS, les étapes tournent dans un Python neuf : le contexte de trace lui est transmis, ses logs restent rattachés.
- **Métriques** (collecteur seulement) : `leviathan_pipeline_step_duration`, `leviathan_pipeline_step_runs` (par étape et statut), `leviathan_predictions` et `leviathan_prediction_confidence` (API ou lot), `leviathan_drift_reports` (par statut), `leviathan_drift_share`. Airflow envoie aussi les siennes (préfixe `airflow`).

## Fichiers

| Fichier | Rôle |
|---|---|
| `otel-collector.yml` | Reçoit l'OTLP (4317 gRPC, 4318 HTTP), envoie les traces à Jaeger, expose les métriques sur 8889 |
| `prometheus.yml` | Prometheus lit les métriques du collecteur |

Grafana a deux sources en plus, provisionnées par `grafana/provisioning/datasources/otel.yml` : Prometheus et Jaeger.

| Service | Adresse |
|---|---|
| Jaeger | http://localhost:16686 |
| Prometheus | http://localhost:9090 |

## Sans Docker

`scripts/run_local.sh` ne lance pas de collecteur : la page Logs fonctionne quand même (stockage SQLite). Pour envoyer aussi au collecteur, définir `OTEL_EXPORTER_OTLP_ENDPOINT` (ex. `http://localhost:4318`) avant de lancer le script.
