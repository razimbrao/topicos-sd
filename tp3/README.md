# TP3 — Plataforma pronta para produção: CI/CD, Observabilidade e SRE

**DCC091A — Tópicos em Redes e Processamento Distribuído I** · 2026.3

Evolução do TP2: as mesmas 4 VMs (Vagrant + Ansible), o cluster K3s e o proxy Nginx +
Keepalived com VIP `192.168.56.254` ganham uma esteira de CI/CD com registry privado, a
stack de observabilidade completa (métricas, logs e traces) e práticas de SRE (SLOs, Error
Budget, segredos criptografados, sondas de saúde, autoescala) para o Game Day de 10/12/2026.

| Documento | Conteúdo |
|---|---|
| [`docs/arquitetura.md`](docs/arquitetura.md) | Topologia, redes, firewall, fluxo da requisição/trace, pipeline, persistência e segredos |
| [`docs/slo-definition.md`](docs/slo-definition.md) | SLIs, SLOs, Error Budget, consultas PromQL e alertas |
| [`docs/gameday-runbook.md`](docs/gameday-runbook.md) | Diagnóstico e mitigação dos cenários A–E |
| [`docs/plano-tp3.md`](docs/plano-tp3.md) | Decisões de implementação |

## Visão geral

| VM | IP | vCPU / RAM | Papel no TP3 |
|---|---|---|---|
| `bastion` | 192.168.56.10 | 1 / 1,5 GB | Ansible, Nginx + Keepalived MASTER, runner da pipeline, registry `:5000`, espelho do Docker Hub `:5001`, SOPS |
| `k3s-master` | 192.168.56.20 | 2 / 2 GB | Control plane, OTel Collector, Prometheus, Loki |
| `k3s-worker` | 192.168.56.30 | 2 / 2 GB | Pods da aplicação, Tempo, Grafana |
| `auxiliary` | 192.168.56.40 | 1 / 1,5 GB | Nginx + Keepalived BACKUP, PostgreSQL em `/var/lib/dados_persistentes` |

Pontos de acesso (sempre pelo VIP):

| URL | O quê |
|---|---|
| `http://192.168.56.254/info` | API (pod, nó, versão, total de registros) |
| `http://192.168.56.254/records` | `GET` lista / `POST {"message": "..."}` grava |
| `http://192.168.56.254/grafana/` | Grafana (anônimo = leitura + Explore; admin no Secret `grafana-admin`) |

## Pré-requisitos

