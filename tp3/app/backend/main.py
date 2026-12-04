"""Backend do TP3 (DCC091A): API de registros sobre o PostgreSQL da VM 4.

Rotas
  GET  /                   texto de identificacao
  GET  /info               pod, no, versao, estado do banco e total de registros
  GET  /records            lista os registros
  POST /records            grava {"message": "..."}
  GET  /healthz/startup    processo inicializado (startupProbe)
  GET  /healthz/liveness   loop de eventos respondendo (livenessProbe)
  GET  /healthz/readiness  conexao com o banco OK (readinessProbe)
  GET  /metrics            metricas Prometheus (RED + banco)
"""

import logging
import os
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from opentelemetry import trace
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field

from . import db
from .observability import (
    DB_UP,
    HTTP_DURATION,
    HTTP_ERRORS,
    HTTP_IN_FLIGHT,
    HTTP_REQUESTS,
    HTTP_SHED,
    NODE_NAME,
    POD_NAME,
    setup_logging,
    setup_tracing,
)

setup_logging()
log = logging.getLogger("backend")

APP_VERSION = os.getenv("APP_VERSION", "dev")
# Load shedding: acima deste numero de requisicoes simultaneas o Pod responde 503
# na hora em vez de enfileirar (protege a latencia e torna a saturacao visivel).
MAX_IN_FLIGHT = int(os.getenv("MAX_IN_FLIGHT", "40"))
# Rotas de infraestrutura nao entram no SLI (seriam dominadas pelas probes).
UNTRACKED_PREFIXES = ("/healthz", "/metrics")

_started = threading.Event()
_in_flight = 0
_in_flight_lock = threading.Lock()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    log.info("backend iniciando", extra={"fields": {"version": APP_VERSION, "node": NODE_NAME}})
    # db_up reflete o banco desde a primeira coleta (senao todo Pod novo exporia 0
    # ate a primeira readiness e dispararia o alerta BancoInacessivel por engano).
    try:
        await run_in_threadpool(db.ping)
        DB_UP.set(1)
    except Exception as exc:  # noqa: BLE001 - o banco pode subir depois; readiness cobre isso
        DB_UP.set(0)
        log.warning("banco indisponivel na inicializacao", extra={"fields": {"error": str(exc)}})
    _started.set()
    yield
    log.info("backend encerrando")


app = FastAPI(title="TP3 backend", version=APP_VERSION, lifespan=lifespan)


@app.middleware("http")
async def red_metrics_and_access_log(request: Request, call_next):
    global _in_flight
    path = request.url.path
    tracked = not path.startswith(UNTRACKED_PREFIXES)
    if tracked:
        with _in_flight_lock:
            if _in_flight >= MAX_IN_FLIGHT:
                shed = True
            else:
                shed = False
                _in_flight += 1
        if shed:
            HTTP_SHED.inc()
            HTTP_REQUESTS.labels(request.method, "shed", "503").inc()
            HTTP_ERRORS.labels(request.method, "shed", "503").inc()
            log.warning("requisicao rejeitada por sobrecarga",
                        extra={"fields": {"method": request.method, "path": path, "status": 503}})
            return JSONResponse({"error": "sobrecarga, tente novamente"}, status_code=503,
                                headers={"Retry-After": "1"})
        HTTP_IN_FLIGHT.inc()

    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        elapsed = time.perf_counter() - start
        if tracked:
            with _in_flight_lock:
                _in_flight -= 1
            HTTP_IN_FLIGHT.dec()
            route = getattr(request.scope.get("route"), "path", "unmatched")
            HTTP_REQUESTS.labels(request.method, route, str(status)).inc()
            HTTP_DURATION.labels(request.method, route).observe(elapsed)
            if status >= 500:
                HTTP_ERRORS.labels(request.method, route, str(status)).inc()
            level = logging.ERROR if status >= 500 else logging.WARNING if status >= 400 else logging.INFO
            log.log(level, f"{request.method} {path} {status}", extra={"fields": {
                "method": request.method, "path": path, "route": route, "status": status,
                "duration_ms": round(elapsed * 1000, 2),
                "client": request.headers.get("x-real-ip", request.client.host if request.client else None),
            }})


def db_error(exc: Exception) -> JSONResponse:
    log.error("falha no banco de dados", extra={"fields": {"error": str(exc).strip(),
                                                           "error_type": type(exc).__name__}})
    trace.get_current_span().record_exception(exc)
    return JSONResponse({"error": "falha no banco de dados", "detail": str(exc).strip()}, status_code=500)


@app.get("/", response_class=PlainTextResponse)
def index():
    return (f"TP3 DCC091A - pod {POD_NAME} no node {NODE_NAME} (versao {APP_VERSION})\n"
            "Rotas: /info /records /healthz/{startup,liveness,readiness} /metrics\n")


@app.get("/info")
def info():
    try:
        total = db.query("count", "SELECT count(*) FROM records", fetch="one")[0]
        db_status = "ok"
    except Exception as exc:  # noqa: BLE001
        return db_error(exc)
    return {"pod": POD_NAME, "node": NODE_NAME, "version": APP_VERSION, "db": db_status,
            "records": total, "time": time.strftime("%Y-%m-%dT%H:%M:%S%z")}


class RecordIn(BaseModel):
    message: str = Field(min_length=1, max_length=500)


@app.get("/records")
def list_records(limit: int = 100):
    try:
        rows = db.query("select",
                        "SELECT id, message, pod, created_at FROM records ORDER BY id DESC LIMIT %s",
                        (max(1, min(limit, 1000)),))
    except Exception as exc:  # noqa: BLE001
        return db_error(exc)
    return [{"id": r[0], "message": r[1], "pod": r[2], "created_at": r[3].isoformat()} for r in rows]


@app.post("/records", status_code=201)
def create_record(body: RecordIn):
    ctx = trace.get_current_span().get_span_context()
    trace_id = format(ctx.trace_id, "032x") if ctx.is_valid else None
    try:
        db.ensure_schema()
        row = db.query("insert",
                       "INSERT INTO records (message, pod, trace_id) VALUES (%s, %s, %s) "
                       "RETURNING id, created_at",
                       (body.message.strip(), POD_NAME, trace_id), fetch="one")
    except Exception as exc:  # noqa: BLE001
        return db_error(exc)
    return {"id": row[0], "message": body.message.strip(), "pod": POD_NAME,
            "trace_id": trace_id, "created_at": row[1].isoformat()}


@app.get("/healthz/startup")
def startup_probe():
    if _started.is_set():
        return {"status": "started"}
    return JSONResponse({"status": "starting"}, status_code=503)


@app.get("/healthz/liveness")
async def liveness_probe():
    # async: responde no proprio loop de eventos; se ele travar (deadlock), a sonda falha.
    return {"status": "alive"}


@app.get("/healthz/readiness")
def readiness_probe():
    try:
        db.ping()
    except Exception as exc:  # noqa: BLE001
        DB_UP.set(0)
        log.warning("readiness falhou: banco inacessivel", extra={"fields": {"error": str(exc).strip()}})
        return JSONResponse({"status": "not-ready", "db": str(exc).strip()}, status_code=503)
    DB_UP.set(1)
    return {"status": "ready", "db": "ok"}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


setup_tracing(app)
