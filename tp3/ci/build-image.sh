#!/usr/bin/env bash
# Estagio build-image: build multi-etapa (estagio runtime), tags <sha> e latest,
# push para o registry privado do bastion.
source "$(dirname "$0")/env.sh"

# shellcheck disable=SC2046  # cache_args devolve varias opcoes de proposito
docker build --target runtime --progress plain $(cache_args runtime) \
  --build-arg APP_VERSION="${TAG}" \
  -t "${IMAGE}:${TAG}" -t "${IMAGE}:latest" app/
docker push "${IMAGE}:${TAG}"
docker push "${IMAGE}:latest"
docker image ls "${IMAGE}"
