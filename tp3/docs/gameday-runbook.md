# Runbook do Game Day (on-call SRE)

Ponto de partida de todo incidente: painel **TP3 - SRE**
(`http://192.168.56.254/grafana/d/tp3-sre`, atualiza a cada 10 s). A tabela "Alertas ativos"
indica o cenário provável (label `cenario`). Investigar em seguida no **Explore**:
Loki para logs, Tempo para traces.

Comandos `kubectl` rodam no bastion: `cd tp3/vagrant && vagrant ssh bastion`.

## 0. Apresentação inicial (Green Status)

1. GitHub → Actions → `tp3-pipeline`: última execução verde nos 4 estágios; artefato
   `trivy-report`. (Para mostrar ao vivo: commit na `main` ou "Run workflow".)
2. Painel: Error Budget próximo de 100 %, disponibilidade ≥ 99,5 %, p95 < 200 ms,
   Probe pelo VIP = UP, Banco = UP, 2 réplicas, "VIP com" = bastion, 0 alertas.
3. Tráfego pelo VIP:
   ```bash
   curl -i http://192.168.56.254/info      # cabeçalhos X-Proxy e X-Trace-Id
   ```
   Copiar o `X-Trace-Id` (gerado pelo Nginx) e abri-lo no Tempo: span `GET /info` → span `SELECT` na VM 4.

## Consultas úteis

| Objetivo | Onde | Consulta |
|---|---|---|
| Erros da aplicação | Loki | `{namespace="app", level="ERROR"}` |
| Erros de banco com trace | Loki | `{namespace="app"} \| json \| error_type != ""` |
| Requisições lentas | Loki | `{namespace="app"} \| json \| duration_ms > 200` |
| Logs de um trace | Loki | `{namespace="app"} \|= "<trace_id>"` |
| Traces lentos | Tempo (TraceQL) | `{resource.service.name="backend" && duration > 200ms}` |
| Spans de banco lentos | Tempo (TraceQL) | `{span.db.system="postgresql" && duration > 100ms}` |
| Spans com erro | Tempo (TraceQL) | `{resource.service.name="backend" && status = error}` |
| Pods por nó | Prometheus | `count by (node) (kube_pod_info{namespace="app"})` |

---

## Cenário A — Queda do nó worker / exclusão de Pods

**Sintomas:** alertas `NoK3sNotReady` (k3s-worker) e `BackendReplicasIndisponiveis`;
painel "Nós Ready" com k3s-worker em 0; "Pods do backend por nó" migrando para k3s-master;
"Réplicas prontas" cai e volta. Exclusão de Pods: `BackendReplicasIndisponiveis` por poucos
segundos e Pods novos com outro nome.

**Diagnóstico:** Prometheus `kube_node_status_condition{condition="Ready",status="true"}`;
Loki `{job="node-syslog", node="k3s-worker"}` mostra o `k3s-agent` parando.

**Explicação:** o kubelet do worker para de renovar o *lease*; com
`node-monitor-grace-period=20s` o nó vira NotReady em ~20 s e recebe o taint `unreachable`.
Os Pods da API toleram o taint por apenas 20 s (padrão: 300 s) e são despejados; o
ReplicaSet cria substitutos no k3s-master (a afinidade com o worker é só preferência), que
baixa a imagem do registry do bastion. Enquanto isso o Nginx tira o NodePort do worker do
upstream (`max_fails`) e o Service só tem endpoints prontos. Exclusão de Pods: o ReplicaSet
recria na hora.

**Mitigação (automática):** nada a fazer além de acompanhar. Para voltar ao normal:
```bash
sudo systemctl start k3s-agent                       # na VM 3
kubectl -n app rollout restart deployment/backend-deployment   # devolve Pods ao worker
```
Script: `bash scripts/cenario-a-no-worker.sh [pods|restaurar]`.

## Cenário B — Latência ou erro no banco (VM 4)

**Sintomas:** `LatenciaP95AcimaDoSLO` e `BancoLento`; "Duration" p95/p99 acima da linha de
200 ms; "Latência das consultas ao PostgreSQL" sobe junto; Error Budget **não** cai (só
latência). Variante de permissão: `TaxaDeErros5xxAlta` em `POST /records`.

