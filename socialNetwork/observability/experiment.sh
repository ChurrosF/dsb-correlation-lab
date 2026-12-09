#!/usr/bin/env bash
set -euo pipefail

OBS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$OBS_DIR/.." && pwd)"
WRK_DIR="$PROJECT_DIR/wrk2/scripts/social-network"
KORREL8R_PROXY="/api/v1/namespaces/observability/services/http:korrel8r:8080/proxy/api/v1alpha1"
PROMETHEUS_PROXY="/api/v1/namespaces/observability/services/http:prometheus:9090/proxy"
APP_NAMESPACE="${APP_NAMESPACE:-test-social-network}"
LOAD_SECONDS="${LOAD_SECONDS:-900}"
LOAD_RATE="${LOAD_RATE:-20}"
LOAD_CONNECTIONS="${LOAD_CONNECTIONS:-10}"
LOAD_THREADS="${LOAD_THREADS:-2}"
HOLD_SECONDS="${HOLD_SECONDS:-300}"
ALERT_WAIT_SECONDS="${ALERT_WAIT_SECONDS:-300}"
FAILURE_ACTIVE=0
LOAD_ACTIVE=0
REVISION_BEFORE=""

urlencode() {
  python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1]))' "$1"
}

fetch_objects() {
  local query="$1"
  local limit="${2:-10}"
  local encoded
  encoded="$(urlencode "$query")"
  kubectl get --raw "${KORREL8R_PROXY}/objects?query=${encoded}&constraint.limit=${limit}" 2>/dev/null || printf '[]'
}

count_objects() {
  python3 -c '
import json, sys
try:
    data = json.load(sys.stdin)
    print(len(data) if isinstance(data, list) else 0)
except Exception:
    print(0)
'
}

fetch_alerts() {
  kubectl get --raw "${PROMETHEUS_PROXY}/api/v1/alerts" 2>/dev/null || printf '{"data":{"alerts":[]}}'
}

firing_alerts() {
  python3 -c '
import json, os, sys
try:
    data = json.load(sys.stdin)
except Exception:
    data = {}
wanted = {"PodNotReady", "PodCrashLooping"}
app_ns = os.environ.get("APP_NAMESPACE", "test-social-network")
for alert in data.get("data", {}).get("alerts", []):
    labels = alert.get("labels", {})
    if (
        alert.get("state") == "firing"
        and labels.get("namespace") == app_ns
        and labels.get("alertname") in wanted
    ):
        print(labels.get("alertname"), labels.get("pod"), labels.get("severity"))
'
}

cleanup() {
  local status=$?
  trap - EXIT INT TERM
  set +e
  if [[ "$FAILURE_ACTIVE" == "1" ]]; then
    echo
    echo "Restaurando user-service..."
    if [[ -n "$REVISION_BEFORE" ]]; then
      kubectl -n "$APP_NAMESPACE" rollout undo deployment/user-service --to-revision="$REVISION_BEFORE" >/dev/null 2>&1
    fi
    if ! kubectl -n "$APP_NAMESPACE" rollout status deployment/user-service --timeout=180s; then
      kubectl -n "$APP_NAMESPACE" patch deployment user-service --type=json \
        -p='[{"op":"replace","path":"/spec/template/spec/containers/0/command","value":["UserService"]}]' >/dev/null 2>&1 || true
      kubectl -n "$APP_NAMESPACE" rollout status deployment/user-service --timeout=180s || true
    fi
    FAILURE_ACTIVE=0
  fi
  if [[ "$LOAD_ACTIVE" == "1" ]]; then
    kubectl -n loadgen exec loadgen -- sh -c '
      if [ -f /tmp/netflow-experiment-load.pid ]; then
        kill "$(cat /tmp/netflow-experiment-load.pid)" 2>/dev/null || true
        rm -f /tmp/netflow-experiment-load.pid
      fi
      pkill -f "[w]rk.*mixed-workload" 2>/dev/null || true
    ' >/dev/null 2>&1 || true
    LOAD_ACTIVE=0
  fi
  exit "$status"
}
trap cleanup EXIT INT TERM

echo "== Estado inicial (${APP_NAMESPACE}) =="
kubectl -n "$APP_NAMESPACE" rollout status deployment/user-service --timeout=120s
REVISION_BEFORE="$(kubectl -n "$APP_NAMESPACE" get deployment user-service \
  -o jsonpath='{.metadata.annotations.deployment\.kubernetes\.io/revision}' 2>/dev/null || true)"
echo "Revisao atual do user-service: ${REVISION_BEFORE:-desconhecida}"

echo
echo "== Preparando loadgen =="
kubectl -n loadgen get pod loadgen >/dev/null
if ! kubectl -n loadgen exec loadgen -- test -f /tmp/social-network/mixed-workload.lua; then
  kubectl -n loadgen cp "$WRK_DIR/." loadgen:/tmp/social-network/
fi
kubectl -n loadgen exec loadgen -- sh -c 'pkill -f "[w]rk.*mixed-workload" 2>/dev/null || true'
kubectl -n loadgen exec loadgen -- sh -c '
  rm -f /tmp/netflow-experiment-load.pid
  nohup wrk -t"$1" -c"$2" -d"$3"s -R"$4" \
    -s /tmp/social-network/mixed-workload.lua \
    "http://nginx-thrift.${5}.svc.cluster.local:8080" \
    >/tmp/netflow-experiment-load.log 2>&1 &
  echo $! >/tmp/netflow-experiment-load.pid
