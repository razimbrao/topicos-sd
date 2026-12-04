# Plano de implementação do TP3

O TP3 parte do TP2 (4 VMs, K3s, Nginx + Keepalived com VIP 192.168.56.254) e fica em `tp3/`,
seguindo a árvore de diretórios exigida pelo roteiro (seção 7). O TP2 continua intacto.

## Decisões

| Tema | Decisão | Motivo |
|---|---|---|
| Repositório / CI | **GitHub** por enquanto: workflow `.github/workflows/tp3-pipeline.yml` com runner *self-hosted* no bastion, registrado via `gh`. O `tp3/.gitlab-ci.yml` equivalente fica pronto para a migração ao GitLab. Os dois chamam os mesmos scripts em `tp3/ci/`. | Pedido do grupo; os 4 estágios são idênticos nas duas plataformas. |
| Backend | Reescrito em **Python (FastAPI)**, porta **8000**. | O roteiro pede Python/Node.js, rotas `/healthz/*` na porta 8000 e OpenTelemetry SDK. |
| Banco | **PostgreSQL na VM 4** (container Podman com a imagem já presente na box), dados em `/var/lib/dados_persistentes`, que é um **disco VDI dedicado** (ext4). Dump periódico vai para a pasta sincronizada `tp3/data_backup`. | Postgres sobre `vboxsf` (pasta compartilhada do VirtualBox em host Windows) não aceita `chmod/chown`/`fsync` como o Postgres exige. O disco dedicado sobrevive a `suspend/resume` e `halt/up`. |
| Registry | `registry:2` (Docker) no bastion, porta 5000; `registries.yaml` nos nós K3s confia em `192.168.56.10:5000` e `registry.local:5000` via HTTP. | Requisito da Fase I. |
| Segredos | **SOPS + age**. `k8s/secrets/*.enc.yaml` versionados criptografados; chave `tp3/.secrets/age.key` fora do Git. Senha do banco montada como arquivo no Pod e relida a cada conexão nova (rotação sem reiniciar). | Requisito da Fase III e Cenário C. |
| Tracing | Nginx gera o `traceparent` W3C (a partir de `$request_id`) quando o cliente não envia; FastAPI + psycopg2 instrumentados (OTLP/HTTP → Collector → Tempo); `sqlcommenter` leva o `traceparent` até o SQL executado na VM 4. | Nginx do Ubuntu não tem módulo OTel; o `$request_id` já tem 32 hex. |
| Telemetria | Manifestos YAML puros (sem Helm) no namespace `monitoring`: OTel Collector, Prometheus, kube-state-metrics, node-exporter, blackbox-exporter, Loki, Promtail, Tempo, Grafana. Prometheus/Loki/Collector fixados no k3s-master, Tempo/Grafana no k3s-worker, PVCs `local-path`. Grafana publicado pelo VIP em `/grafana/`. | Distribuição da tabela da seção 2; persistência de métricas/logs após reboot. |
| SLO | Regras de gravação e alertas em `telemetry/prometheus-rules.yaml`; gauge de Error Budget restante. Além do SLI por requisições da aplicação, um probe sintético (blackbox) pelo VIP cobre falhas em que nenhuma réplica responde. | Fase III. |
| Box | **Box própria do TP3** (`tp3/box`, versionada em partes): a do TP2 mais Docker, node-exporter, Trivy, SOPS, age, runner + .NET e as imagens `python`/`registry:2`. As imagens da telemetria vêm pelo espelho do Docker Hub no bastion (cache em `tp3/.cache`). O primeiro `vagrant up` caiu de ~16 para ~8 min. | Começou reaproveitando a box do TP2 (evitava regerar ~1 GB), mas baixar e instalar o que faltava custava ~8 min a cada `up`; a box própria (1,8 GB) troca espaço no repositório por tempo. |

## Etapas

1. App Python instrumentada (métricas RED, logs JSON com `trace_id`, traces, probes, load shedding) + testes + Dockerfile multi-stage com estágio `test`.
2. `vagrant/Vagrantfile` (4 VMs com os nomes/recursos do roteiro, disco persistente na VM 4) e roles Ansible: `common`, `secrets`, `database`, `nginx_ha`, `k3s`, `registry_ci`, `telemetry`, `app_bootstrap`, `backup`.
3. Manifestos `k8s/base` (namespace, ConfigMap, Deployment `backend-deployment` com probes e `securityContext`, Service, HPA, PDB) e `k8s/secrets`.
4. Stack de telemetria + dashboard `TP3 — SRE`.
5. Pipeline: `ci/*.sh`, workflow do GitHub, `.gitlab-ci.yml`, script de registro do runner.
6. Docs (`arquitetura.md`, `slo-definition.md`, `gameday-runbook.md`) e scripts dos cenários A–E.
7. Validação: testes da app, yamllint, `ansible-playbook --syntax-check`, `vagrant up` completo e pipeline real.
