#!/usr/bin/env bash
# Aplica a stack de observabilidade completa e aguarda os deployments.
#
# Uso:
#   bash socialNetwork/observability/deploy.sh
#
# A UI visual e o Grafana usam ConfigMaps gerados pelo kustomization.
set -euo pipefail

OBS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ "${SKIP_NETFLOW_BUILD:-0}" != "1" ]] && command -v docker >/dev/null 2>&1; then
  bash "${OBS_DIR}/netflow/build.sh"
fi

echo "Aplicando manifests de ${OBS_DIR}..."
# Server-side apply evita o limite de 256 KiB da anotacao last-applied para o
# ConfigMap que empacota o Cytoscape.
kubectl apply --server-side --force-conflicts -k "$OBS_DIR"

DEPLOYMENTS=(
  tempo
  otel-collector
  alertmanager
  prometheus
  kube-state-metrics
  loki
  alloy
  netflow-collector
  korrel8r
  grafana
  korrel8r-graph
)

for deployment in "${DEPLOYMENTS[@]}"; do
  if kubectl -n observability get "deploy/${deployment}" >/dev/null 2>&1; then
    echo "Aguardando deploy/${deployment}..."
    kubectl -n observability rollout status "deploy/${deployment}" --timeout=180s
  fi
done

echo
echo "Stack pronta."
echo "Para abrir as interfaces:"
echo "  bash socialNetwork/observability/ui.sh --no-apply"
