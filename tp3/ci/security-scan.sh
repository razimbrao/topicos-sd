#!/usr/bin/env bash
# Estagio security-scan: Trivy na imagem recem-publicada, severidades
# CRITICAL e HIGH, relatorio em texto publicado como artefato da pipeline.
# Por padrao so informa; TRIVY_EXIT_CODE=1 faz vulnerabilidade CRITICAL quebrar o build.
source "$(dirname "$0")/env.sh"
mkdir -p reports
report=reports/trivy-report.txt

trivy image --quiet --insecure --image-src docker,remote \
  --severity CRITICAL,HIGH --format table --output "$report" \
  "${IMAGE}:${TAG}"
{
  echo
  echo "Imagem: ${IMAGE}:${TAG}   Data: $(date -Is)"
} >> "$report"
cat "$report"

if [[ "${TRIVY_EXIT_CODE:-0}" != "0" ]]; then
  trivy image --quiet --insecure --image-src docker,remote --skip-db-update \
    --severity CRITICAL --exit-code "${TRIVY_EXIT_CODE}" "${IMAGE}:${TAG}" >/dev/null
fi
