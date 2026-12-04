"""Gera telemetry/dashboards/tp3-sre.json. Uso: python telemetry/gerar_dashboard.py telemetry/dashboards/tp3-sre.json"""
import json
import sys

P = {"type": "prometheus", "uid": "prometheus"}
L = {"type": "loki", "uid": "loki"}
T = {"type": "tempo", "uid": "tempo"}

panels = []
pid = 0


def nid():
    global pid
    pid += 1
    return pid


def row(title, y):
    panels.append({"type": "row", "title": title, "id": nid(), "collapsed": False,
                   "gridPos": {"h": 1, "w": 24, "x": 0, "y": y}, "panels": []})


def tgt(expr, legend="", ref="A", instant=False):
    t = {"datasource": P, "expr": expr, "legendFormat": legend, "refId": ref}
    if instant:
        t["instant"] = True
        t["range"] = False
    return t


def thresholds(steps):
    return {"mode": "absolute", "steps": [{"color": c, "value": v} for c, v in steps]}


def stat(title, expr, x, y, w=4, h=4, unit="none", steps=None, desc="", mappings=None, decimals=None,
         legend="", text_mode="value"):
    fc = {"unit": unit, "thresholds": thresholds(steps or [("green", None)]), "color": {"mode": "thresholds"}}
    if mappings:
        fc["mappings"] = mappings
    if decimals is not None:
        fc["decimals"] = decimals
    panels.append({
        "type": "stat", "title": title, "id": nid(), "description": desc, "datasource": P,
        "gridPos": {"h": h, "w": w, "x": x, "y": y},
        "targets": [tgt(expr, legend, instant=True)],
        "fieldConfig": {"defaults": fc, "overrides": []},
        "options": {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                    "colorMode": "background", "graphMode": "none", "textMode": text_mode,
                    "justifyMode": "center", "orientation": "auto"},
    })


def gauge(title, expr, x, y, w=4, h=8, desc=""):
    panels.append({
        "type": "gauge", "title": title, "id": nid(), "description": desc, "datasource": P,
        "gridPos": {"h": h, "w": w, "x": x, "y": y},
        "targets": [tgt(expr, instant=True)],
        "fieldConfig": {"defaults": {
            "unit": "percentunit", "min": 0, "max": 1, "decimals": 1,
            "thresholds": thresholds([("red", None), ("orange", 0.25), ("yellow", 0.5), ("green", 0.75)]),
            "color": {"mode": "thresholds"}}, "overrides": []},
        "options": {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                    "showThresholdMarkers": True, "showThresholdLabels": False},
    })


def ts(title, targets, x, y, w=12, h=8, unit="none", desc="", stack=False, overrides=None, threshold=None,
       minv=None, maxv=None):
    custom = {"drawStyle": "line", "lineWidth": 2, "fillOpacity": 10, "showPoints": "never",
              "spanNulls": False, "stacking": {"mode": "normal" if stack else "none", "group": "A"}}
    fc = {"unit": unit, "custom": custom, "color": {"mode": "palette-classic"}}
    if threshold is not None:
        custom["thresholdsStyle"] = {"mode": "dashed"}
        fc["thresholds"] = thresholds([("green", None), ("red", threshold)])
    if minv is not None:
        fc["min"] = minv
    if maxv is not None:
        fc["max"] = maxv
    panels.append({
        "type": "timeseries", "title": title, "id": nid(), "description": desc, "datasource": P,
        "gridPos": {"h": h, "w": w, "x": x, "y": y}, "targets": targets,
        "fieldConfig": {"defaults": fc, "overrides": overrides or []},
        "options": {"legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
                    "tooltip": {"mode": "multi", "sort": "desc"}},
    })


UPDOWN = [{"type": "value", "options": {"0": {"text": "DOWN", "color": "red"},
                                         "1": {"text": "UP", "color": "green"}}}]

# ---------------------------------------------------------------- Status
y = 0
row("Status do servico (Green Status) e SLOs", y)
y += 1
gauge("Error Budget restante (30 d)", "slo:error_budget_remaining:ratio30d", 0, y,
      desc="1 - (taxa de erro observada / 0,5%). Periodo letivo: 30 dias (ou desde o inicio da coleta).")
gauge("Error Budget restante (1 h)", "slo:error_budget_remaining:ratio1h", 4, y,
      desc="Mesma conta numa janela de 1 h: mostra a queima durante o Game Day.")
stat("Disponibilidade (5 min)", "sli:availability:ratio_rate5m", 8, y, unit="percentunit", decimals=2,
     steps=[("red", None), ("green", 0.995)], desc="SLI = respostas < 500 / total. SLO: 99,5%.")
stat("Latencia p95 (5 min)", "sli:latency:p95_5m", 12, y, unit="s",
     steps=[("green", None), ("red", 0.2)], desc="SLO: p95 < 200 ms")
