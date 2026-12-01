#!/usr/bin/env bash
# Arrête les services lancés par scripts/run_local.sh
cd "$(cd "$(dirname "$0")/.." && pwd)"
for f in .run/*.pid; do
  [ -f "$f" ] || continue
  pid=$(cat "$f"); name=$(basename "$f" .pid)
  if kill -0 "$pid" 2>/dev/null; then
    pkill -TERM -P "$pid" 2>/dev/null; kill "$pid" 2>/dev/null && echo "$name arrêté"
  fi
  rm -f "$f"
done
# Processus d'Airflow qui survivent parfois au scheduler (exécuteur LocalExecutor, workers, tâches) :
# relancé, le nouveau scheduler exécuterait alors certaines tâches en double (deux entraînements du même CNN).
for pat in "airflow executor -- LocalExecutor" "airflow worker -- LocalExecutor" "airflow scheduler -- DagFileProcessorManager"; do
  pkill -TERM -f "$pat" 2>/dev/null && echo "orphelins « $pat » arrêtés"
done
true
