#!/usr/bin/env bash
# Atalho CLI para o benchmark AIOpsLab (SocialNetwork) + Korrel8r.
#
# Exemplos:
#   bash run.sh list-problems
#   bash run.sh run --problem social_net_pod_crashloop-mitigation-1 --limit 20 --dry-run
#   bash run.sh matrix --problem social_net_pod_crashloop-mitigation-1 --limits 5,20,50,100 --repetitions 5
#   bash run.sh table --format latex --stats median_iqr
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PYTHONPATH="${ROOT_DIR}:${PYTHONPATH:-}"

PYTHON_BIN="python3"
if [[ -x "${ROOT_DIR}/.venv/bin/python" ]]; then
  PYTHON_BIN="${ROOT_DIR}/.venv/bin/python"
fi

if [[ $# -eq 0 ]]; then
  set -- list-problems
fi

exec "${PYTHON_BIN}" -m benchmark.cli "$@"
