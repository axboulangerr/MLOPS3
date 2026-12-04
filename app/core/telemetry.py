"""OpenTelemetry : traces, logs et métriques de l'API et des étapes de la pipeline.

Deux destinations, indépendantes :
- **SQLite** (`telemetry_spans`, `telemetry_logs`), actif par défaut (TELEMETRY_STORE=0 pour couper) :
  c'est ce que lit la page « Logs » du site, avec ou sans Docker ;
- **OTLP/HTTP** vers un collecteur, si OTEL_EXPORTER_OTLP_ENDPOINT est défini (Docker Compose :
  `otel-collector`, qui envoie les traces à Jaeger et les métriques à Prometheus, cf. docker/otel/).

Ce qui est produit :
- une trace par étape de pipeline (`step`, appelé par `run_isolated`), avec le lot et le DAG, la tâche
  et le run Airflow en attributs ;
- une trace par requête de l'API (`instrument_fastapi`) ;
- les logs des modules `app.*`, rattachés à la trace et au span en cours (trace_id, span_id) et au lot ;
- des métriques (OTLP seulement) : durée et statut des étapes, prédictions, confiance, drift.

Variables reconnues : OTEL_EXPORTER_OTLP_ENDPOINT, OTEL_SERVICE_NAME, OTEL_RESOURCE_ATTRIBUTES,
OTEL_SDK_DISABLED (coupe tout), TELEMETRY_STORE, TELEMETRY_RETENTION (lignes gardées par table).
Sans le paquet opentelemetry-sdk, tout reste sans effet.
"""
from __future__ import annotations

import contextlib
import contextvars
import json
import logging
import os
import threading
import time
from collections.abc import Iterator, Sequence
from datetime import datetime, timezone
from typing import Any

from app.core.logging import get_logger

log = get_logger(__name__)

_state: dict[str, Any] = {"ready": False, "enabled": False, "providers": [], "instruments": {}}

# Lot en cours de traitement : repris par les logs émis pendant l'étape.
_current_lot: contextvars.ContextVar[str | None] = contextvars.ContextVar("leviathan_lot", default=None)

# Variables posées par Airflow dans le processus d'une tâche → attributs de la trace.
_AIRFLOW_CTX = {"AIRFLOW_CTX_DAG_ID": "airflow.dag_id", "AIRFLOW_CTX_TASK_ID": "airflow.task_id",
                "AIRFLOW_CTX_DAG_RUN_ID": "airflow.run_id", "AIRFLOW_CTX_TRY_NUMBER": "airflow.try_number"}


def otlp_endpoint() -> str | None:
    return os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT") or None


def store_enabled() -> bool:
    return os.getenv("TELEMETRY_STORE", "1") != "0"


def configured() -> bool:
    if os.getenv("OTEL_SDK_DISABLED", "").lower() == "true":
        return False
    return bool(otlp_endpoint()) or store_enabled()


# ------------------------------------------------------------------ stockage SQLite

def _utc(ns: int | float | None = None) -> str:
    dt = datetime.fromtimestamp((ns / 1e9) if ns is not None else time.time(), timezone.utc)
    return dt.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