- VirtualBox 7.x, Vagrant 2.4.x, ~7 GB de RAM livres, acesso à internet (NAT).
- A box do TP3 (`tp3/box/parts`, versionada no repositório) — ver [Box](#box).
- As VMs do TP1/TP2 desligadas (mesmos IPs).
- No Windows, *Isolamento de núcleo / Integridade de memória* desligado: com ele o
  VirtualBox roda em modo NEM e as VMs nem terminam o boot.
- [GitHub CLI](https://cli.github.com/) autenticado (`gh auth login`) para registrar o runner.

## Execução

```bash
cd tp3/vagrant
vagrant up            # ~8 min (3,4 de boot + 4,6 de Ansible); +1,6 min na 1ª vez na máquina
curl http://192.168.56.254/info
```

O `vagrant up` cria as VMs e o bastion roda `ansible/site.yml`:

1. `common` — pacotes, `/etc/hosts` (`registry.local`, `db.local`), UFW.
2. `secrets` — instala SOPS/age; gera a chave `tp3/.secrets/age.key` e os Secrets
   `k8s/secrets/*.enc.yaml` se ainda não existirem (**faça commit dos `.enc.yaml`**; a chave
   nunca vai para o Git — guarde-a com o grupo).
3. `database` — formata/monta o disco de dados da VM 4 e sobe o PostgreSQL (Podman).
4. `nginx_ha` — Nginx (VIP, `traceparent`, log JSON, `/grafana/`) + Keepalived + node-exporter.
5. `registry_ci` — Docker, registry `:5000`, Trivy, yamllint, kubectl e o runner do GitHub Actions.
6. `k3s` — server/agent com `registries.yaml` confiando no registry HTTP.
7. `telemetry` — `ci/deploy-telemetry.sh` (stack de observabilidade + dashboards).
8. `app_bootstrap` — primeira implantação com `ci/build-image.sh` e `ci/deploy-k3s.sh`.

Reaplicar (idempotente): `vagrant provision bastion`.

Os papéis 3–6 rodam **em paralelo** (`strategy: free`, cada VM no seu ritmo); os nós K3s
pré-buscam as imagens da telemetria em background e o build da aplicação acontece
enquanto elas chegam. O tempo de cada tarefa sai no fim da execução (`profile_tasks`).

### Box

A box do TP3 (`tp3/box`) é a do TP2 mais tudo o que o provisionamento instalaria pela
internet: Docker + buildx, node-exporter, Trivy, SOPS, age, o runner do GitHub Actions já
com as dependências .NET e as imagens `python` e `registry:2`. Fica no repositório em
partes de 90 MB (`tp3/box/parts`); o `vagrant up` remonta, confere o SHA-256 e registra.
Se ela não existir, o Vagrantfile usa a box do TP2 e o Ansible baixa o restante
(~13,7 min no total).

Gerar de novo (só quando `box/bake.sh` mudar; incremente `box/VERSION`):

```bash
cd tp3/box
bash build-box.sh     # ~10 min; parte da box do TP2 (tp2/box/parts)
```

Se `tp2/box/parts` foi excluída do checkout para poupar disco, traga de volta antes com
`git sparse-checkout disable`.

### Cache de downloads (`tp3/.cache`, fora do Git)

Montado em `/var/cache/tp3` no bastion e preservado entre `vagrant destroy`/`up`:

- **Espelho do Docker Hub** (`registry:2` em modo proxy, porta `5001`): os nós K3s
  (`registries.yaml`) e o Docker do bastion buscam imagens públicas por ele; cada imagem vem
  da internet uma vez só. Fora do ar, o containerd cai direto para o Docker Hub.
- **Cache do BuildKit** (`buildcache.tar`): restaurado em `/var/lib/tp3-buildcache`, usado
  pelos estágios `lint-and-test` e `build-image` (as camadas do `pip install` não se refazem).
- Pacotes do runner e do Trivy, quando a box não os traz.

### Pipeline (GitHub Actions, por enquanto)

Registrar o runner self-hosted no bastion (usa o `gh` do host para obter o token):

```bash
bash tp3/scripts/registrar-runner.sh
```

A partir daí, cada push na `main` que toque `tp3/` dispara
[`.github/workflows/tp3-pipeline.yml`](../.github/workflows/tp3-pipeline.yml):
`lint-and-test` → `build-image` → `security-scan` → `deploy-k3s`. Para disparar manualmente:

```bash
gh workflow run tp3-pipeline.yml && gh run watch
```

| Estágio | Script | O que faz |
|---|---|---|
| `lint-and-test` | [`ci/lint-and-test.sh`](ci/lint-and-test.sh) | `yamllint --strict`; `kubectl apply --dry-run --validate=strict`; `docker build --target test` (ruff + pytest) |
| `build-image` | [`ci/build-image.sh`](ci/build-image.sh) | build multi-stage, tags `<sha8>` e `latest`, push para `192.168.56.10:5000/app/backend` |
| `security-scan` | [`ci/security-scan.sh`](ci/security-scan.sh) | Trivy `CRITICAL,HIGH` → `reports/trivy-report.txt` (artefato) |
| `deploy-k3s` | [`ci/deploy-k3s.sh`](ci/deploy-k3s.sh) | `sops -d` dos Secrets, `sed` da tag no `deployment.yaml`, `kubectl apply -f k8s/base/`, `rollout status --timeout=60s` (falhou → `rollout undo`) |

> **Segurança:** o repositório é público e o runner roda dentro do laboratório, por isso o
> workflow não tem gatilho `pull_request` (código de forks nunca roda no bastion).

### Migração para o GitLab

`tp3/.gitlab-ci.yml` tem os mesmos 4 estágios chamando os mesmos scripts. Para migrar:
criar o projeto privado `projeto-final-dcc091a` com o conteúdo de `tp3/` na raiz, dar
acesso de Maintainer ao professor, instalar o `gitlab-runner` no bastion e registrá-lo com
executor `shell`, tag `tp3-bastion`, usuário `vagrant` (já está no grupo `docker` e tem
`~/.kube/config`), exportando `SOPS_AGE_KEY_FILE=/secrets/age.key` no ambiente do runner.

## Game Day

Painel principal: `http://192.168.56.254/grafana/d/tp3-sre`. Um Deployment de tráfego
sintético (`monitoring/trafego-sintetico`, ~4 req/s pelo VIP) mantém os gráficos vivos.

| Cenário | Injetar | Restaurar |
|---|---|---|
| A — nó worker / Pods | `bash scripts/cenario-a-no-worker.sh` (ou `pods`) | `... restaurar` |
| B — latência / permissão no banco | `bash scripts/cenario-b-latencia-db.sh 250` (ou `permissao`) | `... restaurar` |
| C — Secret corrompido | `bash scripts/cenario-c-secret.sh` | `... restaurar` |
| D — carga / Error Budget / HPA | `bash scripts/cenario-d-carga.sh 40000 120` | termina sozinho |
| E — failover do proxy | `bash scripts/cenario-e-failover.sh nginx` (ou `keepalived`) | automático no fim |
| Persistência | `bash scripts/ciclo-de-vida.sh suspend` (ou `halt`) | — |

Diagnóstico e explicação de cada um: [`docs/gameday-runbook.md`](docs/gameday-runbook.md),
que também traz os resultados medidos no ensaio completo (todos os cenários passaram).

## Estrutura

```
tp3/                              (= projeto-final-dcc091a/ no GitLab)
├── .gitlab-ci.yml                pipeline de 4 estágios (GitLab)
├── .sops.yaml                    regras do SOPS (chave pública age; gerado pelo Ansible)
├── .yamllint.yaml
├── README.md
├── vagrant/
│   ├── Vagrantfile               4 VMs + disco persistente da VM 4
│   └── boxes.rb                  remonta/registra as boxes a partir das partes
├── box/                          box do TP3: bake.sh, build-box.sh, parts/ (versionada)
├── ansible/
│   ├── site.yml
│   ├── inventory/hosts.yml
│   └── roles/                    common, secrets, database, nginx_ha, registry_ci, k3s,
│                                 telemetry, app_bootstrap
├── app/                          backend FastAPI (backend/, tests/, Dockerfile multi-stage)
├── ci/                           scripts dos estágios (usados pelo GitHub, GitLab e Ansible)
├── k8s/
│   ├── base/                     Namespace, ConfigMap, Deployment, Service, HPA, PDB
│   └── secrets/                  Secrets criptografados com SOPS (*.enc.yaml)
├── telemetry/
│   ├── otel-collector.yaml
│   ├── prometheus-rules.yaml     SLIs/SLOs (recording rules) e alertas
│   ├── manifests/                Prometheus, kube-state-metrics, node-exporter, blackbox,
│   │                             Loki, Promtail, Tempo, Grafana, tráfego sintético
│   ├── dashboards/tp3-sre.json   painel exportado (gerado por gerar_dashboard.py)
│   └── gerar_dashboard.py
├── scripts/                      runner, cenários A–E e ciclo de vida
├── data_backup/                  pg_dump periódico da VM 4 (conteúdo não versionado)
├── docs/                         arquitetura, slo-definition, gameday-runbook, plano
└── .cache/                       downloads e cache de build (não versionado)
```

## Aplicação

Backend em Python 3.12 / FastAPI ([`app/backend/main.py`](app/backend/main.py)), porta 8000.

| Rota | Função |
|---|---|
| `GET /info` | Pod, nó, versão (tag da imagem), total de registros |
| `GET /records`, `POST /records` | lista / grava registros no PostgreSQL da VM 4 |
| `GET /healthz/startup` | processo inicializado (startupProbe) |
| `GET /healthz/liveness` | loop de eventos respondendo (livenessProbe, 3 falhas → restart) |
| `GET /healthz/readiness` | `SELECT 1` no banco (readinessProbe, 2 falhas → sai do Service) |
| `GET /metrics` | métricas Prometheus (RED, banco, saturação) |

Testes locais (fora das VMs):

```bash
cd tp3/app && python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt && ruff check . && pytest
```
