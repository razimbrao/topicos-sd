#!/usr/bin/env bash
# Aplica a stack de observabilidade (namespace monitoring) e os dashboards.
# Usado pelo Ansible (role telemetry) e pelo estagio deploy-k3s.
# Quando um ConfigMap "<app>-config" muda, reinicia o workload <app>.
set -euo pipefail
cd "$(dirname "$0")/.."

kubectl apply -f telemetry/manifests/00-namespace.yaml
if [[ -f k8s/secrets/grafana-admin.enc.yaml ]]; then
  sops --decrypt k8s/secrets/grafana-admin.enc.yaml | kubectl apply -f -
fi
kubectl -n monitoring create configmap grafana-dashboards \
  --from-file=telemetry/dashboards/ --dry-run=client -o yaml | kubectl apply -f -

out="$(kubectl apply -f telemetry/otel-collector.yaml -f telemetry/prometheus-rules.yaml -f telemetry/manifests/)"
echo "$out"

restart=()
while read -r cm; do
  case "$cm" in
    prometheus-rules) restart+=(deployment/prometheus) ;;
    *-config) app="${cm%-config}"
      for kind in deployment daemonset; do
        kubectl -n monitoring get "$kind/$app" >/dev/null 2>&1 && restart+=("$kind/$app")
      done ;;
  esac
done < <(echo "$out" | sed -n -E 's#^configmap/([a-z0-9-]+) configured$#\1#p')

for w in $(printf '%s\n' "${restart[@]:-}" | sort -u); do
  echo ">> configuracao mudou: reiniciando $w"
  kubectl -n monitoring rollout restart "$w"
done
echo "$out" | grep -qvE ' unchanged$' && echo "CHANGED" || true
