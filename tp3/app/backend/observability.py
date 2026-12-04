"""Os tres pilares: logs JSON com trace_id, metricas RED (Prometheus) e traces (OTLP)."""

import json
import logging
import os
import sys
from datetime import UTC, datetime

from opentelemetry import trace
from prometheus_client import Counter, Gauge, Histogram

SERVICE_NAME = os.getenv("OTEL_SERVICE_NAME", "backend")
POD_NAME = os.getenv("POD_NAME", "local")
NODE_NAME = os.getenv("NODE_NAME", "local")

# --- Metricas (metodo RED) -----------------------------------------------------
# Buckets incluem 0.2 s para medir o SLO de latencia (p95 < 200 ms) sem interpolacao.
LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 1.0, 2.5, 5.0)

HTTP_REQUESTS = Counter(
    "http_requests", "Requisicoes HTTP atendidas", ["method", "route", "status"]
)
HTTP_ERRORS = Counter(
    "http_requests_errors", "Requisicoes HTTP com resposta 5xx", ["method", "route", "status"]
)
HTTP_DURATION = Histogram(
    "http_request_duration_seconds", "Latencia das requisicoes HTTP", ["method", "route"],
    buckets=LATENCY_BUCKETS,
)
HTTP_IN_FLIGHT = Gauge("http_requests_in_flight", "Requisicoes em processamento")
HTTP_SHED = Counter("http_requests_shed", "Requisicoes rejeitadas por sobrecarga (503)")
DB_UP = Gauge("db_up", "1 se a ultima verificacao do banco (readiness) teve sucesso")
DB_DURATION = Histogram(
    "db_query_duration_seconds", "Latencia das consultas ao PostgreSQL na VM 4", ["operation"],
    buckets=LATENCY_BUCKETS,
)


# --- Logs estruturados -----------------------------------------------------------
class JsonFormatter(logging.Formatter):
    """Uma linha JSON por evento, com o contexto de trace ativo (correlacao Loki <-> Tempo)."""

    LEVELS = {"WARNING": "WARN", "CRITICAL": "ERROR"}

    def format(self, record: logging.LogRecord) -> str:
        ctx = trace.get_current_span().get_span_context()
        entry = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": self.LEVELS.get(record.levelname, record.levelname),
            "service": SERVICE_NAME,
            "trace_id": format(ctx.trace_id, "032x") if ctx.is_valid else None,
            "span_id": format(ctx.span_id, "016x") if ctx.is_valid else None,
            "pod": POD_NAME,
            "logger": record.name,
            "message": record.getMessage(),
        }
        entry.update(getattr(record, "fields", {}))
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


def setup_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(os.getenv("LOG_LEVEL", "INFO"))
    # O log de acesso e emitido pelo middleware (com status, duracao e trace_id).
    for name in ("uvicorn", "uvicorn.error"):
        logging.getLogger(name).handlers[:] = []
        logging.getLogger(name).propagate = True
    logging.getLogger("uvicorn.access").disabled = True


# --- Tracing ----------------------------------------------------------------------
def setup_tracing(app) -> None:
    """Exporta spans via OTLP/HTTP para o OpenTelemetry Collector (porta 4318)."""
    if os.getenv("OTEL_SDK_DISABLED", "false").lower() == "true":
        return
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.psycopg2 import Psycopg2Instrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    resource = Resource.create({
        "service.name": SERVICE_NAME,
        "service.version": os.getenv("APP_VERSION", "dev"),
        "k8s.pod.name": POD_NAME,
        "k8s.node.name": NODE_NAME,
    })
    provider = TracerProvider(resource=resource)
    # Endpoint vem de OTEL_EXPORTER_OTLP_ENDPOINT (ConfigMap).
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    # enable_commenter: cada SQL leva o traceparent como comentario, propagando o
    # trace_id ate o PostgreSQL na VM 4 (visivel no log de consultas do banco).
    Psycopg2Instrumentor().instrument(enable_commenter=True, skip_dep_check=True)
    FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz,metrics")
