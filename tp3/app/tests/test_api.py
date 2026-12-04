import datetime as dt
import json
import logging
import os

os.environ["OTEL_SDK_DISABLED"] = "true"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend import db, main  # noqa: E402
from backend.observability import JsonFormatter  # noqa: E402

NOW = dt.datetime(2026, 12, 10, 14, 0, tzinfo=dt.UTC)


class FakeDB:
    def __init__(self, fail=False):
        self.fail = fail
        self.rows = []

    def query(self, operation, sql, params=(), fetch="all"):
        if self.fail:
            raise RuntimeError('FATAL: password authentication failed for user "app"')
        if operation == "insert":
            self.rows.append((len(self.rows) + 1, params[0], params[1], NOW))
            return (len(self.rows), NOW)
        if operation == "count":
            return (len(self.rows),)
        if operation == "select":
            return list(reversed(self.rows))
        return (1,)


@pytest.fixture
def fake_db(monkeypatch):
    fake = FakeDB()
    monkeypatch.setattr(db, "query", fake.query)
    db._schema_ready.set()
    return fake


@pytest.fixture
def client(fake_db):
    with TestClient(main.app) as c:
        yield c


def metric(client, name, **labels):
    for line in client.get("/metrics").text.splitlines():
        if line.startswith(name + "{") and all(f'{k}="{v}"' in line for k, v in labels.items()):
            return float(line.rsplit(" ", 1)[1])
    return 0.0


def test_probes(client):
    assert client.get("/healthz/startup").status_code == 200
    assert client.get("/healthz/liveness").json() == {"status": "alive"}
    assert client.get("/healthz/readiness").json()["status"] == "ready"


def test_readiness_falha_sem_banco(client, fake_db):
    fake_db.fail = True
    r = client.get("/healthz/readiness")
    assert r.status_code == 503
    assert "password authentication failed" in r.json()["db"]


def test_grava_e_lista_registros(client):
    r = client.post("/records", json={"message": "game day"})
    assert r.status_code == 201
    assert r.json()["message"] == "game day"
    assert client.get("/records").json()[0]["message"] == "game day"
    assert client.get("/info").json()["records"] == 1


def test_valida_entrada(client):
    assert client.post("/records", json={"message": ""}).status_code == 422
    assert client.post("/records", json={}).status_code == 422


def test_metricas_red(client):
    before = metric(client, "http_requests_total", route="/info", status="200")
    client.get("/info")
    assert metric(client, "http_requests_total", route="/info", status="200") == before + 1
    assert metric(client, "http_request_duration_seconds_bucket", route="/info", le="0.2") >= 1


def test_erro_de_banco_vira_500_e_conta_no_error_budget(client, fake_db):
    before = metric(client, "http_requests_errors_total", route="/records", status="500")
    fake_db.fail = True
    r = client.get("/records")
    assert r.status_code == 500
    assert metric(client, "http_requests_errors_total", route="/records", status="500") == before + 1


def test_probes_nao_entram_no_sli(client):
    client.get("/healthz/liveness")
    assert metric(client, "http_requests_total", route="/healthz/liveness") == 0


def test_load_shedding(client, monkeypatch):
    monkeypatch.setattr(main, "MAX_IN_FLIGHT", 0)
    r = client.get("/info")
    assert r.status_code == 503
    assert r.headers["Retry-After"] == "1"


def test_log_json_tem_campos_obrigatorios():
    record = logging.LogRecord("backend", logging.ERROR, __file__, 1, "falhou", None, None)
    record.fields = {"status": 500}
    entry = json.loads(JsonFormatter().format(record))
    assert {"timestamp", "level", "service", "trace_id", "message"} <= entry.keys()
    assert entry["level"] == "ERROR"
    assert entry["status"] == 500


def test_log_json_carrega_trace_id_do_span_ativo(monkeypatch):
    from opentelemetry.sdk.trace import TracerProvider

    monkeypatch.setenv("OTEL_SDK_DISABLED", "false")

    tracer = TracerProvider().get_tracer("teste")
    with tracer.start_as_current_span("req") as span:
        record = logging.LogRecord("backend", logging.INFO, __file__, 1, "ok", None, None)
        entry = json.loads(JsonFormatter().format(record))
    assert entry["trace_id"] == format(span.get_span_context().trace_id, "032x")
