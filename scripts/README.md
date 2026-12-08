# scripts : lancer Léviathan sans Docker

| Script | Rôle |
|---|---|
| `up.sh` | Lance la stack Docker : ajoute l'override GPU si la machine en a un, sinon tout tourne sur CPU (équivalent de `make up`, pour les machines sans make) |
| `run_local.sh` | Lance toute la plateforme en local (macOS) |
| `stop_local.sh` | Arrête tout ce que `run_local.sh` a lancé |
| `mlflow_local.py` | Serveur MLflow en un seul processus |
| `benchmark_models.py` | Banc d'essai des architectures (validation croisée sur le train), hors pipeline |
| `tunnels.sh` | Expose les 5 interfaces sur Internet via Cloudflare Quick Tunnels (`make tunnels`) |

## `tunnels.sh`

Un Quick Tunnel par interface (front, Airflow, MLflow, Grafana, API), sans compte Cloudflare ni nom
de domaine. Le script récupère les URL attribuées, les écrit dans `.run/tunnels/urls.txt`, puis
renseigne `AIRFLOW_BASE_URL` et `GRAFANA_ROOT_URL` dans `.env` et redémarre ces deux services : sans
leur URL publique, leur page de connexion redirige vers `localhost`. Journaux dans `logs/tunnels/`,
PID dans `.run/tunnels/`.

**Les URL sont publiques et non protégées** (Airflow et Grafana en `admin`/`admin`, MLflow et l'API
sans authentification). Voir l'avertissement en tête du script. Couper avec `make tunnels-stop`.

## `run_local.sh`

Prérequis : `.venv` (API, tests) et `.venv-airflow` (Airflow), Node.js.

| Service | Adresse |
|---|---|
| Site | http://localhost:8088 |
| API | http://localhost:8001/docs |
| Airflow | http://localhost:8080 (admin / admin) |
| MLflow | http://localhost:5001 |

Chaque service tourne en arrière-plan : son numéro de processus est dans `.run/<service>.pid` et son journal dans `logs/local/<service>.log`. Relancer le script ne redémarre que les services arrêtés ; pour en redémarrer un, tuer son processus puis relancer le script.

## Contournements propres à macOS

Le script règle plusieurs problèmes rencontrés sur Mac :

- **MLflow** : le serveur habituel (gunicorn) plante ; `mlflow_local.py` le remplace par un serveur à un seul processus.
- **Tâches Airflow figées** : `setproctitle` à partir de la 1.3.3 peut bloquer indéfiniment ; le script impose la 1.3.2. Les étapes lourdes passent aussi par `run_isolated` (voir `app/core/README.md`).
- **Mise en veille** : un entraînement peut se figer si le Mac s'endort ; lancer les longs entraînements avec `caffeinate`.
- **Proxy** : `no_proxy` est réglé pour que les services se parlent en local.
