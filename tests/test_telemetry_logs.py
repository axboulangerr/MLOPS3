"""Journal de l'API (OpenTelemetry → table api_logs → section Grafana / route GET /logs)."""
from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient

from app.core.database import get_conn


@pytest.fixture
def client(env):
    from app.api.main import app

    with TestClient(app) as c:
        yield c


def _rows():
    from app.core.telemetry import force_flush

    force_flush()
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM api_logs ORDER BY id")]


def test_requete_http_journalisee(client):
    client.get("/alerts")
    access = [r for r in _rows() if r["http_route"] == "/alerts"]
    assert access, "la requête doit laisser une ligne dans api_logs"
    r = access[-1]
    assert r["http_method"] == "GET" and r["http_status"] == 200
    assert r["severity"] == "INFO" and r["severity_number"] == 9
    assert r["duration_ms"] is not None and r["service"]


def test_route_absente_journalisee_en_avertissement(client):
    client.get("/drift/999999/report")
    r = [x for x in _rows() if x["http_status"] == 404][-1]
    assert r["severity"] == "WARNING" and r["severity_number"] == 13
    # Route sous forme de gabarit : les statistiques par route restent regroupées.
    assert r["http_route"] == "/drift/{report_id}/report"


def test_health_non_journalise(client):
    client.get("/health")
    assert not [r for r in _rows() if r["http_route"] == "/health"]


def test_log_metier_et_attributs(client):
    logging.getLogger("app.services.demo").warning("lot bloqué", extra={"lot": "lot42"})
    r = [x for x in _rows() if x["logger"] == "app.services.demo"][-1]
    assert r["body"] == "lot bloqué" and r["severity"] == "WARNING"
    assert '"lot": "lot42"' in (r["attributes"] or "")


def test_endpoint_logs_et_filtres(client):
    client.get("/alerts")
    logging.getLogger("app.services.demo").error("échec de l'entraînement")

    from app.core.telemetry import force_flush

    force_flush()
    assert client.get("/logs").status_code == 200
    erreurs = client.get("/logs", params={"level": "ERROR"}).json()
    assert erreurs and all(r["severity_number"] >= 17 for r in erreurs)
    assert client.get("/logs", params={"q": "entraînement"}).json()
    assert all(r["http_route"] == "/alerts"
               for r in client.get("/logs", params={"route": "/alerts"}).json())
