.PHONY: up up-cpu down logs logs-api test dashboard trigger venv venv-cpu gpu tunnels tunnels-stop tunnels-urls

# Le GPU est un override : docker-compose.yml démarre partout, et docker-compose.gpu.yml
# n'est ajouté que si le runtime nvidia est présent (détection dans scripts/up.sh).
# Sans make (Windows) : bash scripts/up.sh [--cpu]

up:            ## Construit et lance toute la stack (GPU détecté automatiquement)
	bash scripts/up.sh

up-cpu:        ## Idem, mais sans jamais réclamer de GPU
	bash scripts/up.sh --cpu

down:
	docker compose down

logs:
	docker compose logs -f airflow-scheduler

logs-api:      ## Journal de l'API (également lisible dans Grafana, section « Journal de l'API »)
	docker compose logs -f api

venv:          ## Environnement local de dev/test (Python 3.11 + torch CUDA 12.8)
	uv venv -p 3.11 .venv
	uv pip install -p .venv/bin/python torch==2.8.0 torchvision==0.23.0 --index-url https://download.pytorch.org/whl/cu128
	uv pip install -p .venv/bin/python -r requirements.txt -r requirements-dev.txt

venv-cpu:      ## Variante sans GPU (machine sans carte NVIDIA)
	uv venv -p 3.11 .venv
	uv pip install -p .venv/bin/python torch==2.8.0 torchvision==0.23.0 --index-url https://download.pytorch.org/whl/cpu
	uv pip install -p .venv/bin/python -r requirements.txt -r requirements-dev.txt

gpu:           ## Vérifie que le scheduler Airflow voit bien le GPU
	docker compose exec airflow-scheduler python -c "from app.core.device import describe; print(describe())"

tunnels:       ## Expose les 5 interfaces sur Internet (URL PUBLIQUES, voir scripts/tunnels.sh)
	bash scripts/tunnels.sh

tunnels-stop:  ## Coupe les tunnels
	bash scripts/tunnels.sh --stop

tunnels-urls:  ## Réaffiche les URL en cours
	@cat .run/tunnels/urls.txt 2>/dev/null || echo "aucun tunnel actif (make tunnels)"

test:
	.venv/bin/python -m pytest -q

dashboard:     ## Régénère le dashboard Grafana
	python3 grafana/build_dashboard.py

trigger:       ## Relance manuellement la pipeline : make trigger LOT=lot2
	docker compose exec airflow-scheduler airflow dags trigger fish_mlops_pipeline --conf '{"lot": "$(LOT)"}'