' _ "$LOAD_THREADS" "$LOAD_CONNECTIONS" "$LOAD_SECONDS" "$LOAD_RATE" "$APP_NAMESPACE"
LOAD_ACTIVE=1
sleep 15
echo "wrk PID: $(kubectl -n loadgen exec loadgen -- cat /tmp/netflow-experiment-load.pid 2>/dev/null || echo '?')"
kubectl -n loadgen exec loadgen -- sh -c 'tail -n 3 /tmp/netflow-experiment-load.log 2>/dev/null || true'

echo
echo "== Injetando falha no user-service =="
kubectl -n "$APP_NAMESPACE" patch deployment user-service --type=json \
  -p='[{"op":"replace","path":"/spec/template/spec/containers/0/command","value":["sh","-c","echo fault-injection; sleep 5; exit 1"]}]'
FAILURE_ACTIVE=1
echo "Aguardando alertas PodNotReady/PodCrashLooping (ate ${ALERT_WAIT_SECONDS}s)..."
ALERT_LINES=""
deadline=$((SECONDS + ALERT_WAIT_SECONDS))
while (( SECONDS < deadline )); do
  ALERT_LINES="$(APP_NAMESPACE="$APP_NAMESPACE" fetch_alerts | APP_NAMESPACE="$APP_NAMESPACE" firing_alerts)"
  if [[ -n "$ALERT_LINES" ]]; then
    break
  fi
  sleep 10
done
if [[ -z "$ALERT_LINES" ]]; then
  echo "Nenhum alerta disparou dentro da janela; siga para a validacao mesmo assim."
else
  echo "Alertas em firing:"
  printf '%s\n' "$ALERT_LINES" | sed 's/^/  - /'
fi

echo
echo "== Validacao dos dominios no Korrel8r =="
printf '%-10s %-8s %s\n' "dominio" "objetos" "consulta"
validate() {
  local domain="$1"
  local query="$2"
  local count
  count="$(fetch_objects "$query" 10 | count_objects)"
  printf '%-10s %-8s %s\n' "$domain" "$count" "$query"
}
validate "k8s" "k8s:Pod.v1:{\"namespace\":\"${APP_NAMESPACE}\"}"
validate "trace" "trace:span:{resource.k8s.namespace.name=\"${APP_NAMESPACE}\"}"
validate "metric" "metric:metric:{namespace=\"${APP_NAMESPACE}\",deployment=\"user-service\"}"
validate "log" "log:infrastructure:{\"namespace\":\"${APP_NAMESPACE}\"}"
validate "alert" "alert:alert:{\"namespace\":\"${APP_NAMESPACE}\"}"
validate "netflow" "netflow:network:{SrcK8S_Namespace=\"${APP_NAMESPACE}\"}"

echo
echo "== Grafo a partir do Deployment user-service (depth 3) =="
GRAPH_QUERY="k8s:Deployment.v1.apps:{\"namespace\":\"${APP_NAMESPACE}\",\"name\":\"user-service\"}"
GRAPH_BODY="$(python3 -c '
import json, sys
print(json.dumps({
    "start": {
        "queries": [sys.argv[1]],
        "constraint": {"limit": 100},
    },
    "depth": 3,
}))
' "$GRAPH_QUERY")"
GRAPH_FILE="$(mktemp)"
printf '%s' "$GRAPH_BODY" >"$GRAPH_FILE"
if kubectl create --raw "${KORREL8R_PROXY}/graphs/neighbors?rules=true&errors=true" \
  -f "$GRAPH_FILE" >/tmp/netflow-experiment-graph.json 2>/tmp/netflow-experiment-graph.err; then
  python3 - <<'PY'
import collections, json
try:
    graph = json.load(open('/tmp/netflow-experiment-graph.json'))
except Exception as error:
    print('nao foi possivel ler o grafo:', error)
    raise SystemExit(0)
nodes = graph.get('nodes', [])
edges = graph.get('edges', [])
counts = collections.Counter(
    (node.get('class') or '').split(':')[0] for node in nodes
)
print('nos:', len(nodes), 'arestas:', len(edges))
for domain, count in sorted(counts.items()):
    print('  %-10s %s' % (domain, count))
PY
else
  echo "falha ao consultar o grafo:"
  cat /tmp/netflow-experiment-graph.err
fi
rm -f "$GRAPH_FILE"

echo
echo "Falha ativa e carga em andamento por ${HOLD_SECONDS}s para observacao visual."
echo "Abra a UI e use o preset 'Deployment user-service', profundidade 3, janela 15m/1h."
echo "  bash socialNetwork/observability/ui.sh --no-apply --no-wait"
echo "  UI:       http://localhost:8081"
echo "  Grafana:  http://localhost:3000"
echo "  API:      http://localhost:9080"
echo "Pressione Ctrl-C para interromper e restaurar o user-service imediatamente."
sleep "$HOLD_SECONDS"
