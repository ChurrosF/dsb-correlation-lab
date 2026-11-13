#!/usr/bin/env bash
# Atalho para executar o ambiente de testes autônomo com LLMs e Korrel8r.
#
# Exemplos:
#   bash socialNetwork/observability/testbed/run.sh list-scenarios
#   bash socialNetwork/observability/testbed/run.sh run --scenario pod_kill --limit 20
#   bash socialNetwork/observability/testbed/run.sh matrix --limits 5,20,50,100
#   bash socialNetwork/observability/testbed/run.sh results
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PYTHONPATH="${SCRIPT_DIR}:${PYTHONPATH:-}"

if [[ $# -eq 0 ]]; then
  set -- run --scenario pod_kill --limit 20
fi

exec python3 -m testbed.cli "$@"

