"""Acesso ao PostgreSQL da VM 4.

A senha e lida do arquivo montado a partir do Secret do Kubernetes a cada conexao
nova. As conexoes vivem no maximo DB_CONN_MAX_AGE segundos; assim, quando o Secret
e corrigido (rotacao), o kubelet atualiza o arquivo e as proximas conexoes ja usam
a credencial nova, sem reiniciar o Pod.
"""

import logging
import os
import queue
import threading
import time
from contextlib import contextmanager

import psycopg2

from .observability import DB_DURATION

log = logging.getLogger("backend.db")

MAX_AGE = float(os.getenv("DB_CONN_MAX_AGE", "30"))
POOL_SIZE = int(os.getenv("DB_POOL_SIZE", "8"))

_pool: queue.LifoQueue = queue.LifoQueue(maxsize=POOL_SIZE)
_schema_ready = threading.Event()


def _password() -> str:
    path = os.getenv("DB_PASSWORD_FILE", "/etc/secrets/db/DB_PASSWORD")
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except FileNotFoundError:
        return os.getenv("DB_PASSWORD", "")


def _connect():
    conn = psycopg2.connect(
        host=os.getenv("DB_HOST", "192.168.56.40"),
        port=int(os.getenv("DB_PORT", "5432")),
        dbname=os.getenv("DB_NAME", "app"),
        user=os.getenv("DB_USER", "app"),
        password=_password(),
        connect_timeout=int(os.getenv("DB_CONNECT_TIMEOUT", "3")),
        # Uma consulta presa no banco nao segura a requisicao indefinidamente.
        options=f"-c statement_timeout={os.getenv('DB_STATEMENT_TIMEOUT_MS', '5000')}",
        application_name=os.getenv("POD_NAME", "backend"),
    )
    conn.autocommit = True
    return conn


@contextmanager
def connection():
    """Empresta uma conexao do pool (pares conexao/instante de criacao)."""
    conn = born = None
    while conn is None:
        try:
            candidate, created = _pool.get_nowait()
        except queue.Empty:
            conn, born = _connect(), time.monotonic()
            break
        if candidate.closed or time.monotonic() - created > MAX_AGE:
            candidate.close()
            continue
        conn, born = candidate, created
    ok = False
    try:
        yield conn
        ok = True
    finally:
        if ok and not conn.closed:
            try:
                _pool.put_nowait((conn, born))
            except queue.Full:
                conn.close()
        else:
            conn.close()


def query(operation: str, sql: str, params: tuple = (), fetch: str = "all"):
    """Executa uma consulta medindo a latencia (metrica db_query_duration_seconds)."""
    start = time.perf_counter()
    try:
        with connection() as conn, conn.cursor() as cur:
            cur.execute(sql, params)
            if fetch == "one":
                return cur.fetchone()
            if fetch == "all":
                return cur.fetchall()
            return None
    finally:
        DB_DURATION.labels(operation).observe(time.perf_counter() - start)


def ensure_schema() -> None:
    if _schema_ready.is_set():
        return
    query("schema", """CREATE TABLE IF NOT EXISTS records (
        id SERIAL PRIMARY KEY,
        message TEXT NOT NULL,
        pod TEXT NOT NULL,
        trace_id TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now())""", fetch="none")
    _schema_ready.set()
    log.info("schema do banco pronto")


def ping() -> None:
    query("ping", "SELECT 1", fetch="one")
    ensure_schema()
