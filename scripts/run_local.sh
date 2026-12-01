#!/usr/bin/env bash
# Lance la stack sans Docker : MLflow, Airflow (webserver + scheduler), API FastAPI, front Vite.
# Prérequis : .venv (make venv) et .venv-airflow (cf. README), npm.
# Arrêt : scripts/stop_local.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

# macOS : setproctitle >= 1.3.3 appelle LaunchServices pour renommer le processus et peut se bloquer
# indéfiniment dans les tâches Airflow (watcher figé → plus aucun lot détecté). On impose 1.3.2.
if ! .venv-airflow/bin/python -c "import importlib.metadata as m, sys; sys.exit(m.version('setproctitle') != '1.3.2')" 2>/dev/null; then
  echo "setproctitle : installation de la 1.3.2 (blocage macOS des versions suivantes)"
  uv pip install --python .venv-airflow/bin/python "setproctitle==1.3.2" >/dev/null
fi

API_PORT="${API_PORT:-8001}"
AIRFLOW_PORT="${AIRFLOW_PORT:-8080}"
MLFLOW_PORT="${MLFLOW_PORT:-5001}"
FRONT_PORT="${FRONT_PORT:-8088}"

[ -f .env ] && { set -a; . ./.env; set +a; }
export PROJECT_ROOT="$ROOT" PYTHONPATH="$ROOT"
# macOS : setproctitle (renommage des processus par Airflow) peut bloquer une tâche indéfiniment dans
# LaunchServices, même en 1.3.2. On le remplace par un module sans effet (scripts/airflow_shims).
[ "$(uname)" = "Darwin" ] && export PYTHONPATH="$ROOT/scripts/airflow_shims:$PYTHONPATH"
export AIRFLOW_HOME="$ROOT/.airflow"
export AIRFLOW__CORE__DAGS_FOLDER="$ROOT/airflow/dags"
export AIRFLOW__CORE__LOAD_EXAMPLES=False
export AIRFLOW__CORE__DAGS_ARE_PAUSED_AT_CREATION=False
export AIRFLOW__SCHEDULER__MIN_FILE_PROCESS_INTERVAL=30
# API REST avec identifiants : le bouton « Débloquer » du site passe par elle.
export AIRFLOW__API__AUTH_BACKENDS="airflow.api.auth.backend.basic_auth,airflow.api.auth.backend.session"
export AIRFLOW_API_URL="http://127.0.0.1:${AIRFLOW_PORT:-8080}/api/v1"
export AIRFLOW__WEBSERVER__SECRET_KEY="${AIRFLOW_SECRET_KEY:-change-me-leviathan}"
export MLFLOW_TRACKING_URI="http://127.0.0.1:${MLFLOW_PORT}"
# macOS : évite les plantages de fork (Objective-C / proxy système) dans les tâches Airflow
export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES no_proxy='*'
export TORCH_THREADS="${LOCAL_TORCH_THREADS:-6}"
export TRAIN_PARALLELISM="${LOCAL_TRAIN_PARALLELISM:-1}"  # un CNN à la fois, le reste du CPU pour les lots

AF="$ROOT/.venv-airflow/bin"
export PATH="$AF:$PATH"  # le scheduler lance chaque tâche via la commande `airflow`
mkdir -p logs/local .run storage/mlflow

