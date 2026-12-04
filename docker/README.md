# docker : les images de la version Docker

`docker-compose.yml` (à la racine) lance toute la plateforme : `make up` ou `docker compose up -d --build`.

| Fichier | Image |
|---|---|
| `airflow.Dockerfile` | Airflow (webserver, scheduler, initialisation) avec PyTorch CPU et le code de `app/` |
| `api.Dockerfile` | L'API FastAPI (`requirements-api.txt`) |
| `../frontend/Dockerfile` | Le site, compilé puis servi par nginx |
| `otel/` | OpenTelemetry : configuration du collecteur et de Prometheus (cf. `otel/README.md`) |
| `certs/` | Certificats d'entreprise à ajouter si un proxy filtre le réseau (fichiers `.crt` ignorés par git) |

Le dépôt est monté dans les conteneurs : déposer un lot dans `app/data` sur la machine suffit à lancer la pipeline. Les données produites restent dans `storage/`.

Si la machine manque de place ou si Docker pose problème, le projet se lance aussi sans Docker : voir `scripts/README.md`.