stat("Req. < 200 ms (5 min)", "sli:latency_under_200ms:ratio_rate5m", 16, y, unit="percentunit", decimals=1,
     steps=[("red", None), ("green", 0.95)], desc="SLO de latencia: >= 95% abaixo de 200 ms")
stat("Probe pelo VIP", 'probe_success{job="blackbox-vip"}', 20, y, mappings=UPDOWN,
     steps=[("red", None), ("green", 1)], desc="GET http://192.168.56.254/healthz/readiness a cada 5 s")
y += 4
stat("Replicas prontas", 'kube_deployment_status_replicas_available{deployment="backend-deployment"}',
     8, y, steps=[("red", None), ("orange", 1), ("green", 2)])
stat("Banco (VM 4)", 'probe_success{job="blackbox-db"}', 12, y, mappings=UPDOWN,
     steps=[("red", None), ("green", 1)], desc="TCP 192.168.56.40:5432")
stat("VIP com", 'max by (proxy) (tp3_vrrp_master) == 1', 16, y, legend="{{proxy}}", text_mode="name",
     steps=[("blue", None)], desc="Proxy que e MASTER VRRP (segura 192.168.56.254)")
stat("Alertas disparados", 'count(ALERTS{alertstate="firing"}) or vector(0)', 20, y,
     steps=[("green", None), ("red", 1)])
y += 4
panels.append({
    "type": "table", "title": "Alertas ativos (Prometheus)", "id": nid(), "datasource": P,
    "gridPos": {"h": 6, "w": 24, "x": 0, "y": y},
    "targets": [dict(tgt('ALERTS{alertstate=~"firing|pending"}', instant=True), format="table")],
    "transformations": [{"id": "organize", "options": {
        "excludeByName": {"Time": True, "Value": True, "__name__": True},
        "indexByName": {"alertstate": 0, "alertname": 1, "severity": 2, "cenario": 3}}}],
    "fieldConfig": {"defaults": {}, "overrides": [{
        "matcher": {"id": "byName", "options": "alertstate"},
        "properties": [{"id": "custom.cellOptions", "value": {"type": "color-background"}},
                       {"id": "mappings", "value": [{"type": "value", "options": {
                           "firing": {"color": "red", "text": "FIRING"},
                           "pending": {"color": "orange", "text": "PENDING"}}}]}]}]},
    "options": {"showHeader": True},
})
y += 6

# ---------------------------------------------------------------- RED
row("Metodo RED (aplicacao)", y)
y += 1
ts("Rate - requisicoes/s por status", [tgt('sum by (status) (rate(http_requests_total{namespace="app"}[1m]))',
                                          "{{status}}")], 0, y, unit="reqps", stack=True)
ts("Errors - % de respostas 5xx", [
    tgt('sli:http_errors:rate1m / sli:http_requests:rate1m', "% 5xx"),
    tgt('sum by (route, status) (rate(http_requests_errors_total{namespace="app"}[1m]))', "{{route}} {{status}} (req/s)", "B"),
], 12, y, unit="percentunit", threshold=0.005,
   overrides=[{"matcher": {"id": "byFrameRefID", "options": "B"},
               "properties": [{"id": "unit", "value": "reqps"}, {"id": "custom.axisPlacement", "value": "right"}]}])
y += 8
ts("Duration - latencia p50 / p95 / p99", [
    tgt("sli:latency:p50_1m", "p50"), tgt("sli:latency:p95_1m", "p95", "B"), tgt("sli:latency:p99_1m", "p99", "C"),
], 0, y, unit="s", threshold=0.2, desc="Linha tracejada: SLO de 200 ms")
ts("Latencia das consultas ao PostgreSQL (VM 4) - p95 por operacao", [
    tgt('histogram_quantile(0.95, sum by (le, operation) (rate(db_query_duration_seconds_bucket{namespace="app"}[1m])))',
        "{{operation}}"),
], 12, y, unit="s", desc="Sobe junto com o p95 da API no Cenario B (tc netem na VM 4)")
y += 8
ts("Queima do Error Budget (taxa de erro vs. orcamento de 0,5%)", [
    tgt("1 - sli:availability:ratio_rate5m", "taxa de erro (5 min)"),
    tgt("vector(0.005)", "orcamento (0,5%)", "B"),
], 0, y, unit="percentunit")
ts("Saturacao - em processamento, rejeitadas (503) e throttling de CPU", [
    tgt('sum by (pod) (http_requests_in_flight{namespace="app"})', "em voo {{pod}}"),
    tgt('sum(rate(http_requests_shed_total{namespace="app"}[1m]))', "rejeitadas/s", "B"),
    tgt('sum by (pod) (rate(container_cpu_cfs_throttled_periods_total{namespace="app", container="backend"}[1m]))'
        ' / sum by (pod) (rate(container_cpu_cfs_periods_total{namespace="app", container="backend"}[1m]))',
        "throttling {{pod}}", "C"),
], 12, y)
y += 8

