# syntax=docker/dockerfile:1
# Build multi-etapa do backend do TP3.
#   deps    -> instala as dependencias em um virtualenv isolado
#   test    -> lint (ruff) + testes (pytest); usado pelo estagio lint-and-test da pipeline
#   runtime -> imagem final: so o venv e o codigo, usuario nao-root, sem pip/compiladores
ARG PYTHON_IMAGE=python:3.12-slim-bookworm

FROM ${PYTHON_IMAGE} AS deps
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
COPY requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt

FROM deps AS test
WORKDIR /src
COPY requirements-dev.txt requirements.txt ./
RUN pip install -r requirements-dev.txt
COPY pyproject.toml ./
COPY backend ./backend
COPY tests ./tests
RUN ruff check . && pytest

FROM ${PYTHON_IMAGE} AS runtime
# pip/setuptools nao sao necessarios em tempo de execucao (menos superficie no Trivy)
RUN pip uninstall -y pip setuptools wheel 2>/dev/null; \
    useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app
COPY --from=deps /opt/venv /opt/venv
WORKDIR /srv
COPY backend ./backend
# Bytecode gerado no build: com readOnlyRootFilesystem o Python nao consegue gravar .pyc
RUN rm -rf /opt/venv/lib/python3.12/site-packages/pip* /opt/venv/bin/pip* && \
    python -m compileall -q /srv/backend /opt/venv
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
ARG APP_VERSION=dev
ENV APP_VERSION=${APP_VERSION}
USER 10001:10001
EXPOSE 8000
ENTRYPOINT ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000", \
            "--no-access-log", "--timeout-graceful-shutdown", "10"]
