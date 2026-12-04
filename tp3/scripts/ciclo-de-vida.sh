#!/usr/bin/env bash
# Persistencia (secao 5): grava um registro, faz suspend/resume (ou halt/up) de
# todas as VMs e confere que o registro, as metricas e os logs continuam la.
#   bash scripts/ciclo-de-vida.sh [suspend|halt]
source "$(dirname "$0")/_comum.sh"
modo=${1:-suspend}
msg="persistencia-$(date +%s)"
curl -sf -X POST -H 'Content-Type: application/json' -d "{\"message\":\"$msg\"}" "http://$VIP/records"; echo
cd "$TP3_DIR/vagrant"
s=$SECONDS
if [ "$modo" = halt ]; then vagrant halt; vagrant up; else vagrant suspend; vagrant resume; fi
until curl -sf -m 2 "http://$VIP/healthz/readiness" >/dev/null; do sleep 1; done
echo ">>> API de volta pelo VIP em $((SECONDS - s)) s"
curl -s "http://$VIP/records?limit=1000" | grep -q "$msg" && echo "OK: registro '$msg' preservado" || echo "FALHA: registro perdido"
q='count_over_time(up{job="backend"}[2h])'
vm bastion "kubectl -n monitoring exec deploy/prometheus -- wget -qO- 'http://localhost:9090/api/v1/query?query=$q'" \
  | grep -q '"result":\[{' && echo "OK: historico do Prometheus acessivel"
vm bastion "kubectl -n monitoring exec deploy/loki -- wget -qO- 'http://localhost:3100/loki/api/v1/query_range?query=%7Bnamespace%3D%22app%22%7D&limit=1&since=2h'" \
  | grep -q '"values":\[\[' && echo "OK: logs antigos no Loki acessiveis"
