#!/usr/bin/env bash
# Cenario B: injeta latencia (tc netem) na interface privada da VM 4 ou tira a
# permissao de /var/lib/dados_persistentes, e gera trafego para o p95 subir.
#   bash scripts/cenario-b-latencia-db.sh [atraso_ms]   # padrao 250 ms
#   bash scripts/cenario-b-latencia-db.sh permissao
#   bash scripts/cenario-b-latencia-db.sh restaurar
source "$(dirname "$0")/_comum.sh"
case "${1:-250}" in
  restaurar)
    vm auxiliary "sudo tc qdisc del dev enp0s8 root 2>/dev/null; sudo chmod 755 /var/lib/dados_persistentes; tc qdisc show dev enp0s8"
    exit ;;
  permissao)
    vm auxiliary "sudo chmod 000 /var/lib/dados_persistentes && ls -ld /var/lib/dados_persistentes"
    echo "Escritas novas do PostgreSQL passam a falhar (POST /records -> 500)."
    for i in $(seq 1 20); do
      curl -s -o /dev/null -w "%{http_code} " -X POST -H 'Content-Type: application/json' \
        -d "{\"message\":\"cenario-b $i\"}" "http://$VIP/records"; sleep 0.5
    done; echo
    exit ;;
  *)
    delay=$1
    # So o trafego do PostgreSQL (porta 5432) sofre o atraso; VRRP/SSH seguem normais.
    vm auxiliary "sudo tc qdisc del dev enp0s8 root 2>/dev/null
      sudo tc qdisc add dev enp0s8 root handle 1: prio
      sudo tc qdisc add dev enp0s8 parent 1:3 handle 30: netem delay ${delay}ms 20ms
      sudo tc filter add dev enp0s8 parent 1:0 protocol ip u32 match ip sport 5432 0xffff flowid 1:3
      tc qdisc show dev enp0s8"
    echo ">>> $(ts) latencia de ${delay} ms nas respostas do PostgreSQL. Gerando trafego por 60 s..."
    LOG=$(mktemp); sonda 60 "$LOG" /records; resumo "$LOG"
    awk '{split($3,a,"="); s+=a[2]; n++} END {printf "latencia media pelo VIP: %.0f ms\n", 1000*s/n}' "$LOG"; rm -f "$LOG"
    echo "Tempo: abrir um trace lento -> span 'SELECT'/'INSERT' (db, peer 192.168.56.40) concentra o tempo."
    echo "Restaurar: bash scripts/cenario-b-latencia-db.sh restaurar" ;;
esac