# Exécuteur : avec SQLite, Airflow n'exécute qu'une tâche à la fois (SequentialExecutor) et un
# entraînement de plusieurs heures bloque alors le watcher et la pipeline des nouveaux lots.
# Si un PostgreSQL local répond (brew services start postgresql@14), on passe en LocalExecutor :
# lots et entraînements tournent en parallèle. Forcer SQLite : LOCAL_AIRFLOW_DB=sqlite.
AIRFLOW_PG_DB="${LOCAL_AIRFLOW_PG_DB:-airflow_leviathan}"
if [ "${LOCAL_AIRFLOW_DB:-auto}" != "sqlite" ] && command -v pg_isready >/dev/null && pg_isready -q -h localhost; then
  if ! "$AF/python" -c "import psycopg2" 2>/dev/null; then
    echo "psycopg2 : installation dans .venv-airflow (métadonnées Airflow sur PostgreSQL)"
    uv pip install --python "$AF/python" psycopg2-binary >/dev/null
  fi
  psql -h localhost -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='$AIRFLOW_PG_DB'" | grep -q 1 \
    || createdb -h localhost "$AIRFLOW_PG_DB"
  export AIRFLOW__CORE__EXECUTOR=LocalExecutor
  # macOS : les workers de LocalExecutor doivent être créés par fork (cf. scripts/airflow_scheduler.py).
  export AIRFLOW__CORE__MP_START_METHOD=fork
  # … mais chaque tâche dans un Python neuf : forkée depuis un worker « daemon », elle ne pourrait pas
  # lancer le sous-processus de run_isolated (« daemonic processes are not allowed to have children »).
  export AIRFLOW__CORE__EXECUTE_TASKS_NEW_PYTHON_INTERPRETER=True
  SCHEDULER_CMD=("$AF/python" "$ROOT/scripts/airflow_scheduler.py")
  export AIRFLOW__CORE__PARALLELISM="${LOCAL_AIRFLOW_PARALLELISM:-6}"
  export AIRFLOW__DATABASE__SQL_ALCHEMY_CONN="postgresql+psycopg2://${USER}@localhost:5432/${AIRFLOW_PG_DB}"
  echo "Airflow : LocalExecutor (PostgreSQL $AIRFLOW_PG_DB) — les lots ne sont pas bloqués par les entraînements"
else
  SCHEDULER_CMD=("$AF/airflow" scheduler)
  echo "Airflow : SequentialExecutor (SQLite) — une tâche à la fois, un entraînement retient les nouveaux lots"
fi

start() { # nom, commande...
  local name="$1"; shift
  if [ -f ".run/$name.pid" ] && kill -0 "$(cat ".run/$name.pid")" 2>/dev/null; then
    echo "  $name déjà lancé (pid $(cat ".run/$name.pid"))"; return
  fi
  nohup "$@" > "logs/local/$name.log" 2>&1 &
  echo $! > ".run/$name.pid"
  echo "  $name lancé (pid $!, log logs/local/$name.log)"
}

echo "Initialisation…"
"$AF/airflow" db migrate > logs/local/init.log 2>&1
"$AF/airflow" users create --role Admin --username "${AIRFLOW_ADMIN_USER:-admin}" \
  --password "${AIRFLOW_ADMIN_PASSWORD:-admin}" --firstname Admin --lastname MLOps \
  --email admin@example.org >> logs/local/init.log 2>&1 || true
"$AF/python" -c "from app.core.database import init_db; init_db()"

echo "Démarrage…"
start mlflow "$AF/python" "$ROOT/scripts/mlflow_local.py" "$MLFLOW_PORT" "$ROOT/storage/mlflow"
start airflow-webserver "$AF/airflow" webserver --port "$AIRFLOW_PORT"
start airflow-scheduler "${SCHEDULER_CMD[@]}"
start api "$ROOT/.venv/bin/uvicorn" app.api.main:app --host 127.0.0.1 --port "$API_PORT"
(cd frontend && [ -d node_modules ] || npm install --no-audit --no-fund --silent)
start frontend bash -c "cd '$ROOT/frontend' && API_TARGET=http://127.0.0.1:$API_PORT exec npx vite --port $FRONT_PORT --host 127.0.0.1 --strictPort"

cat <<MSG

Airflow : http://localhost:$AIRFLOW_PORT   (admin / admin)
MLflow  : http://localhost:$MLFLOW_PORT
API     : http://localhost:$API_PORT/docs
Front   : http://localhost:$FRONT_PORT
MSG
