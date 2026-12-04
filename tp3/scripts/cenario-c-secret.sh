#!/usr/bin/env bash
# Cenario C: corrompe a senha no Secret db-credentials e depois faz a rotacao
# transparente a partir do arquivo SOPS (sem reiniciar Pods).
#   bash scripts/cenario-c-secret.sh            # corrompe
#   bash scripts/cenario-c-secret.sh restaurar  # reaplica o Secret do SOPS
source "$(dirname "$0")/_comum.sh"
if [ "${1:-}" = "restaurar" ]; then
  vm bastion "export SOPS_AGE_KEY_FILE=/secrets/age.key
    sops -d /tp3/k8s/secrets/db-credentials.enc.yaml | kubectl apply -f -"
  echo ">>> $(ts) Secret restaurado. O kubelet atualiza o arquivo montado em ate ~60 s e as"
  echo "    conexoes novas (renovadas a cada 30 s) ja usam a senha correta, sem reiniciar Pods."
  LOG=$(mktemp); sonda 90 "$LOG"; resumo "$LOG"; tail -3 "$LOG"; rm -f "$LOG"
  exit
fi
kc "-n app patch secret db-credentials -p '{\"data\":{\"DB_PASSWORD\":\"$(printf senha-errada | base64)\"}}'"
echo ">>> $(ts) Secret corrompido. Em ate ~90 s as conexoes novas falham com 'password authentication failed'."
LOG=$(mktemp); sonda 120 "$LOG"; resumo "$LOG"; rm -f "$LOG"
echo "Loki: {namespace=\"app\", level=\"ERROR\"} |= \"password authentication failed\""
