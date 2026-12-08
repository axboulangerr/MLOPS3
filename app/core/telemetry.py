"""Télémétrie OpenTelemetry de l'API : chaque log et chaque requête HTTP atterrit dans SQLite.

Le reste du projet suit déjà le principe « tout passe par storage/mlops.db, Grafana lit la base » :
les logs suivent le même chemin. Le pipeline est celui d'OpenTelemetry (LoggerProvider →
BatchLogRecordProcessor → exporteur), seul l'exporteur est maison (table `api_logs`).

- `logging` (tous les `get_logger(...)` du projet) est relié au LoggerProvider par
  `_OTelLoggingHandler` : un appel `logger.info(...)` devient un log record OTel ;
- chaque requête HTTP produit une ligne (méthode, route, statut, durée) et un span ;
- `trace_id` / `span_id` sont enregistrés : une erreur se relie à la requête qui l'a produite ;
- si `OTEL_EXPORTER_OTLP_ENDPOINT` est défini, les logs partent *aussi* en OTLP
  (collecteur, Loki, Tempo…) sans rien changer au dashboard.

Sans le paquet `opentelemetry-sdk` (exécution locale allégée), on retombe sur un simple
handler `logging` qui écrit les mêmes colonnes : le dashboard reste alimenté.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any

from app.core.database import get_conn

SERVICE_NAME = os.getenv("OTEL_SERVICE_NAME", "leviathan-api")

# Routes trop bavardes pour être tracées (sondes du front, documentation interactive).
_EXCLUDED = {p.strip() for p in os.getenv(
    "API_LOG_EXCLUDE_PATHS", "/health,/docs,/redoc,/openapi.json,/favicon.ico").split(",") if p.strip()}

# Purge : on ne garde que les N derniers jours de journal.
_RETENTION_DAYS = int(os.getenv("API_LOG_RETENTION_DAYS", "7"))
_PURGE_EVERY_S = 300.0

# Un log émis pendant l'écriture d'un log boucle : ce drapeau par thread coupe la récursion.
_writing = threading.local()
_last_purge = [0.0]
_provider: list[Any] = [None]

# Correspondance niveau Python → sévérité OpenTelemetry (SeverityNumber).
SEVERITY_NUMBER = {"TRACE": 1, "DEBUG": 5, "INFO": 9, "WARN": 13, "WARNING": 13,
                    "ERROR": 17, "FATAL": 21, "CRITICAL": 21}

# Attributs techniques ajoutés par le SDK, inutiles dans le journal affiché.
_NOISY_ATTRS = {"code.filepath", "code.function", "code.lineno", "code.line.number",
                "code.file.path", "code.function.name"}


def _json_safe(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    return str(value)


def _truncate(value: Any, limit: int = 4000) -> Any:
    """Une pile d'appels complète n'a pas sa place dans une cellule : on la coupe."""
    if isinstance(value, str) and len(value) > limit:
        return value[:limit] + f"… (+{len(value) - limit} caractères)"
    return value


def write_rows(rows: list[tuple]) -> None:
    """Insère un lot de lignes dans `api_logs`, puis purge le journal de temps en temps."""
    if not rows or getattr(_writing, "busy", False):
        return
    _writing.busy = True
    try:
        with get_conn() as conn:
            conn.executemany(
                "INSERT INTO api_logs(ts, severity, severity_number, service, logger, body, "
                "trace_id, span_id, http_method, http_route, http_status, duration_ms, attributes) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
            now = time.monotonic()
            if _RETENTION_DAYS > 0 and now - _last_purge[0] > _PURGE_EVERY_S:
                _last_purge[0] = now
                conn.execute("DELETE FROM api_logs WHERE ts < datetime('now', ?)",
                             (f"-{_RETENTION_DAYS} days",))
    except Exception:  # un journal ne doit jamais faire tomber une requête
        pass
    finally:
        _writing.busy = False


def _row(ts: str, severity: str, logger_name: str, body: str, attrs: dict,
         trace_id: str | None = None, span_id: str | None = None) -> tuple:
    http = {k: attrs.get(k) for k in ("http.method", "http.route", "http.status_code", "http.duration_ms")}
    rest = {k: _truncate(_json_safe(v)) for k, v in attrs.items()
            if k not in _NOISY_ATTRS and not k.startswith("http.")}
    severity = (severity or "INFO").upper()
    return (ts, severity, SEVERITY_NUMBER.get(severity, 9), SERVICE_NAME, logger_name, body,
            trace_id, span_id, http["http.method"], http["http.route"],
            int(http["http.status_code"]) if http["http.status_code"] is not None else None,
            float(http["http.duration_ms"]) if http["http.duration_ms"] is not None else None,
            json.dumps(rest, ensure_ascii=False) if rest else None)


# --------------------------------------------------------------------------------------
# Exporteur OpenTelemetry
# --------------------------------------------------------------------------------------
def _build_otel_exporter():
    from opentelemetry.sdk.logs.export import LogRecordExporter, LogRecordExportResult

    class SQLiteLogRecordExporter(LogRecordExporter):
        """Exporteur OpenTelemetry maison : écrit les log records dans la table `api_logs`."""

        def export(self, batch) -> LogRecordExportResult:  # type: ignore[override]
            rows = []
            for readable in batch:
                rec = readable.log_record
                scope = getattr(readable, "instrumentation_scope", None)
                ts_ns = rec.timestamp or rec.observed_timestamp or time.time_ns()
                rows.append(_row(
                    time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(ts_ns / 1e9)),
                    rec.severity_text or (rec.severity_number.name if rec.severity_number else "INFO"),
                    getattr(scope, "name", None) or SERVICE_NAME,
                    "" if rec.body is None else str(rec.body),
                    dict(rec.attributes or {}),
                    f"{rec.trace_id:032x}" if rec.trace_id else None,
                    f"{rec.span_id:016x}" if rec.span_id else None,
                ))
            write_rows(rows)
            return LogRecordExportResult.SUCCESS

        def shutdown(self) -> None:
            return None

        def force_flush(self, timeout_millis: int = 30_000) -> bool:
            return True

    return SQLiteLogRecordExporter()


class _OTelLoggingHandler(logging.Handler):
    """Pont `logging` → OpenTelemetry : chaque enregistrement devient un log record OTel.

    Le contexte courant (span de la requête HTTP) est repris automatiquement par `emit`,
    d'où le trace_id / span_id enregistrés à côté du message.
    """

    def __init__(self, provider) -> None:
        super().__init__(level=logging.NOTSET)
        self._provider = provider
        self._loggers: dict[str, Any] = {}

    def emit(self, record: logging.LogRecord) -> None:
        from opentelemetry.logs import SeverityNumber

        try:
            logger = self._loggers.get(record.name)
            if logger is None:
                logger = self._loggers[record.name] = self._provider.get_logger(record.name)
            reserved = logging.LogRecord("", 0, "", 0, "", (), None).__dict__
            attrs = {k: _json_safe(v) for k, v in record.__dict__.items()
                     if k not in reserved and k not in ("message", "asctime")}
            logger.emit(
                timestamp=int(record.created * 1e9),
                severity_text=record.levelname,
                severity_number=SeverityNumber(SEVERITY_NUMBER.get(record.levelname, 9)),
                body=record.getMessage(),
                attributes=attrs or None,
                exception=record.exc_info[1] if record.exc_info else None,
            )
        except Exception:  # un journal ne doit jamais faire tomber une requête
            pass


class _FallbackHandler(logging.Handler):
    """Sans le SDK OpenTelemetry : mêmes colonnes, écriture directe."""

    def emit(self, record: logging.LogRecord) -> None:
        attrs = {k: v for k, v in record.__dict__.items()
                 if k.startswith("http.") or k in ("lot", "model_id", "client.address")}
        write_rows([_row(time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(record.created)),
                         record.levelname, record.name, record.getMessage(), attrs)])


def _add_console_handler(root: logging.Logger) -> None:
    """Garde l'affichage console (`docker logs`) : le handler OTel ne l'assure pas.

    `app.core.logging.get_logger` n'ajoute son propre StreamHandler que si la racine n'en a
    aucun ; une fois la télémétrie branchée, c'est donc à nous de le poser.
    """
    if any(type(h) is logging.StreamHandler for h in root.handlers):
        return
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s — %(message)s"))
    root.addHandler(console)


def _install_logging_bridge() -> bool:
    """Branche `logging` sur OpenTelemetry. Retourne True si le SDK est disponible."""
    try:
        from opentelemetry.logs import set_logger_provider
        from opentelemetry.sdk.logs import LoggerProvider
        from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
        from opentelemetry.sdk.resources import Resource
    except ImportError:
        logging.getLogger(__name__).warning(
            "opentelemetry-sdk absent : journal de l'API en mode dégradé (écriture directe).")
        root = logging.getLogger()
        root.setLevel(getattr(logging, os.getenv("API_LOG_LEVEL", "INFO").upper(), logging.INFO))
        root.addHandler(_FallbackHandler())
        _add_console_handler(root)
        return False

    provider = LoggerProvider(resource=Resource.create({
        "service.name": SERVICE_NAME,
        "service.version": os.getenv("API_VERSION", "1.0.0"),
        "deployment.environment": os.getenv("ENVIRONMENT", "local"),
    }))
    provider.add_log_record_processor(BatchLogRecordProcessor(_build_otel_exporter()))

    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    if endpoint:  # export supplémentaire vers un collecteur (Loki, Tempo, SigNoz…)
        exporter = None
        for module, name in (("opentelemetry.exporter.otlp.proto.http.log_exporter", "OTLPLogRecordExporter"),
                             ("opentelemetry.exporter.otlp.proto.http._log_exporter", "OTLPLogExporter")):
            try:
                exporter = getattr(__import__(module, fromlist=[name]), name)()
                break
            except (ImportError, AttributeError):
                continue
        if exporter is not None:
            provider.add_log_record_processor(BatchLogRecordProcessor(exporter))
        else:
            logging.getLogger(__name__).warning("OTLP demandé (%s) mais l'exporteur n'est pas installé.", endpoint)

    set_logger_provider(provider)
    root = logging.getLogger()
    root.setLevel(getattr(logging, os.getenv("API_LOG_LEVEL", "INFO").upper(), logging.INFO))
    # Les logs d'OpenTelemetry lui-même ne repassent pas par OpenTelemetry (boucle).
    for name in ("opentelemetry", "urllib3", "httpx", "httpcore"):
        logging.getLogger(name).propagate = False
    root.addHandler(_OTelLoggingHandler(provider))
    _add_console_handler(root)
    _provider[0] = provider
    return True


def force_flush(timeout_millis: int = 5000) -> None:
    """Vide les lots en attente (tests, arrêt de l'API)."""
    if _provider[0] is not None:
        _provider[0].force_flush(timeout_millis)


def _install_tracing(app) -> None:
    """Spans HTTP automatiques : ils donnent trace_id/span_id aux logs d'une même requête."""
    try:
        from opentelemetry import trace
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
    except ImportError:
        return
    trace.set_tracer_provider(TracerProvider(resource=Resource.create({"service.name": SERVICE_NAME})))
    if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        try:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            from opentelemetry.sdk.trace.export import BatchSpanProcessor
            trace.get_tracer_provider().add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        except ImportError:
            pass
    FastAPIInstrumentor.instrument_app(app, excluded_urls=",".join(sorted(_EXCLUDED)) or None)


def setup_telemetry(app) -> None:
    """À appeler une fois au démarrage de l'API (app/api/main.py)."""
    _install_tracing(app)
    _install_logging_bridge()

    access = logging.getLogger("api.access")

    @app.middleware("http")
    async def _log_requests(request, call_next):
        path = request.url.path
        if path in _EXCLUDED:
            return await call_next(request)
        started = time.perf_counter()

        def common(status: int) -> dict:
            # Route gabarit (/lots/{name}) plutôt que chemin brut : les statistiques par route
            # du tableau de bord regroupent alors toutes les valeurs du paramètre.
            route = getattr(request.scope.get("route"), "path_format", None) or path
            return {"http.method": request.method, "http.route": route, "http.status_code": status,
                    "http.duration_ms": round((time.perf_counter() - started) * 1000, 1),
                    "url.path": path, "http.query": str(request.url.query) or None,
                    "client.address": getattr(request.client, "host", None)}

        try:
            response = await call_next(request)
        except Exception as exc:
            access.exception("%s %s → exception %s", request.method, path, type(exc).__name__,
                             extra=common(500))
            raise
        status = response.status_code
        level = logging.ERROR if status >= 500 else logging.WARNING if status >= 400 else logging.INFO
        attrs = common(status)
        access.log(level, "%s %s → %s (%.0f ms)", request.method, path, status, attrs["http.duration_ms"],
                   extra=attrs)
        return response
