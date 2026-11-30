.PHONY: up down logs test dashboard trigger venv

up:            ## Construit et lance toute la stack
	@test -f .env || cp .env.example .env
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f airflow-scheduler

venv:          ## Environnement local de dev/test (Python 3.11 + torch CPU)
	uv venv -p 3.11 .venv
	uv pip install -p .venv/bin/python torch==2.5.1 torchvision==0.20.1 -r requirements.txt -r requirements-dev.txt

test:
	.venv/bin/python -m pytest -q

dashboard:     ## Régénère le dashboard Grafana
	python3 grafana/build_dashboard.py

trigger:       ## Relance manuellement la pipeline : make trigger LOT=lot2
	docker compose exec airflow-scheduler airflow dags trigger fish_mlops_pipeline --conf '{"lot": "$(LOT)"}'
