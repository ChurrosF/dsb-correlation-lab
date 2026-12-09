# SocialNetwork + Korrel8r no AIOpsLab

Ambiente enxuto de benchmark para avaliar **Agentes LLM autônomos (via OpenRouter)** em detecção, localização de causa raiz (**RCA**) e mitigação de incidentes utilizando o **[Korrel8r](https://korrel8r.github.io/korrel8r/)** integrado ao **[Microsoft AIOpsLab](https://github.com/microsoft/AIOpsLab)** sobre o microsserviço **Social Network** do **DeathStarBench**.

## Estrutura do Repositório

- `benchmark/`: integração com o `Orchestrator` do AIOpsLab, ações Korrel8r com enforcement de `--limit`, agente OpenRouter (Function Calling -> ACI AIOpsLab), avaliação e geração de tabelas (`LaTeX`, `Markdown`, `CSV`).
- `socialNetwork/helm-chart/socialnetwork/`: Helm chart customizado do Social Network (`global.setHostname: false`, amostragem Jaeger 100% `const=1` e encaminhamento de traces para `otel-collector.observability.svc.cluster.local:6831`).
- `socialNetwork/observability/`: stack de observabilidade Kustomize (Tempo, OTel Collector, Prometheus, Alertmanager, Loki, Alloy, Netflow Collector, Grafana, Korrel8r e UI visual), configurada para o namespace `test-social-network`.
- `socialNetwork/scripts/` e `socialNetwork/datasets/social-graph/socfb-Reed98/`: inicialização do grafo social.
- `socialNetwork/wrk2/scripts/social-network/`: scripts Lua de workload HTTP.
- `results/legacy/`: resultados coletados no testbed anterior preservados para referência.
- `tests/`: suíte de testes unitários e de integração (`pytest`).

## Pré-requisitos

1. Python `3.11` ou `3.12`
2. Cluster Kubernetes local (`kind`, `kubectl`) e **Helm v3**
3. Chave de API do OpenRouter em `.env` na raiz (nunca versionar):
   ```bash
   echo 'OPENROUTER_API_KEY="sk-or-v1-..."' > .env
   ```

## Instalação e Deploy

```bash
# 1. Criar .venv e instalar dependências + microsoft/AIOpsLab (core sem CUDA/vLLM)
bash scripts/setup_env.sh

# 2. Aplicar a stack de observabilidade (namespace: observability -> observa test-social-network)
bash socialNetwork/observability/deploy.sh

# 3. (Opcional) Abrir port-forwards da API do Korrel8r, UI visual e Grafana
bash socialNetwork/observability/ui.sh --no-apply
```

## Execução do Benchmark

```bash
# Listar problemas SocialNetwork (customizados + nativos descobertos no AIOpsLab)
bash run.sh list-problems

# Validar todo o fluxo em modo simulado (sem cluster e sem créditos)
bash run.sh run --problem social_net_pod_crashloop-mitigation-1 --limit 20 --dry-run

# Rodar experimento real com Korrel8r (--limit 20)
bash run.sh run \
  --problem social_net_pod_crashloop-mitigation-1 \
  --model nvidia/nemotron-3.5-lightning \
  --mode korrel8r \
  --limit 20

# Rodar modo baseline (ferramentas nativas do AIOpsLab sem Korrel8r)
bash run.sh run \
  --problem social_net_pod_crashloop-mitigation-1 \
  --model nvidia/nemotron-3.5-lightning \
  --mode baseline

# Matriz experimental comparando limites do Korrel8r
bash run.sh matrix \
  --problem social_net_pod_crashloop-mitigation-1 \
  --models nvidia/nemotron-3.5-lightning \
  --limits 5,20,50,100 \
  --repetitions 5

# Gerar tabela LaTeX (MTTR calculado apenas em execuções RESOLVED; suporta mean_std ou median_iqr)
bash run.sh table --format latex --stats median_iqr --output results/tabela.tex
```

## Testes Automatizados

```bash
pytest -v tests/
```

## Licença e Créditos

Este repositório preserva integralmente o arquivo [LICENSE](LICENSE) (**Apache License 2.0**) original do projeto [DeathStarBench](https://github.com/delimitrou/DeathStarBench) (SAIL Group, Cornell University — Y. Gan et al., ASPLOS 2019), adaptado com a stack de observabilidade Korrel8r e integração ao [Microsoft AIOpsLab](https://github.com/microsoft/AIOpsLab).
