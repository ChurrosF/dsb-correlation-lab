#!/usr/bin/env bash
# Abre a UI do Korrel8r em http://localhost:8081
# Requer: kubectl apontando para o cluster, docker, imagem korrel8r-ui construida
# (docker build -f tools/Dockerfile.korrel8r-ui, com o binario korrel8rcli em bin/).
set -euo pipefail

PF_LOG=/tmp/pf-korrel8r.log
PF_PIDFILE=/tmp/korrel8r-pf.pid

stop_port_forward() {
  if [[ -f "$PF_PIDFILE" ]]; then
    kill "$(cat "$PF_PIDFILE")" 2>/dev/null || true
    rm -f "$PF_PIDFILE"
  fi
  pkill -f "[p]ort-forward.*svc/korrel8r" || true
}

start_port_forward() {
  # Supervisor: reinicia o tunel sempre que o pod do Korrel8r for recriado.
  nohup bash -c '
    while true; do
      kubectl -n observability port-forward svc/korrel8r 9080:8080 >>"$1" 2>&1
      echo "[$(date -Is)] port-forward caiu; reiniciando em 2s" >>"$1"
      sleep 2
    done
  ' _ "$PF_LOG" >/dev/null 2>&1 &
  echo $! >"$PF_PIDFILE"
}

wait_for_forward() {
  for _ in {1..60}; do
    if (exec 3<>/dev/tcp/127.0.0.1/9080) 2>/dev/null; then
      exec 3>&- 3<&-
      return 0
    fi
    sleep 0.5
  done
  echo "aviso: tunel 9080 nao ficou pronto; veja $PF_LOG" >&2
  return 1
}

stop_port_forward
docker rm -f korrel8r-ui >/dev/null 2>&1 || true
: >"$PF_LOG"
start_port_forward
wait_for_forward
docker run -d --name korrel8r-ui --network host korrel8r-ui -u http://localhost:9080 web -a :8081 >/dev/null
echo "UI: http://localhost:8081   (Ctrl+C nao fecha; use: docker rm -f korrel8r-ui; kill \$(cat $PF_PIDFILE))"
