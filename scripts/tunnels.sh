#!/usr/bin/env bash
# Expose les 5 interfaces de Léviathan sur Internet via des Cloudflare Quick Tunnels.
#
#   bash scripts/tunnels.sh          # démarre les tunnels et affiche les URL
#   bash scripts/tunnels.sh --stop   # coupe tout
#
# ATTENTION : ces URL sont PUBLIQUES et sans protection ajoutée.
#   - Airflow et Grafana ne sont protégés que par leurs mots de passe (admin/admin par défaut) ;
#     Airflow exécute du code arbitraire par conception.
#   - MLflow et l'API n'ont AUCUNE authentification : tout visiteur a un accès complet.
# La seule protection réelle est que les noms d'hôtes sont aléatoires. Ne les partagez pas et
# coupez les tunnels dès que vous n'en avez plus besoin.
#
# Les URL changent à chaque démarrage (c'est le principe des Quick Tunnels, sans compte Cloudflare).
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN="$ROOT/.run/tunnels"
LOGS="$ROOT/logs/tunnels"
URLS="$ROOT/.run/tunnels/urls.txt"

CLOUDFLARED="${CLOUDFLARED:-cloudflared}"
command -v "$CLOUDFLARED" >/dev/null 2>&1 || CLOUDFLARED="/c/Program Files (x86)/cloudflared/cloudflared.exe"
command -v "$CLOUDFLARED" >/dev/null 2>&1 || { echo "cloudflared introuvable. Installer : winget install Cloudflare.cloudflared"; exit 1; }

# nom:port_hôte
SERVICES="front:8088 airflow:8080 mlflow:5001 grafana:${GRAFANA_PORT:-3001} api:8000"

stop_all() {
  local stopped=0
  for pidfile in "$RUN"/*.pid; do
    [ -e "$pidfile" ] || continue
    pid="$(cat "$pidfile")"
    if kill "$pid" 2>/dev/null; then
      echo "arrêt $(basename "$pidfile" .pid) (pid $pid)"
      stopped=$((stopped + 1))
    fi
    rm -f "$pidfile"
  done
  rm -f "$URLS"
  echo "$stopped tunnel(s) arrêté(s)."
}

if [ "${1:-}" = "--stop" ]; then
  stop_all
  exit 0
fi

mkdir -p "$RUN" "$LOGS"
stop_all >/dev/null 2>&1   # pas de doublons si le script est relancé
: > "$URLS"

echo "Démarrage des tunnels (les URL sont publiques — voir l'avertissement en tête de ce script)."
for svc in $SERVICES; do
  name="${svc%%:*}"
  port="${svc##*:}"
  log="$LOGS/$name.log"
  : > "$log"
  "$CLOUDFLARED" tunnel --no-autoupdate --url "http://localhost:$port" >"$log" 2>&1 &
  echo $! > "$RUN/$name.pid"
done

echo "Attente des URL attribuées par Cloudflare..."
for attempt in $(seq 1 40); do
  found=0
  for svc in $SERVICES; do
    name="${svc%%:*}"
    grep -ohE 'https://[a-z0-9-]+\.trycloudflare\.com' "$LOGS/$name.log" 2>/dev/null | head -1 \
      | sed "s|^|$name |" >> "$URLS.tmp"
  done
  found=$(sort -u "$URLS.tmp" 2>/dev/null | wc -l)
  if [ "$found" -ge 5 ]; then break; fi
  rm -f "$URLS.tmp"
  sleep 3
done
sort -u "$URLS.tmp" 2>/dev/null > "$URLS"; rm -f "$URLS.tmp"

url_of() { awk -v n="$1" '$1==n{print $2; exit}' "$URLS"; }

AIRFLOW_URL="$(url_of airflow)"
GRAFANA_URL="$(url_of grafana)"

# Airflow et Grafana doivent connaître leur URL publique (connexion, CSRF, redirections).
if [ -n "$AIRFLOW_URL" ] || [ -n "$GRAFANA_URL" ]; then
  cd "$ROOT" || exit 1
  touch .env
  grep -v -E '^(AIRFLOW_BASE_URL|GRAFANA_ROOT_URL)=' .env > .env.tmp && mv .env.tmp .env
  [ -n "$AIRFLOW_URL" ] && echo "AIRFLOW_BASE_URL=$AIRFLOW_URL" >> .env
  [ -n "$GRAFANA_URL" ] && echo "GRAFANA_ROOT_URL=$GRAFANA_URL/" >> .env
  echo "Reconfiguration d'Airflow et Grafana sur leurs URL publiques..."
  docker compose up -d airflow-webserver grafana >/dev/null 2>&1
fi

echo
printf '%-10s %s\n' "SERVICE" "URL PUBLIQUE"
printf '%-10s %s\n' "-------" "------------"
for svc in $SERVICES; do
  name="${svc%%:*}"
  printf '%-10s %s\n' "$name" "$(url_of "$name" || echo '(échec)')"
done
echo
echo "Identifiants : Airflow et Grafana en ${AIRFLOW_ADMIN_USER:-admin} / ${AIRFLOW_ADMIN_PASSWORD:-admin}."
echo "MLflow et l'API sont en accès libre."
echo "Journaux : $LOGS/   ·   Pour couper : bash scripts/tunnels.sh --stop"
