#!/usr/bin/env bash
# Funcoes comuns aos scripts do Game Day. Rodar no host, a partir de qualquer pasta.
set -uo pipefail
TP3_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VIP=${VIP:-192.168.56.254}
GRAFANA="http://${VIP}/grafana/d/tp3-sre"

# vagrant ssh <vm> -c <cmd> a partir de tp3/vagrant
vm() { (cd "$TP3_DIR/vagrant" && vagrant ssh "$1" -c "$2" 2>/dev/null); }
kc() { vm bastion "kubectl $*"; }
ts() { date +%T.%3N; }

# Sonda continua pelo VIP: imprime status HTTP e proxy de cada requisicao.
sonda() { # sonda <segundos> <arquivo-log> [rota]
  local end=$((SECONDS + $1)) log=$2 rota=${3:-/info}
  while [ $SECONDS -lt "$end" ]; do
    out=$(curl -s -o /dev/null -D - --max-time 2 -w 'HTTP=%{http_code} t=%{time_total}' "http://$VIP$rota" | tr -d '\r')
    proxy=$(printf '%s' "$out" | awk -F': ' 'tolower($1)=="x-proxy"{print $2}')
    echo "$(ts) $(printf '%s' "$out" | grep -o 'HTTP=.*') proxy=${proxy:--}" >> "$log"
    sleep 0.3
  done
}
resumo() { # resumo <arquivo-log>
  echo "Requisicoes: $(wc -l < "$1") | falhas: $(grep -vc 'HTTP=200' "$1")"
  grep -o 'HTTP=[0-9]*' "$1" | sort | uniq -c
}
