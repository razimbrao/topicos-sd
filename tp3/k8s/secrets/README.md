# Secrets (SOPS + age)

Os arquivos `*.enc.yaml` sao `Secret`s do Kubernetes com os campos `data` criptografados
pelo [SOPS](https://github.com/getsops/sops) com a chave publica age de `tp3/.sops.yaml`.
Podem ser versionados: sem a chave privada (`tp3/.secrets/age.key`, fora do Git) nao ha
como ler as senhas.

| Arquivo | Secret | Namespace | Uso |
|---|---|---|---|
| `db-credentials.enc.yaml` | `db-credentials` (`DB_PASSWORD`) | `app` | montado em `/etc/secrets/db` no backend; senha do PostgreSQL da VM 4 |
| `grafana-admin.enc.yaml` | `grafana-admin` (`admin-user`, `admin-password`) | `monitoring` | login de administrador do Grafana |

Os dois sao gerados pelo role `secrets` no primeiro `vagrant up` (senhas aleatorias) e
aplicados no cluster com `sops -d <arquivo> | kubectl apply -f -` (role `app_bootstrap` e
estagio `deploy-k3s`). A senha em texto claro nunca e gravada em disco: o rascunho fica em
`/dev/shm` e e apagado logo apos a criptografia.

Comandos uteis no bastion (`SOPS_AGE_KEY_FILE=/secrets/age.key` ja esta no ambiente do runner):

```bash
export SOPS_AGE_KEY_FILE=/secrets/age.key
sops -d /tp3/k8s/secrets/db-credentials.enc.yaml            # ver
sops /tp3/k8s/secrets/db-credentials.enc.yaml               # editar (abre o $EDITOR)
sops -d /tp3/k8s/secrets/db-credentials.enc.yaml | kubectl apply -f -   # reaplicar (Cenario C)
```

`db-credentials.example.yaml` mostra o formato antes da criptografia (valor ficticio).
