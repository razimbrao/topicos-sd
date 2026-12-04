#!/usr/bin/env bash
# Cenario A: para o k3s-agent na VM 3 (ou apaga os Pods) e acompanha a
# recriacao dos Pods do backend no k3s-master.
#   bash scripts/cenario-a-no-worker.sh          # derruba o no worker
#   bash scripts/cenario-a-no-worker.sh pods     # apaga os Pods do backend
#   bash scripts/cenario-a-no-worker.sh restaurar
source "$(dirname "$0")/_comum.sh"
case "${1:-no}" in
  restaurar)
    vm k3s-worker "sudo systemctl start k3s-agent"
    kc "wait --for=condition=Ready node/k3s-worker --timeout=120s"
    kc "-n app rollout restart deployment/backend-deployment"   # devolve os Pods ao worker (afinidade)
    kc "-n app rollout status deployment/backend-deployment --timeout=120s"
    exit ;;
  pods)
    echo ">>> $(ts) apagando os Pods do backend"
    kc "-n app delete pod -l app=backend --wait=false"
    kc "-n app get pods -o wide -w --request-timeout=30s" | head -20
    exit ;;
esac
LOG=$(mktemp)
sonda 150 "$LOG" & S=$!
echo ">>> $(ts) parando o k3s-agent no k3s-worker"
vm k3s-worker "sudo systemctl stop k3s-agent"
for i in $(seq 1 14); do
  sleep 10
  echo "--- $(ts) (+$((i*10)) s)"
  kc "get nodes --no-headers" ; kc "-n app get pods -o wide --no-headers"
done
wait $S; resumo "$LOG"; rm -f "$LOG"
echo "Painel: $GRAFANA (alertas NoK3sNotReady / BackendReplicasIndisponiveis)"
echo "Restaurar: bash scripts/cenario-a-no-worker.sh restaurar"
