#!/usr/bin/env bash
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IMAGE="${IMAGE:-netflow-collector:latest}"
CLUSTER="${CLUSTER:-social-network}"

docker build --platform linux/amd64 -t "$IMAGE" "$HERE"

if command -v kind >/dev/null 2>&1 && kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
  kind load docker-image "$IMAGE" --name "$CLUSTER"
  echo "Imagem ${IMAGE} carregada no cluster kind ${CLUSTER}."
else
  echo "Imagem ${IMAGE} construida. Carregue-a no cluster antes do deploy."
fi
