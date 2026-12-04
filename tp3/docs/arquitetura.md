# Arquitetura do TP3

## Topologia de rede

```
                         Cliente / professor (host 192.168.56.1)
                                    │  http://192.168.56.254        (VIP, VRRP)
                                    │  http://192.168.56.254/grafana/
                  ┌─────────────────┴──────────────────┐
                  ▼                                    ▼
 ┌──────────────────────────────────┐   VRRP   ┌──────────────────────────────────┐
 │ VM1 bastion 192.168.56.10        │ unicast  │ VM4 auxiliary 192.168.56.40      │
 │ Nginx + Keepalived MASTER (101)  │◄────────►│ Nginx + Keepalived BACKUP (100)  │
 │ Ansible, kubectl, SOPS/age       │          │ PostgreSQL 16 (Podman, :5432)    │
 │ Docker + registry :5000          │          │  └ /var/lib/dados_persistentes   │
 │ Runner GitHub Actions (GitLab)   │          │    (disco VDI dedicado, ext4)    │
 │ Trivy, yamllint, ab              │          │ pg_dump → tp3/data_backup (host) │
 └───────────────┬──────────────────┘          └───────────────┬──────────────────┘
                 │ upstream least_conn :30080 (API) / :30300 (Grafana)
                 │ injeta traceparent W3C                      ▲ SQL (5432) com
                 ▼                                             │ comentario traceparent
 ┌──────────────────────────────────┐ flannel  ┌───────────────┴──────────────────┐
 │ VM2 k3s-master 192.168.56.20     │  VXLAN   │ VM3 k3s-worker 192.168.56.30     │
 │ control plane, CoreDNS,          │◄────────►│ backend-deployment (2–4 Pods)    │
 │ metrics-server                   │          │ Grafana Tempo (PVC)              │
 │ OTel Collector (4317/4318)       │          │ Grafana (NodePort 30300)         │
 │ Prometheus (PVC), Loki (PVC)     │          │ Promtail, node-exporter          │
 │ kube-state-metrics, blackbox     │          │                                  │
 │ Promtail, node-exporter          │          │                                  │
 └──────────────────────────────────┘          └──────────────────────────────────┘
```

| VM | Nome | IP | vCPU / RAM | Papéis |
|---|---|---|---|---|
| 1 | `bastion` | 192.168.56.10 | 1 / 1,5 GB | Control node Ansible, Nginx + Keepalived MASTER, runner da pipeline, registry privado `192.168.56.10:5000` (`registry.local:5000`) |
| 2 | `k3s-master` | 192.168.56.20 | 2 / 2 GB | K3s server, CoreDNS, OTel Collector, Prometheus, Loki, kube-state-metrics, blackbox-exporter |
| 3 | `k3s-worker` | 192.168.56.30 | 2 / 2 GB | K3s agent, Pods da aplicação, Promtail, Tempo, Grafana |
| 4 | `auxiliary` | 192.168.56.40 | 1 / 1,5 GB | Nginx + Keepalived BACKUP, PostgreSQL em `/var/lib/dados_persistentes` |

Os componentes de telemetria são fixados por `nodeSelector` conforme a tabela; Promtail e
node-exporter são DaemonSets (rodam nos dois nós K3s). Bastion e auxiliary expõem métricas
pelo pacote `prometheus-node-exporter`.

### Redes

1. **Host-only 192.168.56.0/24 (`enp0s8`)**: Ansible, tráfego entre os nós K3s (flannel
   VXLAN), VRRP unicast, coleta do Prometheus, acesso dos Pods ao banco e ao registry.
2. **VIP 192.168.56.254**: única porta de entrada externa. O Keepalived do bastion
   (prioridade 101) segura o VIP; se o Nginx dele falha (health check a cada 1 s), a
   instância entra em FAULT e a VM 4 assume em ~1 s.
3. **NAT (`enp0s3`)**: saída para a internet (pacotes, imagens, GitHub/GitLab).

### Firewall (UFW, entrada negada por padrão)

| VM | Liberado |
|---|---|
| todas | 22/tcp |
| proxies (bastion, auxiliary) | 80/tcp, VRRP do outro proxy, 9100/tcp dos nós K3s |
| bastion | 5000/tcp (registry) e 5001/tcp (espelho do Docker Hub) dos nós K3s |
| auxiliary | 5432/tcp dos nós K3s (os Pods saem com o IP do nó) |
| k3s-master | 6443/tcp do bastion |
| nós K3s | tudo entre os nós e das redes 10.42/16 e 10.43/16; 30080 e 30300 dos proxies |

## Fluxo de uma requisição (e do trace)

1. Cliente → `http://192.168.56.254/records` → Nginx do proxy que está com o VIP.
2. O Nginx gera o `traceparent` W3C (`00-<$request_id>-<span>-01`) se o cliente não mandou,
   repassa ao upstream e grava o `trace_id` no log JSON (`/var/log/nginx/access.json`) e no
   cabeçalho de resposta `X-Trace-Id`.
