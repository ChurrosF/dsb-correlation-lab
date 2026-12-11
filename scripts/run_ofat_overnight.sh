#!/usr/bin/env bash
# Executa a bateria OFAT de forma resiliente (shard única direta por padrão, sem mitigation).
#
# - Executa apenas as tarefas configuradas em TASKS (padrão: localization,analysis), com
#   cooldown de 3s entre rodadas (padrão: COOLDOWN=3).
# - Reexecuta automaticamente via checkpoint/resume se o processo Python morrer ou se
#   alguma rodada falhar com API_ERROR/exceção (erro de internet, API, kubectl, OOM etc.).
# - Antes de cada passada espera OpenRouter e o cluster Kubernetes responderem.
# - Só finaliza quando uma passada de verificação confirmar todas as rodadas concluídas
#   (manifest: already_completed == total_planned_runs e finished_at preenchido).
#
# Uso recomendado (sobrevive ao fechamento/crash do VSCode):
#   tmux new -d -s ofat 'bash scripts/run_ofat_overnight.sh'
#   tmux attach -t ofat          # acompanhar (Ctrl+B, depois D para sair sem parar)
#   tail -f results/ofat_v1/logs/overnight_*.log
#
# Variáveis opcionais:
#   RESULTS_DIR      (padrão: results/ofat_v1)
#   TASKS            (padrão: localization,analysis)
#   COOLDOWN         (padrão: 3)
#   SHARDS           (padrão: vazio = shard única direta; ex: "1/2 2/2" para fatiar)
#   KORREL8R_ONLY    (padrão: 0; defina 1 para rodar sem exec_shell, apenas com Korrel8r)
#   MAX_FAST_CRASHES (padrão: 10)
#
# Exemplo (nova bateria limpa 100% Korrel8r, sem exec_shell):
#   tmux new -d -s ofat_k8ronly 'RESULTS_DIR=results/ofat_korrel8r_only KORREL8R_ONLY=1 bash scripts/run_ofat_overnight.sh'
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"
export PYTHONPATH="${ROOT_DIR}:${PYTHONPATH:-}"
export PYTHONUNBUFFERED=1

PYTHON_BIN="python3"
[[ -x "${ROOT_DIR}/.venv/bin/python" ]] && PYTHON_BIN="${ROOT_DIR}/.venv/bin/python"

RESULTS_DIR="${RESULTS_DIR:-results/ofat_v1}"
TASKS="${TASKS:-localization,analysis}"
COOLDOWN="${COOLDOWN:-3}"
SHARDS="${SHARDS:-}"
KORREL8R_ONLY="${KORREL8R_ONLY:-0}"
MAX_FAST_CRASHES="${MAX_FAST_CRASHES:-10}"
LOG_DIR="${RESULTS_DIR}/logs"
mkdir -p "${LOG_DIR}"
LOG_FILE="${LOG_DIR}/overnight_$(date +%Y%m%d_%H%M%S).log"
exec > >(tee -a "${LOG_FILE}") 2>&1

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] [overnight] $*"; }

wait_for_infra() {
  local waited=0
  while true; do
    if curl -fsS -o /dev/null --max-time 15 https://openrouter.ai/api/v1/models \
      && timeout 20 kubectl get --raw /readyz >/dev/null 2>&1; then
      [[ ${waited} -gt 0 ]] && log "Infra disponível novamente após ~${waited}s."
      return 0
    fi
    log "OpenRouter ou cluster indisponível; nova checagem em 60s (aguardado: ${waited}s)."
    sleep 60
    waited=$((waited + 60))
  done
}

# Retorna 0 se o manifest indica que a última passada começou com todas as rodadas concluídas.
manifest_done() {
  local manifest="$1"
  [[ -f "${manifest}" ]] || return 1
  "${PYTHON_BIN}" - "${manifest}" <<'EOF'
import json, sys
m = json.load(open(sys.argv[1]))
ok = (
    m.get("total_planned_runs", 0) > 0
    and m.get("already_completed") == m.get("total_planned_runs")
    and bool(m.get("finished_at"))
)
sys.exit(0 if ok else 1)
EOF
}

run_loop() {
  local shard="${1:-}"
  local label="única"
  local manifest="${RESULTS_DIR}/ofat_manifest.json"
  local -a extra_args=()

  if [[ -n "${shard}" ]]; then
    label="${shard}"
    manifest="${RESULTS_DIR}/ofat_manifest_shard${shard/\//of}.json"
    extra_args+=(--shard "${shard}")
  fi
  if [[ "${KORREL8R_ONLY}" == "1" || "${KORREL8R_ONLY,,}" == "true" ]]; then
    extra_args+=(--korrel8r-only)
  fi

  local pass=0
  local fast_crashes=0
  while true; do
    pass=$((pass + 1))
    wait_for_infra
    log "Shard ${label}: passada #${pass} iniciando (tasks=${TASKS}, cooldown=${COOLDOWN}s)."
    local start_ts
    start_ts=$(date +%s)
    "${PYTHON_BIN}" -m benchmark.cli ofat \
      --results-dir "${RESULTS_DIR}" \
      --tasks "${TASKS}" \
      --cooldown "${COOLDOWN}" \
      "${extra_args[@]}"
    local rc=$?
    local elapsed=$(( $(date +%s) - start_ts ))
    log "Shard ${label}: passada #${pass} terminou (exit=${rc}, ${elapsed}s)."

    if [[ ${rc} -eq 0 ]] && manifest_done "${manifest}"; then
      log "Shard ${label} CONCLUÍDO (todas as rodadas verificadas)."
      break
    fi

    if [[ ${rc} -ne 0 && ${elapsed} -lt 120 ]]; then
      fast_crashes=$((fast_crashes + 1))
      if [[ ${fast_crashes} -ge ${MAX_FAST_CRASHES} ]]; then
        log "ERRO: ${fast_crashes} falhas rápidas seguidas na shard ${label}; abortando para investigação."
        exit 1
      fi
    else
      fast_crashes=0
    fi
    log "Shard ${label} ainda incompleta ou aguardando verificação; retomando em 30s (resume automático)."
    sleep 30
  done
}

log "Iniciando bateria OFAT | results=${RESULTS_DIR} | tasks=${TASKS} | cooldown=${COOLDOWN}s | shards=${SHARDS:-única} | korrel8r_only=${KORREL8R_ONLY} | log=${LOG_FILE}"

if [[ -z "${SHARDS}" ]]; then
  run_loop ""
else
  for SHARD in ${SHARDS}; do
    run_loop "${SHARD}"
  done
fi

log "Bateria OFAT finalizada."