# ---------------------------------------------------------------- Infra
row("Infraestrutura (K3s, nos, HPA)", y)
y += 1
ts("Pods do backend por no", [tgt('count by (node) (kube_pod_info{namespace="app", created_by_kind="ReplicaSet"})',
                                  "{{node}}")], 0, y, w=8, stack=True)
ts("Nos Ready", [tgt('kube_node_status_condition{condition="Ready", status="true"}', "{{node}}")],
   8, y, w=8, minv=0, maxv=1)
ts("HPA - replicas atuais / desejadas", [
    tgt('kube_horizontalpodautoscaler_status_current_replicas{namespace="app"}', "atuais"),
    tgt('kube_horizontalpodautoscaler_status_desired_replicas{namespace="app"}', "desejadas", "B"),
    tgt('kube_horizontalpodautoscaler_spec_max_replicas{namespace="app"}', "maximo", "C"),
], 16, y, w=8)
y += 8
ts("CPU por Pod do backend (cores)", [
    tgt('sum by (pod) (rate(container_cpu_usage_seconds_total{namespace="app", container="backend"}[1m]))', "{{pod}}"),
], 0, y, w=8)
ts("CPU das VMs", [
    tgt('1 - avg by (node) (rate(node_cpu_seconds_total{mode="idle"}[1m]))', "{{node}}"),
], 8, y, w=8, unit="percentunit", minv=0, maxv=1)
ts("Memoria disponivel das VMs", [
    tgt("node_memory_MemAvailable_bytes", "{{node}}"),
], 16, y, w=8, unit="bytes")
y += 8

# ---------------------------------------------------------------- Logs e traces
row("Logs (Loki) e traces (Tempo)", y)
y += 1
panels.append({
    "type": "timeseries", "title": "Logs do namespace app por nivel", "id": nid(), "datasource": L,
    "gridPos": {"h": 8, "w": 8, "x": 0, "y": y},
    "targets": [{"datasource": L, "refId": "A", "expr": 'sum by (level) (count_over_time({namespace="app"}[1m]))',
                 "legendFormat": "{{level}}"}],
    "fieldConfig": {"defaults": {"custom": {"drawStyle": "bars", "fillOpacity": 60,
                                            "stacking": {"mode": "normal", "group": "A"}}}, "overrides": [
        {"matcher": {"id": "byName", "options": "ERROR"}, "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": "red"}}]},
        {"matcher": {"id": "byName", "options": "WARN"}, "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": "orange"}}]},
        {"matcher": {"id": "byName", "options": "INFO"}, "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": "green"}}]}]},
    "options": {"legend": {"displayMode": "list", "placement": "bottom", "showLegend": True}},
})
panels.append({
    "type": "logs", "title": "Erros e avisos da aplicacao (clique no TraceID para abrir no Tempo)", "id": nid(),
    "datasource": L, "gridPos": {"h": 8, "w": 16, "x": 8, "y": y},
    "targets": [{"datasource": L, "refId": "A", "expr": '{namespace="app", level=~"ERROR|WARN"}'}],
    "options": {"showTime": True, "wrapLogMessage": True, "sortOrder": "Descending", "enableLogDetails": True,
                "prettifyLogMessage": False, "dedupStrategy": "none"},
})
y += 8
panels.append({
    "type": "table", "title": "Traces mais lentos que 200 ms (Tempo, TraceQL)", "id": nid(), "datasource": T,
    "gridPos": {"h": 8, "w": 24, "x": 0, "y": y},
    "targets": [{"datasource": T, "refId": "A", "queryType": "traceql", "limit": 20, "tableType": "traces",
                 "query": '{resource.service.name="backend" && duration > 200ms}'}],
    "options": {"showHeader": True},
})

dash = {
    "uid": "tp3-sre", "title": "TP3 - SRE: SLOs, RED, Logs e Traces",
    "tags": ["tp3", "sre", "slo"], "timezone": "browser", "schemaVersion": 39, "version": 1,
    "refresh": "10s", "time": {"from": "now-30m", "to": "now"}, "editable": False,
    "graphTooltip": 1, "panels": panels, "templating": {"list": []}, "annotations": {"list": []},
    "links": [{"title": "Explore (Loki)", "type": "link", "url": "/grafana/explore", "targetBlank": True}],
}
with open(sys.argv[1], "w", encoding="utf-8", newline="\n") as f:
    json.dump(dash, f, indent=2, ensure_ascii=False)
    f.write("\n")
print(len(panels), "paineis")
