#!/usr/bin/env bash
# Abre a UI visual do Korrel8r, o Grafana e a API local do Korrel8r.
#
# Uso:
#   bash socialNetwork/observability/ui.sh              # aplica e abre
#   bash socialNetwork/observability/ui.sh --no-apply   # so abre
#   bash socialNetwork/observability/ui.sh --stop       # fecha port-forwards
#   bash socialNetwork/observability/ui.sh --no-wait    # nao espera rollouts
#
# URLs:
#   UI visual:    http://localhost:8081
#   Grafana:      http://localhost:3000  (admin/admin; leitura anonima habilitada)
#   API Korrel8r: http://localhost:9080
#   Alertmanager: http://localhost:9093
set -euo pipefail

OBS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PF_DIR="${TMPDIR:-/tmp}/korrel8r-observability-pf"
APPLY=true
WAIT=true

for arg in "$@"; do
  case "$arg" in
    --stop) STOP=true ;;
    --no-apply) APPLY=false ;;
    --no-wait) WAIT=false ;;
    -h|--help)
      grep '^#' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) echo "argumento desconhecido: $arg" >&2; exit 2 ;;
  esac
done

mkdir -p "$PF_DIR"

stop_forward() {
  local name="$1"
  local pidfile="$PF_DIR/${name}.pid"
  if [[ -f "$pidfile" ]]; then
    local pid
    pid="$(cat "$pidfile")"
    # O supervisor roda em uma sessao propria (setsid); matar o grupo encerra
    # tambem o kubectl port-forward filho.
    kill -- "-${pid}" 2>/dev/null || kill "$pid" 2>/dev/null || true
    rm -f "$pidfile"
  fi
  pkill -f "[p]ort-forward.*svc/${name} " 2>/dev/null || true
}

stop_all() {
  stop_forward grafana
  stop_forward korrel8r-graph
  stop_forward korrel8r
  stop_forward alertmanager
}

if [[ "${STOP:-false}" == "true" ]]; then
  stop_all
  docker rm -f korrel8r-ui >/dev/null 2>&1 || true
  echo "Port-forwards e container antigo removidos."
  exit 0
fi

if [[ "$APPLY" == "true" ]]; then
  echo "Aplicando manifests..."
  # Server-side apply evita o limite de 256 KiB da anotacao last-applied para o
  # ConfigMap que empacota o Cytoscape.
  kubectl apply --server-side --force-conflicts -k "$OBS_DIR"
fi

if [[ "$WAIT" == "true" ]]; then
  for deployment in grafana korrel8r-graph korrel8r; do
    if kubectl -n observability get "deploy/${deployment}" >/dev/null 2>&1; then
      echo "Aguardando deploy/${deployment}..."
      kubectl -n observability rollout status "deploy/${deployment}" --timeout=180s
    fi
  done
fi

start_forward() {
  local name="$1"
  local local_port="$2"
  local remote_port="$3"
  local log="$PF_DIR/${name}.log"
  stop_forward "$name"
  : >"$log"
  # Supervisor: reabre o port-forward automaticamente se o pod for recriado
  # (rollout, restart etc). setsid cria um grupo proprio para que stop_forward
  # encerre o supervisor e o kubectl juntos.
  nohup setsid bash -c '
    name="$1"; local_port="$2"; remote_port="$3"; log="$4"
    while true; do
      kubectl -n observability port-forward "svc/${name}" "${local_port}:${remote_port}" >>"$log" 2>&1
      printf "[%s] port-forward encerrado; reiniciando em 2s\n" "$(date -Is)" >>"$log"
      sleep 2
    done
  ' _ "$name" "$local_port" "$remote_port" "$log" >/dev/null 2>&1 &
  echo $! >"$PF_DIR/${name}.pid"
}

wait_for_port() {
  local port="$1"
  local label="$2"
  for _ in {1..80}; do
    if (exec 3<>"/dev/tcp/127.0.0.1/${port}") 2>/dev/null; then
      exec 3>&- 3<&-
      return 0
    fi
    sleep 0.25
  done
  echo "aviso: ${label} nao ficou pronto; veja ${PF_DIR}/${label}.log" >&2
  return 1
}

stop_all
# Container antigo da UI que exigia docker build e --network host.
docker rm -f korrel8r-ui >/dev/null 2>&1 || true

start_forward grafana 3000 3000
start_forward korrel8r-graph 8081 8080
start_forward korrel8r 9080 8080
start_forward alertmanager 9093 9093

wait_for_port 3000 grafana || true
wait_for_port 8081 korrel8r-graph || true
wait_for_port 9080 korrel8r || true
wait_for_port 9093 alertmanager || true

echo
echo "UI visual:    http://localhost:8081"
echo "Grafana:      http://localhost:3000  (admin/admin; leitura anonima habilitada)"
echo "API Korrel8r: http://localhost:9080"
echo "Alertmanager: http://localhost:9093"
echo
echo "Parar: bash socialNetwork/observability/ui.sh --stop"
