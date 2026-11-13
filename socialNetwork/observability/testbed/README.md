# DeathStarBench + Korrel8r: Ambiente de Testes e Benchmark Autônomo com LLMs

Este diretório contém o framework de testes automatizado para avaliar **Agentes LLM (via OpenRouter)** diagnosticando causas raízes (**RCA**) e remediando falhas no **DeathStarBench (Social Network)** usando comandos do **Korrel8r CLI** como ferramenta de correlação de contexto.

---

## 1. Pré-requisitos

1. Cluster `kind-social-network` ativo com o Social Network (`namespace: default`), gerador de carga (`namespace: loadgen`) e a stack de observabilidade com Korrel8r (`namespace: observability`).
2. `krknctl` instalado (`/usr/local/bin/krknctl`).
3. Variável de ambiente `OPENROUTER_API_KEY` configurada:
   ```bash
   export OPENROUTER_API_KEY="sk-or-v1-..."
   ```

---

## 2. Uso Rápido (Comandos Simples)

### Listar cenários de falha disponíveis
```bash
bash socialNetwork/observability/testbed/run.sh list-scenarios
```

### Rodar um teste individual (ex: `limit = 20` objetos por query no Korrel8r)
```bash
bash socialNetwork/observability/testbed/run.sh run \
  --scenario pod_kill \
  --target user-service \
  --model google/gemini-2.5-flash \
  --limit 20
```

### Rodar uma Matriz Experimental (Comparando `limit = 5, 20, 50, 100` e múltiplos modelos)
```bash
bash socialNetwork/observability/testbed/run.sh matrix \
  --scenario pod_kill \
  --target user-service \
  --models google/gemini-2.5-flash,anthropic/claude-3.5-sonnet \
  --limits 5,20,50,100 \
  --repetitions 3
```

### Simular o pipeline inteiro sem gastar créditos (Modo `--dry-run`)
```bash
bash socialNetwork/observability/testbed/run.sh run --scenario pod_kill --limit 5 --dry-run
```

### Visualizar tabela consolidada dos resultados salvos
```bash
bash socialNetwork/observability/testbed/run.sh results
```

---

## 3. Limites SOTA e Variável Experimental (`--limit`)

Configurados em `config.yaml`:
- **Max Turnos ReAct**: `10` iterações
- **Max Queries Korrel8r**: `10` consultas (`neighbours`, `goals`, `objects`, `list-goals`)
- **Max Tentativas de Remediação**: `2` tentativas (1 principal + 1 auto-correção)
- **Timeout da Sessão**: `240s`
- **Variável Experimental (`--limit`)**: Controla o número máximo de objetos retornados por consulta do Korrel8r (`constraint.limit` + truncamento estrito pós-consulta).

---

## 4. Artefatos e Métricas Geradas

Cada execução gera um arquivo estruturado em `results/run_<id>.json` contendo:
1. **Outcome Classification**: `RESOLVED`, `DIAGNOSED_ONLY`, `REMEDIATION_FAILED`, `BUDGET_EXHAUSTED` ou `TIMEOUT`.
2. **Causal Accuracy**: `component_hit`, `fault_match`, `evidence_domains`, `hallucinated_component`.
3. **Timings**: `ttd_seconds`, `ttrc_seconds`, `ttr_seconds`, `ttrec_seconds`.
4. **Efficiency**: `turns_used`, `queries_used`, `remediations_used`, `total_tokens`, `cost_usd`, `token_efficiency_ratio`.

