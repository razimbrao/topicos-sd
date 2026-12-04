#!/usr/bin/env bash
# Registra o runner self-hosted do GitHub Actions no bastion (VM 1) usando o
# GitHub CLI do host para obter o token de registro (valido por 1 hora; nao e
# gravado em disco nem versionado). Rodar no host, com `gh auth login` feito.
#   bash scripts/registrar-runner.sh            # registra e inicia o servico
#   bash scripts/registrar-runner.sh remover    # desregistra
source "$(dirname "$0")/_comum.sh"
REPO=${REPO:-$(gh repo view --json nameWithOwner -q .nameWithOwner)}
NAME=${RUNNER_NAME:-tp3-bastion}

if [ "${1:-}" = "remover" ]; then
  token=$(gh api -X POST "repos/$REPO/actions/runners/remove-token" -q .token)
  vm bastion "cd /opt/actions-runner && sudo ./svc.sh stop; sudo ./svc.sh uninstall; ./config.sh remove --token $token"
  exit
fi

token=$(gh api -X POST "repos/$REPO/actions/runners/registration-token" -q .token)
vm bastion "set -e; cd /opt/actions-runner
  ./config.sh --unattended --replace --url https://github.com/$REPO --token $token \
    --name $NAME --labels tp3-bastion --work /home/vagrant/actions-work
  sudo ./svc.sh install vagrant >/dev/null
  sudo ./svc.sh start
  sudo ./svc.sh status | head -5"
echo
gh api "repos/$REPO/actions/runners" -q '.runners[] | "\(.name)  \(.status)  \(.labels | map(.name) | join(","))"'
