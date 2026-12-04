#!/usr/bin/env bash
# Variaveis comuns aos estagios. Funciona no GitLab CI, no GitHub Actions e no
# bootstrap feito pelo Ansible (que define TAG explicitamente).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

if [[ -z "${TAG:-}" ]]; then
  if [[ -n "${CI_COMMIT_SHORT_SHA:-}" ]]; then       # GitLab
    TAG="$CI_COMMIT_SHORT_SHA"
  elif [[ -n "${GITHUB_SHA:-}" ]]; then              # GitHub Actions
    TAG="${GITHUB_SHA:0:8}"                          # mesmo tamanho do CI_COMMIT_SHORT_SHA
  else
    TAG="$(git rev-parse --short=8 HEAD 2>/dev/null || date +%Y%m%d%H%M%S)"
  fi
fi
REGISTRY="${REGISTRY:-192.168.56.10:5000}"
IMAGE="${REGISTRY}/app/backend"
NAMESPACE="${NAMESPACE:-app}"
export TAG REGISTRY IMAGE NAMESPACE
echo ">> imagem: ${IMAGE}:${TAG}"
