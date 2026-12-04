#!/bin/bash
# Gera a box do TP3 (box do TP2 + pacotes e downloads do TP3) e a registra no
# Vagrant desta maquina. As partes de 90 MB ficam em box/parts (o GitHub recusa
# arquivos acima de 100 MB), no mesmo formato da box do TP2.
#
# Uso (no host, dentro de tp3/box):  bash build-box.sh
#
# Rodar de novo quando bake.sh mudar e incrementar VERSION, para o `vagrant up`
# usar a box nova em vez da ja registrada.
set -euo pipefail
cd "$(dirname "$0")"

version="$(tr -d '[:space:]' < VERSION)"
box="tp3-jammy-${version}.box"
name="dcc091a-tp3-jammy-${version}"

vagrant destroy -f
vagrant up --provision
vagrant halt
rm -f "$box"
vagrant package --output "$box"
vagrant destroy -f

vagrant box add --force --name "$name" "$box"

rm -rf parts
mkdir parts
split -b 90m -d -a 3 "$box" "parts/${box}."
sha256sum "$box" | awk '{print $1}' > "parts/${box}.sha256"
rm -f "$box"

ls -lh parts
echo "Box ${name} registrada e partes geradas em box/parts/."
