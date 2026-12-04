#!/bin/bash
# Prepara a box do TP3 a partir da box do TP2 (que ja traz K3s airgap, kubectl,
# nginx, keepalived, podman e a imagem do PostgreSQL). Acrescenta tudo o que o
# provisionamento do TP3 instalaria pela internet, para o `vagrant up` nao
# depender de apt nem dos downloads do GitHub:
#   Docker + buildx, yamllint, ab, git, node-exporter, Trivy, SOPS, age,
#   runner do GitHub Actions (ja extraido, com as dependencias .NET) e as
#   imagens python (base do backend) e registry:2 no Docker.
#
# Roda dentro da VM builder (box/Vagrantfile). As versoes aqui precisam bater
# com ansible/inventory/hosts.yml e com app/Dockerfile.
set -euxo pipefail
export DEBIAN_FRONTEND=noninteractive

TRIVY_VERSION="0.77.0"
RUNNER_VERSION="2.338.2"
SOPS_VERSION="v3.13.3"
AGE_VERSION="v1.4.0"
PYTHON_IMAGE="python:3.12-slim-bookworm"
REGISTRY_IMAGE="registry:2"

# --- Pacotes do sistema ------------------------------------------------------
apt-get update
apt-get install -y docker.io docker-buildx yamllint apache2-utils git prometheus-node-exporter

# Docker so roda no bastion e o node-exporter do host so nos proxies (nos nos K3s
# a porta 9100 e do DaemonSet): os roles habilitam onde for preciso.
systemctl disable --now prometheus-node-exporter || true
systemctl list-unit-files 'prometheus-node-exporter-*' --no-legend | awk '{print $1}' \
  | xargs -r systemctl disable --now

# --- Trivy, SOPS e age -------------------------------------------------------
curl -fsSL -o /tmp/trivy.deb \
  "https://github.com/aquasecurity/trivy/releases/download/v${TRIVY_VERSION}/trivy_${TRIVY_VERSION}_Linux-64bit.deb"
dpkg -i /tmp/trivy.deb
curl -fsSL -o /usr/local/bin/sops \
  "https://github.com/getsops/sops/releases/download/${SOPS_VERSION}/sops-${SOPS_VERSION}.linux.amd64"
chmod 0755 /usr/local/bin/sops
curl -fsSL "https://github.com/FiloSottile/age/releases/download/${AGE_VERSION}/age-${AGE_VERSION}-linux-amd64.tar.gz" \
  | tar -xz -C /usr/local/bin --strip-components=1 --wildcards '*/age' '*/age-keygen'

# --- Runner do GitHub Actions (sem registro: isso e feito por scripts/registrar-runner.sh)
install -d -o vagrant -g vagrant -m 0755 /opt/actions-runner
curl -fsSL "https://github.com/actions/runner/releases/download/v${RUNNER_VERSION}/actions-runner-linux-x64-${RUNNER_VERSION}.tar.gz" \
  | tar -xz -C /opt/actions-runner
/opt/actions-runner/bin/installdependencies.sh
touch /opt/actions-runner/.deps-ok
chown -R vagrant:vagrant /opt/actions-runner

# --- Imagens do Docker (build do backend e registry privado/espelho) ----------
systemctl start docker
docker pull "$PYTHON_IMAGE"
docker pull "$REGISTRY_IMAGE"
systemctl disable --now docker.service docker.socket containerd.service

{
  echo "TRIVY_VERSION=$TRIVY_VERSION"
  echo "RUNNER_VERSION=$RUNNER_VERSION"
  echo "SOPS_VERSION=$SOPS_VERSION"
  echo "AGE_VERSION=$AGE_VERSION"
  echo "BUILT=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
} > /etc/tp3-box-release

# --- Limpeza para reduzir a box ----------------------------------------------
# O indice do apt fica (instalar algo novo depois nao exige `apt update`).
apt-get clean
rm -rf /tmp/* /var/tmp/*
journalctl --rotate && journalctl --vacuum-time=1s || true
truncate -s 0 /etc/machine-id
rm -f /var/lib/dbus/machine-id
dd if=/dev/zero of=/EMPTY bs=1M status=none || true
rm -f /EMPTY
sync
