"""OpenTelemetry : traces et logs en SQLite (page Logs), métriques OTLP, inactif quand on le coupe."""
from __future__ import annotations

import logging

import pytest

from app.core import process, telemetry


@pytest.fixture
def fresh(monkeypatch):
    monkeypatch.setattr(telemetry, "_state", {"ready": False, "enabled": False, "providers": [], "instruments": {}})
    monkeypatch.setattr(telemetry, "_store", telemetry._Store())
    monkeypatch.setenv("TORCH_ISOLATE", "0")
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    monkeypatch.delenv("OTEL_SDK_DISABLED", raising=False)
    yield
    handler = telemetry._state.get("log_handler")
    if handler:
        logging.getLogger("app").removeHandler(handler)


@pytest.fixture
def stored(env, fresh, monkeypatch):
    """Stockage local actif dans la base de test."""
    monkeypatch.setenv("TELEMETRY_STORE", "1")
    assert telemetry.setup("test") is True
    return env


def test_inactif_quand_coupe(fresh, monkeypatch):
    monkeypatch.setenv("TELEMETRY_STORE", "0")
    assert telemetry.setup() is False
    # Les appels restent sans effet et ne lèvent rien.
    assert process.run_isolated("os.path:join", "lot1", "x") == "lot1/x"
    telemetry.record_predictions("api", "cnn1_vgg", 1, [0.9])
    telemetry.record_result("app.services.drift:detect_drift", {"status": "drift", "drift_share": 0.4})


def test_otel_sdk_disabled_coupe_tout(fresh, monkeypatch):
    monkeypatch.setenv("TELEMETRY_STORE", "1")
    monkeypatch.setenv("OTEL_SDK_DISABLED", "true")
    assert telemetry.setup() is False


def test_etape_tracee_et_logs_rattaches(stored, monkeypatch):
    from app.core.database import get_conn

    monkeypatch.setenv("AIRFLOW_CTX_DAG_ID", "fish_mlops_pipeline")
    monkeypatch.setenv("AIRFLOW_CTX_TASK_ID", "reception_images")
    monkeypatch.setattr(process, "_call", lambda target, args, kwargs: (
        logging.getLogger("app.services.demo").info("traitement de %s", args[0]), "ok")[1])

    assert process.run_isolated("app.services.demo:run", "lot3") == "ok"
    with pytest.raises(ZeroDivisionError), telemetry.step("app.services.demo:boom", ("lot4",)):
        _ = 1 / 0

    with get_conn() as conn:
        spans = {r["name"]: dict(r) for r in conn.execute("SELECT * FROM telemetry_spans")}
        logs = [dict(r) for r in conn.execute("SELECT * FROM telemetry_logs ORDER BY id")]

    run, boom = spans["run"], spans["boom"]
    assert run["lot"] == "lot3" and run["status"] == "unset" and run["parent_span_id"] is None
    assert '"airflow.task_id": "reception_images"' in run["attributes"]
    assert boom["status"] == "error" and "division" in boom["status_message"]

    info = next(entry for entry in logs if entry["message"] == "traitement de lot3")
    assert info["trace_id"] == run["trace_id"] and info["span_id"] == run["span_id"]
    assert info["lot"] == "lot3" and info["level"] == "INFO" and info["service"] == "test"
    error = next(entry for entry in logs if entry["level"] == "ERROR")
    assert error["trace_id"] == boom["trace_id"] and error["lot"] == "lot4"


def test_processus_isole_reprend_la_trace(stored):
    """Le contexte passé au Python neuf (macOS) rattache ses logs à l'étape parente."""
    from app.core.database import get_conn

    with telemetry.step("app.services.demo:parent", ("lot5",)) as carrier:
        assert "traceparent" in carrier
        telemetry._current_lot.set(None)  # comme dans un autre processus
        with telemetry.continue_from(carrier):
            logging.getLogger("app.services.child").warning("dans l'enfant")
    telemetry.flush()

    with get_conn() as conn:
        span = conn.execute("SELECT * FROM telemetry_spans WHERE name='parent'").fetchone()
        log = conn.execute("SELECT * FROM telemetry_logs WHERE message=\"dans l'enfant\"").fetchone()
    assert log["trace_id"] == span["trace_id"] and log["lot"] == "lot5" and log["level"] == "WARNING"


