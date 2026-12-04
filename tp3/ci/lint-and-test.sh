#!/usr/bin/env bash
# Estagio lint-and-test: yamllint nos manifestos/playbooks, validacao dos
# manifestos contra o schema da API do cluster, ruff + pytest da aplicacao.
# Qualquer falha encerra a pipeline (set -e).
source "$(dirname "$0")/env.sh"

echo "== yamllint"
yamllint --strict -c .yamllint.yaml .

echo "== validacao dos manifestos (schema OpenAPI do K3s)"
if kubectl version --request-timeout=5s >/dev/null 2>&1; then
  kubectl apply --dry-run=client --validate=strict     -f k8s/base/ -f telemetry/manifests/ -f telemetry/otel-collector.yaml -f telemetry/prometheus-rules.yaml >/dev/null
  echo "manifestos validos"
else
  echo "AVISO: cluster inacessivel, validacao de schema pulada"
fi

echo "== regras de SLO/alertas (promtool check + test rules)"
work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT
mkdir -p "$work/rules"
python3 - "$work" <<'PY'
import sys, yaml
doc = yaml.safe_load(open("telemetry/prometheus-rules.yaml", encoding="utf-8"))
open(f"{sys.argv[1]}/rules/slo.yaml", "w", encoding="utf-8").write(doc["data"]["slo.yaml"])
PY
cp telemetry/tests/slo-test.yaml "$work/"
chmod -R a+rX "$work"   # o promtool roda como nobody dentro do container
docker run --rm -v "$work:/w" -w /w --entrypoint promtool prom/prometheus:v3.1.0 check rules rules/slo.yaml
docker run --rm -v "$work:/w" -w /w --entrypoint promtool prom/prometheus:v3.1.0 test rules slo-test.yaml

echo "== ruff + pytest (estagio 'test' do Dockerfile multi-etapa)"
# shellcheck disable=SC2046
docker build --target test --progress plain $(cache_args test) -t "backend-test:${TAG}" app/
docker rmi "backend-test:${TAG}" >/dev/null 2>&1 || true
