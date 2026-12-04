#!/usr/bin/env bash
# Estagio deploy-k3s: troca a tag da imagem no deployment.yaml pelo hash do
# commit, aplica Secrets (decifrados pelo SOPS) e manifestos, e espera o rollout.
# Se o rollout nao completar em 60 s, desfaz para a versao anterior.
source "$(dirname "$0")/env.sh"

manifests=k8s/base
if [[ "${CI:-}" != "true" ]]; then
  # Fora da pipeline (bootstrap pelo Ansible) nao altera o arquivo versionado.
  manifests="$(mktemp -d)"
  cp k8s/base/*.yaml "$manifests/"
  trap 'rm -rf "$manifests"' EXIT
fi
sed -i -E "s#^([[:space:]]*image:[[:space:]]*).*/app/backend:.*#\1${IMAGE}:${TAG}#" "$manifests/deployment.yaml"
grep -n "image:" "$manifests/deployment.yaml"

kubectl apply -f "$manifests/00-namespace.yaml"
# Observabilidade versionada junto: dashboards, regras e coletores tambem sao entregues pela pipeline.
bash ci/deploy-telemetry.sh
for f in k8s/secrets/*.enc.yaml; do
  echo ">> secret $(basename "$f")"
  sops --decrypt "$f" | kubectl apply -f -
done

kubectl apply -f "$manifests/"
if ! kubectl -n "$NAMESPACE" rollout status deployment/backend-deployment --timeout="${ROLLOUT_TIMEOUT:-60s}"; then
  echo "ERRO: rollout nao concluiu em ${ROLLOUT_TIMEOUT:-60s}; desfazendo para a revisao anterior" >&2
  kubectl -n "$NAMESPACE" describe pods -l app=backend | tail -40 >&2 || true
  kubectl -n "$NAMESPACE" rollout undo deployment/backend-deployment
  kubectl -n "$NAMESPACE" rollout status deployment/backend-deployment --timeout=90s || true
  exit 1
fi
kubectl -n "$NAMESPACE" get pods -l app=backend -o wide