def test_routes_de_la_page_logs(stored):
    from fastapi.testclient import TestClient

    from app.api.main import app

    with telemetry.step("app.services.demo:predict_lot", ("lot7",)):
        logging.getLogger("app.services.demo").info("prédiction du lot")
    with pytest.raises(RuntimeError), telemetry.step("app.services.demo:detect_drift", ("lot8",)):
        raise RuntimeError("panne")

    client = TestClient(app)
    st = client.get("/telemetry/status").json()
    assert st["local_store"] is True and st["otlp_endpoint"] is None and st["n_spans"] >= 2

    logs = client.get("/telemetry/logs", params={"lot": "lot7"}).json()
    assert [entry["message"] for entry in logs] == ["prédiction du lot"]
    assert client.get("/telemetry/logs", params={"level": "ERROR"}).json()[0]["lot"] == "lot8"
    assert client.get("/telemetry/logs", params={"q": "prédiction"}).json()[0]["lot"] == "lot7"

    traces = client.get("/telemetry/traces").json()
    assert {t["name"] for t in traces} >= {"predict_lot", "detect_drift"}
    assert [t["lot"] for t in client.get("/telemetry/traces", params={"errors_only": True}).json()] == ["lot8"]

    tid = next(t["trace_id"] for t in traces if t["name"] == "predict_lot")
    detail = client.get(f"/telemetry/traces/{tid}").json()
    assert detail["spans"][0]["attributes"]["leviathan.lot"] == "lot7"
    assert detail["logs"][0]["message"] == "prédiction du lot"
    assert client.get("/telemetry/traces/inconnue").status_code == 404


def _otlp_en_memoire(monkeypatch):
    """Comme setup() avec un collecteur, mais avec des exportateurs en mémoire."""
    import opentelemetry.exporter.otlp.proto.http.metric_exporter as me
    import opentelemetry.exporter.otlp.proto.http.trace_exporter as te
    import opentelemetry.sdk.metrics.export as mexport
    from opentelemetry.sdk.metrics.export import InMemoryMetricReader
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    spans, reader = InMemorySpanExporter(), InMemoryMetricReader()
    monkeypatch.setenv("TELEMETRY_STORE", "0")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:9")
    monkeypatch.setattr(te, "OTLPSpanExporter", lambda: spans)
    monkeypatch.setattr(me, "OTLPMetricExporter", lambda: None)
    monkeypatch.setattr(mexport, "PeriodicExportingMetricReader", lambda *_a, **_k: reader)
    assert telemetry.setup("test") is True
    return spans, reader


def _points(reader) -> dict[str, list]:
    out: dict[str, list] = {}
    for rm in reader.get_metrics_data().resource_metrics:
        for sm in rm.scope_metrics:
            for m in sm.metrics:
                out.setdefault(m.name, []).extend(m.data.data_points)
    return out


def test_export_otlp_traces_et_metriques(fresh, monkeypatch):
    spans, reader = _otlp_en_memoire(monkeypatch)

    assert process.run_isolated("os.path:join", "lot3", "a.png") == "lot3/a.png"
    with pytest.raises(TypeError):
        process.run_isolated("os.path:join", "lot3", 1)
    telemetry.flush()
    assert [s.name for s in spans.get_finished_spans()] == ["join", "join"]

    telemetry.record_predictions("api", "cnn1_vgg", 1, [0.9, 0.8])
    telemetry.record_result("app.services.inference:predict_lot",
                            {"model_id": 3, "architecture": "cnn1_vgg", "n_predicted": 40, "mean_confidence": 0.7})
    telemetry.record_result("app.services.inference:predict_lot", {"model_id": None, "n_predicted": 0})
    telemetry.record_result("app.services.drift:detect_drift", {"status": "drift", "drift_share": 0.4})
    telemetry.record_result("app.services.drift:detect_drift", {"status": "stable", "skipped": True})

    pts = _points(reader)
    runs = {p.attributes["status"]: p.value for p in pts["leviathan.pipeline.step.runs"]}
    assert runs == {"success": 1, "error": 1}
    assert {p.attributes["source"]: p.value for p in pts["leviathan.predictions"]} == {"api": 1, "lot": 40}
    assert sum(p.count for p in pts["leviathan.prediction.confidence"]) == 3
    assert [(p.attributes["status"], p.value) for p in pts["leviathan.drift.reports"]] == [("drift", 1)]