**Diagnóstico (isolar a VM 4):**
1. Tempo → TraceQL `{resource.service.name="backend" && duration > 200ms}` → abrir um trace:
   o span `GET /records` dura ~X ms e **quase todo o tempo está no span filho do banco**
   (`SELECT`/`INSERT`, `net.peer.name=192.168.56.40`). O tempo próprio do backend é pequeno.
2. Prometheus: `sli:db_latency:p95_1m` alto e `probe_duration_seconds{job="blackbox-db"}`
   mais alto que o normal — o atraso existe na rede até a VM 4, não no cluster.
3. Na VM 4: `tc qdisc show dev enp0s8` mostra `netem delay`. Permissão:
   `ls -ld /var/lib/dados_persistentes` e `journalctl -u tp3-postgres` com
   `Permission denied`; Loki `{namespace="app", level="ERROR"} |= "Permission denied"`.

**Mitigação:**
```bash
sudo tc qdisc del dev enp0s8 root                     # na VM 4: remove a latência
sudo chmod 755 /var/lib/dados_persistentes            # na VM 4: restaura a permissão
```
Script: `bash scripts/cenario-b-latencia-db.sh [ms|permissao|restaurar]`.

## Cenário C — Credencial corrompida no Secret

**Sintomas:** em até ~90 s (propagação do Secret + renovação das conexões a cada 30 s),
`BancoInacessivel` (`db_up=0`), Error Budget caindo; a readiness falha e os Pods saem do
Service (Probe pelo VIP = DOWN → `VIPIndisponivel`, `BackendReplicasIndisponiveis`). Os Pods
**não** reiniciam (liveness OK). Os primeiros erros são `500` da aplicação; depois que a
readiness tira os Pods do Service, o Nginx responde `502` — por isso `TaxaDeErros5xxAlta`
(métrica da aplicação) pode nem chegar a disparar: o sinal forte é o VIP + `db_up`.

**Diagnóstico:** Loki
```
{namespace="app", level="ERROR"} |= "password authentication failed"
```
Os logs JSON trazem `error_type=OperationalError`, `status=500` e o `trace_id` (link para o
Tempo, onde o span de conexão aparece com erro). Confirmar no bastion:
`kubectl -n app get secret db-credentials -o jsonpath='{.metadata.managedFields[*].manager}'`
mostra quem alterou o Secret (ex.: `kubectl-patch`).

**Mitigação (rotação transparente):** reaplicar o Secret a partir da fonte versionada:
```bash
export SOPS_AGE_KEY_FILE=/secrets/age.key
sops -d /tp3/k8s/secrets/db-credentials.enc.yaml | kubectl apply -f -
```
O kubelet atualiza o arquivo montado (≤ 60 s); conexões novas usam a senha correta; a
readiness volta e os Pods retornam ao Service. Sem `rollout restart`.
(Rotação de verdade = trocar a senha no arquivo SOPS — `sops k8s/secrets/db-credentials.enc.yaml` —,
commit, `vagrant provision bastion` para aplicar no PostgreSQL e a pipeline para o cluster.)
Script: `bash scripts/cenario-c-secret.sh [restaurar]`.

## Cenário D — Saturação de carga e queima do Error Budget

**Sintomas:** "Rate" dispara; CPU dos Pods no limite (500m) e *throttling*; HPA sobe de 2
para até 4 réplicas (`HPANoMaximo`); p95 sobe; respostas `503` de *load shedding*
(`CargaRejeitada`) e `ErrorBudgetQueimaRapida`; gauge "Error Budget (1 h)" cai.

**Diagnóstico:** painel "Saturação" (em voo, rejeitadas/s, throttling), "HPA", Loki
`{namespace="app", level="WARN"} |= "sobrecarga"`; `kubectl -n app get hpa,pods -o wide` e
`kubectl top pods -n app`.

**Explicação:** cada Pod aceita até 40 requisições simultâneas (`MAX_IN_FLIGHT`); acima disso
responde 503 imediatamente em vez de enfileirar — protege a latência de quem é atendido e
torna a saturação visível. O HPA (alvo 60 % de CPU do request) adiciona réplicas em ~30–60 s
(metrics-server); o limite de CPU de cada Pod impede que um Pod derrube o nó.