3. NodePort 30080 → Service `backend` → Pod (FastAPI). O OpenTelemetry continua o mesmo
   trace (span `GET /records`) e cria um span filho por consulta SQL (`psycopg2`, peer
   `192.168.56.40:5432`). O `sqlcommenter` anexa o `traceparent` como comentário ao SQL
   enviado à VM 4 — consultas lentas aparecem no log do PostgreSQL com o mesmo trace_id.
4. Spans → OTLP/HTTP `otel-collector.monitoring:4318` → Tempo (OTLP gRPC 4317).
   O Collector também gera métricas de latência por span (`spanmetrics`).
5. Cada requisição gera uma linha de log JSON (`timestamp`, `level`, `service`, `trace_id`,
   `span_id`, `status`, `duration_ms`...) → Promtail → Loki. No Grafana, o `trace_id` de um
   log abre o trace no Tempo e um span do Tempo abre os logs com o mesmo `trace_id`.
6. Métricas RED em `/metrics` (`http_requests_total`, `http_requests_errors_total`,
   `http_request_duration_seconds_bucket`) → Prometheus a cada 10 s.

## Esteira de CI/CD

```
 push na main ──► lint-and-test ──► build-image ──► security-scan ──► deploy-k3s
                  yamllint          docker build    Trivy             sops -d | kubectl apply (Secrets)
                  kubectl --dry-run  multi-stage    CRITICAL,HIGH     sed tag → $SHA no deployment.yaml
                  ruff + pytest      push :sha e    relatório .txt    kubectl apply -f k8s/base/
                  (estágio "test"    :latest no     como artefato     rollout status --timeout=60s
                  do Dockerfile)     registry :5000                   (falhou → rollout undo)
```

- Executor: runner self-hosted no bastion (`/opt/actions-runner`, serviço systemd, usuário
  `vagrant` no grupo `docker`, `KUBECONFIG` e `SOPS_AGE_KEY_FILE` no `.env` do runner).
- Mesmos scripts (`ci/*.sh`) para GitHub Actions (`.github/workflows/tp3-pipeline.yml`) e
  GitLab CI (`.gitlab-ci.yml`).
- Deploy sem downtime: `RollingUpdate` com `maxUnavailable: 0`, readiness obrigatória e
  `preStop` de 3 s para o Pod sair dos endpoints antes de encerrar.
- O `vagrant up` faz a primeira implantação (tag `bootstrap-<hash>`) com os mesmos scripts,
  para o ambiente funcionar antes da primeira execução da pipeline.

## Persistência

| Dado | Onde | Sobrevive a |
|---|---|---|
| Registros da aplicação | PostgreSQL na VM 4, `/var/lib/dados_persistentes/pgdata` (disco VDI dedicado) | suspend/resume, halt/up, reinício de Pods e nós K3s |
| Dump lógico | `tp3/data_backup/app.sql.gz` (pasta sincronizada, a cada 5 min) | `vagrant destroy` |
| Métricas | PVC `prometheus-data` (local-path, k3s-master), retenção 15 d | reinício de nós, suspend/resume |
| Logs | PVC `loki-data` (local-path, k3s-master), retenção 7 d | idem |
| Traces | PVC `tempo-data` (local-path, k3s-worker), retenção 72 h | idem |
| Imagens | `/var/lib/registry` no bastion | idem |
| Imagens públicas (espelho), cache de build, runner, Trivy | `tp3/.cache` no host, montado em `/var/cache/tp3` no bastion | `vagrant destroy` |

**Por que um disco VDI e não uma pasta compartilhada do VirtualBox?** O PostgreSQL exige
diretório de dados com dono e modo `0700`, `fsync` confiável e hard links; o `vboxsf` com
host Windows ignora `chown/chmod` e não garante `fsync`. O disco dedicado é um ext4 real
montado em `/var/lib/dados_persistentes`, e o dump periódico mantém uma cópia visível no host.

## Segredos

- Nada sensível em texto claro no Git: `k8s/secrets/*.enc.yaml` são Secrets criptografados
  com SOPS (age). A chave privada fica em `tp3/.secrets/age.key` (fora do Git), montada só
  no bastion.
- No Pod, a senha do banco é um arquivo (`/etc/secrets/db/DB_PASSWORD`, modo 0440), não
  variável de ambiente. A aplicação relê o arquivo a cada conexão nova e renova as conexões a
  cada 30 s: corrigir o Secret basta para a rotação (Cenário C), sem reiniciar Pods.
- Admin do Grafana também vem de Secret SOPS. Na VM 4 a senha fica em `/etc/tp3/postgres.env`
  (modo 600, root).
- Pods da aplicação: namespace com Pod Security `restricted`, `runAsNonRoot`, usuário 10001,
  `readOnlyRootFilesystem` (só `/tmp` gravável, emptyDir em memória), sem capabilities,
  `seccompProfile: RuntimeDefault`, sem token de ServiceAccount.
