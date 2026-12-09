#!/usr/bin/env bash
# Prepara o ambiente local (.venv + pacote microsoft/AIOpsLab sem grupo CUDA/vLLM)
# e valida pré-requisitos de cluster (kubectl, helm, kind, OPENROUTER_API_KEY).
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${ROOT_DIR}/.venv"

echo "==> [1/4] Verificando ferramentas de cluster..."
for bin in python3 kubectl kind docker; do
  if command -v "$bin" >/dev/null 2>&1; then
    echo "  [OK] $bin -> $(command -v "$bin")"
  else
    echo "  [AVISO] $bin não encontrado no PATH"
  fi
done

if command -v helm >/dev/null 2>&1; then
  echo "  [OK] helm -> $(helm version --short 2>/dev/null || command -v helm)"
else
  echo "  [FALTANDO] helm v3 não encontrado! Instale antes de rodar experimentos reais:"
  echo "             curl -fsSL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash"
fi

echo
echo "==> [2/4] Criando ambiente virtual em ${VENV_DIR}..."
python3 -m venv "${VENV_DIR}"
"${VENV_DIR}/bin/pip" install --upgrade pip setuptools wheel

echo
echo "==> [3/4] Instalando dependências locais + core do AIOpsLab..."
"${VENV_DIR}/bin/pip" install -e "${ROOT_DIR}[aiopslab,dev]"

# Instala o pacote aiopslab diretamente do GitHub sem puxar o grupo pesado `clients` (vLLM/CUDA)
"${VENV_DIR}/bin/pip" install --no-deps "git+https://github.com/microsoft/AIOpsLab.git"

echo
echo "==> [4/4] Gerando aiopslab/config.yml (k8s_host: localhost) e validando imports..."
"${VENV_DIR}/bin/python" -c "
from benchmark.integration.socialnet_app import configure_aiopslab_social_network
from benchmark.config import BenchmarkConfig
cfg = BenchmarkConfig.load()
configure_aiopslab_social_network(cfg.aiopslab, cfg.repo_root)
import aiopslab, benchmark
from aiopslab.orchestrator import Orchestrator
print('aiopslab:', aiopslab.__file__)
print('Orchestrator:', Orchestrator)
print('benchmark:', benchmark.__version__)
"

if [[ -f "${ROOT_DIR}/.env" ]]; then
  echo "  [OK] Arquivo .env encontrado na raiz (ignorado pelo Git)."
elif [[ -n "${OPENROUTER_API_KEY:-}" ]]; then
  echo "  [OK] OPENROUTER_API_KEY definida no ambiente."
else
  echo "  [AVISO] Crie um arquivo .env na raiz com OPENROUTER_API_KEY=sk-or-v1-... antes de executar com LLMs reais."
fi

echo
echo "Ambiente pronto! Próximos passos:"
echo "  1. Aplicar stack de observabilidade: bash socialNetwork/observability/deploy.sh"
echo "  2. Abrir UI/port-forwards:           bash socialNetwork/observability/ui.sh --no-apply"
echo "  3. Rodar teste simulado:             bash run.sh run --limit 20 --dry-run"
echo "  4. Rodar teste real no AIOpsLab:     bash run.sh run --problem social_net_pod_crashloop-mitigation-1 --limit 20"
