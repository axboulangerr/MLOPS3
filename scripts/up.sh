#!/usr/bin/env bash
# Lance toute la stack, sur n'importe quelle machine.
#
#   bash scripts/up.sh         # GPU si la machine en a un, CPU sinon
#   bash scripts/up.sh --cpu   # force le CPU même sur une machine équipée
#
# docker-compose.yml ne réclame aucun GPU : il démarre partout. L'override
# docker-compose.gpu.yml n'est ajouté que si le runtime nvidia est présent
# (NVIDIA Container Toolkit installé). Sans GPU, TORCH_DEVICE=auto retombe sur le CPU.
#
# Équivalent de `make up` / `make up-cpu`, pour les machines sans make (Windows).
set -euo pipefail
cd "$(dirname "$0")/.."

[ -f .env ] || { cp .env.example .env; echo ".env créé depuis .env.example"; }

files=(-f docker-compose.yml)
if [ "${1:-}" = "--cpu" ]; then
    shift   # les arguments restants vont à docker compose
    echo "→ CPU forcé (--cpu)"
elif docker info --format '{{json .Runtimes}}' 2>/dev/null | grep -qi nvidia; then
    files+=(-f docker-compose.gpu.yml)
    echo "→ runtime nvidia détecté : le scheduler Airflow aura le GPU"
else
    echo "→ pas de runtime nvidia : toute la stack tourne sur CPU"
fi

docker compose "${files[@]}" up -d --build "$@"

cat <<'EOF'

Interfaces :
  site      http://localhost:8088
  API       http://localhost:8000/docs
  Grafana   http://localhost:3000   (admin/admin, port réglé par GRAFANA_PORT)
  Airflow   http://localhost:8080   (admin/admin)
  MLflow    http://localhost:5001
EOF
