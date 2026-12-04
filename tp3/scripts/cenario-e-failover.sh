#!/usr/bin/env bash
# Cenario E: derruba o Nginx (ou o Keepalived) do bastion (MASTER) e mede quanto
# tempo a VM 4 (BACKUP) leva para assumir o VIP, com consultas continuas.
#   bash scripts/cenario-e-failover.sh [nginx|keepalived]
source "$(dirname "$0")/_comum.sh"
svc=${1:-nginx}
LOG=$(mktemp)
sonda 30 "$LOG" & S=$!
sleep 5
t0=$(date +%s.%N); echo ">>> $(ts) parando $svc no bastion"
vm bastion "sudo systemctl stop $svc"
until vm auxiliary "ip -4 addr show enp0s8 | grep -q $VIP"; do sleep 0.2; done
echo ">>> $(ts) VIP na VM 4 (medido via ssh: $(awk -v a="$(date +%s.%N)" -v b="$t0" 'BEGIN{printf "%.2f", a-b}') s, inclui a latencia do vagrant ssh)"
vm auxiliary "journalctl -u keepalived --since '-1 min' --no-pager | grep -E 'Entering|MASTER' | tail -2"
sleep 8
echo ">>> $(ts) religando $svc no bastion (VIP volta ao MASTER)"
vm bastion "sudo systemctl start $svc"
wait $S
resumo "$LOG"; echo "Respostas por proxy:"; grep -o 'proxy=[a-z-]*' "$LOG" | sort | uniq -c
rm -f "$LOG"