class _Store:
    """Écrit dans la base métier courante (DB_PATH relu à chaque fois : les tests changent de base)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ready: set[str] = set()
        self._writes = 0

    def write(self, table: str, cols: Sequence[str], rows: Sequence[tuple]) -> None:
        if not rows:
            return
        from app.core.config import Settings
        from app.core.database import TELEMETRY_SCHEMA, connect

        path = Settings().db_path
        with self._lock:
            conn = connect(path)
            try:
                if str(path) not in self._ready:
                    conn.executescript(TELEMETRY_SCHEMA)
                    self._ready.add(str(path))
                conn.executemany(f"INSERT INTO {table}({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", rows)
                self._writes += len(rows)
                if self._writes >= 500:  # rétention : on garde les N dernières lignes de chaque table
                    self._writes = 0
                    keep = int(os.getenv("TELEMETRY_RETENTION", "50000"))
                    for t in ("telemetry_spans", "telemetry_logs"):
                        conn.execute(f"DELETE FROM {t} WHERE id <= (SELECT MAX(id) FROM {t}) - ?", (keep,))
                conn.commit()
            finally:
                conn.close()


_store = _Store()

_SPAN_COLS = ("trace_id", "span_id", "parent_span_id", "name", "service", "kind", "start_time", "end_time",
              "duration_ms", "status", "status_message", "lot", "attributes")
_LOG_COLS = ("created_at", "level", "logger", "message", "service", "trace_id", "span_id", "lot")


def _span_exporter_class():
    from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult

    class SqliteSpanExporter(SpanExporter):
        def export(self, spans) -> SpanExportResult:
            rows = []
            for s in spans:
                ctx, parent = s.get_span_context(), s.parent
                attrs = {k: (v if isinstance(v, (str, int, float, bool)) else str(v))
                         for k, v in (s.attributes or {}).items()}
                rows.append((
                    format(ctx.trace_id, "032x"), format(ctx.span_id, "016x"),
                    format(parent.span_id, "016x") if parent else None,
                    s.name, s.resource.attributes.get("service.name", "?"), s.kind.name.lower(),
                    _utc(s.start_time), _utc(s.end_time), round((s.end_time - s.start_time) / 1e6, 3),
                    s.status.status_code.name.lower(), s.status.description, attrs.get("leviathan.lot"),
                    json.dumps(attrs, ensure_ascii=False),
                ))
            try:
                _store.write("telemetry_spans", _SPAN_COLS, rows)
            except Exception as exc:  # la télémétrie ne doit jamais casser la pipeline
                logging.getLogger("leviathan.telemetry").warning("export des spans impossible : %s", exc)
                return SpanExportResult.FAILURE
            return SpanExportResult.SUCCESS

    return SqliteSpanExporter


class SqliteLogHandler(logging.Handler):
    """Logs `app.*` → telemetry_logs, avec la trace et le span en cours (modèle de données OTel)."""

    _guard = threading.local()

    def __init__(self, service: str) -> None:
        super().__init__(logging.INFO)
        self.service = service

    def emit(self, record: logging.LogRecord) -> None:
        if getattr(self._guard, "busy", False):
            return
        self._guard.busy = True
        try:
            from opentelemetry import trace

            ctx = trace.get_current_span().get_span_context()
            message = record.getMessage()
            if record.exc_info:
                message += "\n" + logging.Formatter().formatException(record.exc_info)
            _store.write("telemetry_logs", _LOG_COLS, [(
                _utc(record.created * 1e9), record.levelname, record.name, message[:8000], self.service,
                format(ctx.trace_id, "032x") if ctx.is_valid else None,
                format(ctx.span_id, "016x") if ctx.is_valid else None,
                _current_lot.get(),
            )])
        except Exception:
            pass  # un log perdu plutôt qu'une étape en échec
        finally:
            self._guard.busy = False


# ------------------------------------------------------------------ mise en place

def setup(service_name: str = "leviathan") -> bool:
    """Installe traces, logs et métriques (une fois par processus). Renvoie True si actif."""
    if _state["ready"]:
        return _state["enabled"]
    _state["ready"] = True
    if not configured():
        return False
    try:
        from opentelemetry import trace
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError as exc:
        log.warning("OpenTelemetry non installé (%s) : télémétrie désactivée", exc)
        return False

    attrs = {"service.namespace": "leviathan"}
    if not os.getenv("OTEL_SERVICE_NAME"):  # la variable standard, si elle est posée, l'emporte
        attrs["service.name"] = service_name
    resource = Resource.create(attrs)
    service = resource.attributes.get("service.name", service_name)

    # Fournisseurs propres au module, pas les globaux : dans une tâche Airflow, le global des métriques
    # est pris par les métriques natives d'Airflow ([metrics] otel_on), envoyées sous le service « Airflow ».
    tracer_provider = TracerProvider(resource=resource)
    providers: list[Any] = [tracer_provider]
    if store_enabled():
        tracer_provider.add_span_processor(BatchSpanProcessor(_span_exporter_class()()))
        handler = SqliteLogHandler(service)
        app_logger = logging.getLogger("app")
        app_logger.addHandler(handler)
        if app_logger.getEffectiveLevel() > logging.INFO:
            app_logger.setLevel(logging.INFO)
        _state["log_handler"] = handler

    if otlp_endpoint():
        try:
            from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            from opentelemetry.sdk.metrics import MeterProvider
            from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
        except ImportError as exc:
            log.warning("exportateur OTLP absent (%s) : traces gardées en local seulement", exc)
        else:
            # Les exportateurs lisent OTEL_EXPORTER_OTLP_ENDPOINT et ajoutent /v1/traces, /v1/metrics.
            tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
            reader = PeriodicExportingMetricReader(OTLPMetricExporter(), export_interval_millis=15_000)
            meter_provider = MeterProvider(resource=resource, metric_readers=[reader])
            providers.append(meter_provider)
            _create_instruments(meter_provider.get_meter("leviathan"))

    with contextlib.suppress(Exception):  # déjà posé dans ce processus : on garde le nôtre en direct
        trace.set_tracer_provider(tracer_provider)
    _state.update(providers=providers, tracer=tracer_provider.get_tracer("leviathan.pipeline"),
                  service=service, enabled=True)
    log.debug("OpenTelemetry actif : service %s, stockage local %s, OTLP %s",
             service, "oui" if store_enabled() else "non", otlp_endpoint() or "non configuré")
    return True


def _create_instruments(meter) -> None:
    _state["instruments"] = {
        "step_duration": meter.create_histogram(
            "leviathan.pipeline.step.duration", unit="s", description="Durée d'une étape de la pipeline"),
        "step_runs": meter.create_counter(
            "leviathan.pipeline.step.runs", description="Exécutions d'une étape de la pipeline, par statut"),
        "predictions": meter.create_counter(
            "leviathan.predictions", description="Images prédites par le champion (API ou lot)"),
        "confidence": meter.create_histogram(
            "leviathan.prediction.confidence",
            description="Confiance du champion (API : par attribut ; lot : moyenne du lot)"),
        "drift_reports": meter.create_counter(
            "leviathan.drift.reports", description="Rapports de drift Evidently, par statut"),
        "drift_share": meter.create_histogram(
            "leviathan.drift.share", description="Part des colonnes en drift dans un lot"),
    }


def flush(timeout_millis: int = 3000) -> None:
    """Envoie tout de suite ce qui attend : une tâche Airflow peut se terminer sans passer par atexit."""
    for provider in _state["providers"]:
        with contextlib.suppress(Exception):
            provider.force_flush(timeout_millis)


def instrument_fastapi(app) -> None:
    if not setup("leviathan-api"):
        return
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    except ImportError as exc:
        log.warning("opentelemetry-instrumentation-fastapi absent (%s) : API non tracée", exc)
        return
    # Pas de trace pour les appels de suivi que le site répète en boucle (dont la page Logs elle-même).
    kwargs = {"excluded_urls": "health,telemetry,pipeline/health,alerts,models/train-requests",
              "tracer_provider": _state["providers"][0]}
    try:
        FastAPIInstrumentor.instrument_app(app, exclude_spans=["receive", "send"], **kwargs)
    except TypeError:  # versions sans exclude_spans
        FastAPIInstrumentor.instrument_app(app, **kwargs)


# ------------------------------------------------------------------ étapes de la pipeline

def _instrument(name: str):
    return _state["instruments"].get(name) if _state["enabled"] else None


@contextlib.contextmanager
def step(target: str, args: tuple = ()) -> Iterator[dict]:
    """Trace une étape `module:fonction` ; le premier argument texte est pris comme lot.

    Renvoie un dict `carrier` (contexte W3C + lot) à passer au processus isolé, pour que ses logs
    soient rattachés à cette trace.
    """
    carrier: dict[str, str] = {}
    if not setup("leviathan-pipeline"):
        yield carrier
        return
    from opentelemetry.propagate import inject
    from opentelemetry.trace import Status, StatusCode

    name = target.partition(":")[2] or target
    lot = args[0] if args and isinstance(args[0], str) else None
    attrs: dict[str, Any] = {"leviathan.step": target}
    if lot:
        attrs["leviathan.lot"] = lot
        carrier["leviathan.lot"] = lot
    attrs.update({key: os.environ[env] for env, key in _AIRFLOW_CTX.items() if os.getenv(env)})

    status = "success"
    start = time.perf_counter()
    token = _current_lot.set(lot)
    try:
        with _state["tracer"].start_as_current_span(
                name, attributes=attrs, record_exception=False, set_status_on_exception=False) as span:
            inject(carrier)
            try:
                yield carrier
            except BaseException as exc:
                status = "error"
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR, str(exc)[:200]))
                log.error("étape %s en échec : %s", name, exc)
                raise
            finally:
                labels = {"step": name, "status": status}
                if (hist := _instrument("step_duration")) is not None:
                    hist.record(time.perf_counter() - start, labels)
                    _instrument("step_runs").add(1, labels)
    finally:
        _current_lot.reset(token)
        flush()


@contextlib.contextmanager
def continue_from(carrier: dict | None) -> Iterator[None]:
    """Dans le processus isolé : reprend la trace et le lot de l'étape qui l'a lancé (pour les logs)."""
    if not carrier or not setup("leviathan-pipeline"):
        yield
        return
    from opentelemetry import context
    from opentelemetry.propagate import extract

    token = context.attach(extract(carrier))
    lot_token = _current_lot.set(carrier.get("leviathan.lot"))
    try:
        yield
    finally:
        _current_lot.reset(lot_token)
        context.detach(token)
        flush()


# ------------------------------------------------------------------ métriques métier (OTLP)

def record_predictions(source: str, architecture: str | None, n_images: int,
                       confidences: Sequence[float] = ()) -> None:
    """`source` : « api » (POST /predict) ou « lot » (inférence d'un lot)."""
    counter, hist = _instrument("predictions"), _instrument("confidence")
    if counter is None:
        return
    labels = {"source": source, "architecture": architecture or "aucun"}
    counter.add(n_images, labels)
    for c in confidences:
        hist.record(float(c), labels)


def record_result(target: str, res: Any) -> None:
    """Métriques métier tirées du résultat d'une étape (appelé par `run_isolated`)."""
    if _instrument("predictions") is None or not isinstance(res, dict):
        return
    name = target.partition(":")[2]
    if name == "predict_lot" and res.get("model_id"):
        mean = res.get("mean_confidence")
        record_predictions("lot", res.get("architecture"), int(res.get("n_predicted") or 0),
                           [mean] if mean is not None else [])
    elif name == "detect_drift" and not res.get("skipped"):
        _instrument("drift_reports").add(1, {"status": str(res.get("status", "inconnu"))})
        if res.get("drift_share") is not None:
            _instrument("drift_share").record(float(res["drift_share"]))
