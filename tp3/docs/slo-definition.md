# SLIs, SLOs e Error Budget

Implementação: regras de gravação em [`telemetry/prometheus-rules.yaml`](../telemetry/prometheus-rules.yaml)
(grupo `tp3-sli`) e painel **TP3 - SRE** no Grafana (`http://192.168.56.254/grafana/d/tp3-sre`).

## Requisições válidas

Todas as requisições HTTP atendidas pelo backend, exceto as rotas de infraestrutura
`/healthz/*` (sondas do kubelet) e `/metrics` (coleta do Prometheus), que a aplicação não
contabiliza. Respostas `503` de *load shedding* (sobrecarga) **contam** como erro: o usuário
não foi atendido.

Métricas expostas pelo backend (`/metrics`):

| Métrica | Tipo | Labels |
|---|---|---|
| `http_requests_total` | counter | `method`, `route`, `status` |
| `http_requests_errors_total` | counter (só 5xx) | `method`, `route`, `status` |
| `http_request_duration_seconds` | histograma (buckets inclui 0,2 s) | `method`, `route` |
| `http_requests_in_flight`, `http_requests_shed_total` | gauge / counter | — |
| `db_query_duration_seconds` | histograma | `operation` |
| `db_up` | gauge | — |

## SLI de disponibilidade

$$
SLI_{disp} = \frac{\text{requisições com status} < 500}{\text{total de requisições}} \times 100
$$

```promql
# sli:availability:ratio_rate5m  (também ratio_rate1h e ratio_rate30d)
1 - (sum(rate(http_requests_errors_total{namespace="app"}[5m]))
     / sum(rate(http_requests_total{namespace="app"}[5m])))
```

## SLO de disponibilidade e Error Budget

- **SLO:** 99,5 % das requisições válidas sem 5xx no período letivo (janela de 30 dias).
- **Error Budget:** 0,5 % das requisições. Em 1 milhão de requisições, até 5 000 podem falhar.
- **Orçamento restante** (gauge do painel):

$$
EB_{restante} = 1 - \frac{1 - SLI_{disp}}{0{,}005}
$$

```promql
# slo:error_budget_remaining:ratio30d
1 - ((1 - sli:availability:ratio_rate30d) / 0.005)
```

100 % = nenhum erro; 0 % = orçamento esgotado; negativo = SLO violado. O painel mostra o
orçamento em duas janelas: **30 d** (o SLO formal; "30 dias" = desde o início da coleta,
se o Prometheus tiver menos histórico) e **1 h** (deixa a queima visível durante o Game Day).

- **Taxa de queima** (`slo:error_budget_burn_rate:5m`) = taxa de erro / 0,005. Taxa 1 consome
  o orçamento exatamente em 30 dias; o alerta `ErrorBudgetQueimaRapida` dispara com taxa
  > 14,4 em 5 min **e** em 1 h (consumiria 2 % do orçamento mensal por hora).

### Política do Error Budget

| Orçamento restante | Ação |
|---|---|
| > 50 % | Deploys normais pela pipeline |
| 25–50 % | Deploys só com revisão; priorizar correções de confiabilidade |
| < 25 % | Congelar funcionalidades; só correções e melhorias de confiabilidade |
| ≤ 0 % (`ErrorBudgetEsgotado`) | Congelamento total até o SLI voltar acima de 99,5 % na janela |

## SLO de latência

- **SLI:** fração das requisições válidas respondidas em menos de 200 ms.
- **SLO:** ≥ 95 % das requisições em < 200 ms (equivalente a **p95 < 200 ms**).

```promql
# sli:latency_under_200ms:ratio_rate5m
sum(rate(http_request_duration_seconds_bucket{namespace="app", le="0.2"}[5m]))
/ sum(rate(http_request_duration_seconds_count{namespace="app"}[5m]))

# sli:latency:p95_5m  (p50/p95/p99 de 1 min também gravados)
histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{namespace="app"}[5m])))
```

O bucket `le="0.2"` existe no histograma, então a fração abaixo de 200 ms é exata (não
interpolada).

## Indicador complementar: probe sintético pelo VIP

Quando nenhuma réplica está pronta (banco fora, Secret corrompido), o Nginx responde 502/503
sem passar pelo backend e a aplicação não registra o erro. Para isso o blackbox-exporter faz
`GET http://192.168.56.254/healthz/readiness` a cada 5 s:

```promql
# sli:probe_vip:ratio_rate5m
avg_over_time(probe_success{job="blackbox-vip"}[5m])
```

O painel mostra o probe ("Probe pelo VIP") ao lado do SLI, e o alerta `VIPIndisponivel`
dispara após 15 s de falha.

## Alertas (grupo `tp3-alerts`)

| Alerta | Condição | Cenário |
|---|---|---|
| `NoK3sNotReady` | nó com `Ready=false` por 15 s | A |
| `BackendReplicasIndisponiveis` | réplicas disponíveis < desejadas por 20 s | A |
| `BackendPodReiniciando` | reinício de container nos últimos 5 min | A |
| `LatenciaP95AcimaDoSLO` | p95 (1 min) > 200 ms por 30 s | B |
| `BancoLento` | p95 das consultas > 100 ms por 30 s | B |
| `BancoInacessivel` | TCP 5432 da VM 4 falha ou `db_up == 0` | B, C |
| `TaxaDeErros5xxAlta` | > 5 % de 5xx por 15 s | C, D |
| `ErrorBudgetQueimaRapida` | taxa de queima > 14,4 (5 min e 1 h) | D |
| `HPANoMaximo`, `CargaRejeitada` | HPA em 4 réplicas / 503 por sobrecarga | D |
| `ProxyFora` | `/nginx-health` de um proxy falha | E |
| `VIPIndisponivel` | probe pelo VIP falha por 15 s | todos |
