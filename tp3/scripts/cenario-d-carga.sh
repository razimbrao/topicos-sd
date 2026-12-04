#!/usr/bin/env bash
# Cenario D: trafego massivo com ApacheBench a partir do bastion (rede privada).
#   bash scripts/cenario-d-carga.sh [requisicoes] [concorrencia]
source "$(dirname "$0")/_comum.sh"
N=${1:-40000}; C=${2:-120}
kc "-n app get hpa backend"
echo ">>> $(ts) ab -n $N -c $C http://$VIP/info"
vm bastion "ab -q -n $N -c $C -s 10 http://$VIP/info 2>&1 | grep -E 'Complete|Failed|Non-2xx|Requests per|Time per request|50%|95%|99%'" &
A=$!
for i in $(seq 1 12); do sleep 10; echo "--- $(ts)"; kc "-n app get hpa backend --no-headers"; kc "-n app top pods 2>/dev/null"; done
wait $A
kc "-n app get pods -o wide"
echo "Painel: $GRAFANA (Error Budget 1 h, 'Saturacao', HPA, alertas CargaRejeitada/ErrorBudgetQueimaRapida)"