**Mitigação:** a carga termina sozinha (ab); o HPA reduz para 2 réplicas após 2 min. Se
precisar de mais capacidade: `kubectl -n app patch hpa backend -p '{"spec":{"maxReplicas":6}}'`.
Script: `bash scripts/cenario-d-carga.sh [requisicoes] [concorrencia]`.

## Cenário E — Failover do proxy (Keepalived)

**Sintomas:** `ProxyFora{proxy="bastion"}`; "VIP com" muda para `auxiliary`; Probe pelo VIP
continua UP; respostas com `X-Proxy: auxiliary`.

**Diagnóstico:** Prometheus `tp3_vrrp_master` e `tp3_vrrp_last_transition_seconds`
(escritos pelo script `notify` do Keepalived); na VM 4 `ip -4 addr show enp0s8` mostra o VIP;
`journalctl -u keepalived` → `Entering MASTER STATE`.

**Explicação:** o `check_nginx.sh` roda a cada 1 s no bastion; Nginx parado → instância em
FAULT, VIP liberado e prioridade 0 anunciada → a VM 4 vira MASTER imediatamente (~1 s, abaixo
dos 3 s exigidos). Parar o Keepalived do bastion tem o mesmo efeito (o BACKUP deixa de receber
anúncios e assume após ~3 × advert_int). Ao religar, o bastion (prioridade 101) retoma o VIP.

**Mitigação:** `sudo systemctl start nginx` (ou `keepalived`) no bastion.
Script: `bash scripts/cenario-e-failover.sh [nginx|keepalived]`.

---

## Persistência (suspend/resume)

`bash scripts/ciclo-de-vida.sh [suspend|halt]`: grava um registro, suspende e retoma todas as
VMs e confere o registro no banco, o histórico no Prometheus e logs antigos no Loki.

## Resultados do ensaio (04/12/2026, ambiente local)

| Teste | Resultado medido |
|---|---|
| Pipeline (4 estágios no bastion) | todos passaram; deploy 34–40 s; redeploy com tag nova sem nenhuma falha pelo VIP |
| Trivy (CRITICAL,HIGH) | 86 achados (84 HIGH, 2 CRITICAL: `libsqlite3-0` CVE-2025-7458 e `zlib1g` CVE-2023-45853, ambos da base Debian e sem correção — *will_not_fix*) |
| A — `k3s-agent` do worker parado | Pods recriados no `k3s-master`; 307 requisições, 2 falhas (HTTP 000); `NoK3sNotReady` e `BackendReplicasIndisponiveis` dispararam |
| B — +250 ms no PostgreSQL | 66/66 OK; p95 757 ms; `LatenciaP95AcimaDoSLO` e `BancoLento`; no Tempo o span `SELECT` ocupa 264 dos 266 ms de `GET /info` |
| C — senha corrompida | 16×500 e depois 85×502; 45 linhas ERROR no Loki; `BancoInacessivel`, `VIPIndisponivel`; 0 reinícios. Restauração via SOPS: recuperou sem reiniciar Pods (47 falhas durante a propagação do Secret) |
| D — carga com `ab` | HPA 2→4; ~3,8 mil respostas 503 de *load shedding*; `CargaRejeitada`, `HPANoMaximo`, `ErrorBudgetQueimaRapida`, `ErrorBudgetEsgotado` |
| E — Nginx do bastion parado | 60 requisições, 0 falhas; VIP no `auxiliary` em 0,56 s; bastion retomou o VIP ao voltar |
| Persistência (suspend/resume) | registro, histórico do Prometheus e logs do Loki preservados; API de volta pelo VIP em 134 s |
| Idempotência (`vagrant provision bastion`) | `changed=0` nas 4 VMs |

## Recuperação geral

| Problema | Ação |
|---|---|
| Pods da telemetria sem dados após resume | `kubectl -n monitoring get pods`; `kubectl -n monitoring rollout restart deploy/<nome>` |
| Pipeline parada em "Waiting for a runner" | `vagrant ssh bastion -c "sudo /opt/actions-runner/svc.sh status"`; reiniciar com `... svc.sh start` |
| Deploy com falha | o estágio `deploy-k3s` já faz `rollout undo`; ver `kubectl -n app rollout history deployment/backend-deployment` |
| Reconfigurar tudo | `cd tp3/vagrant && vagrant provision bastion` (idempotente) |
