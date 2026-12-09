"""Prompts para o agente SRE integrado ao AIOpsLab (modos Korrel8r e Baseline)."""

from __future__ import annotations

from typing import Dict, Optional

from ..korrel8r.actions import normalize_exploration_mode


def build_system_prompt(
    problem_desc: str,
    instructions: str,
    apis: Dict[str, str],
    app_namespace: str = "test-social-network",
    max_objects_per_query: int = 25,
    max_steps: int = 15,
    max_queries: int = 10,
    agent_mode: str = "korrel8r",
    window_seconds: int = 300,
    korrel8r_depth: Optional[int] = 3,
    exploration_mode: str = "both",
) -> str:
    api_lines = "\n".join(f"- `{sig}`: {desc}" for sig, desc in (apis or {}).items())

    if agent_mode == "korrel8r":
        exp_mode = normalize_exploration_mode(exploration_mode)
        if exp_mode == "neighbours":
            method_hint = (
                "Modo de exploração ativo: **vizinhança (`neighbours`)** — "
                f"use `korrel8r_neighbours` (profundidade fixa={korrel8r_depth}) "
                "e `korrel8r_objects`."
            )
        elif exp_mode == "goals":
            method_hint = (
                "Modo de exploração ativo: **objetivo (`goals`)** — "
                "use `korrel8r_goals` / `korrel8r_list_goals` e `korrel8r_objects`."
            )
        else:
            method_hint = (
                "Modo de exploração ativo: **ambos (`both`)** — "
                f"priorize explorar o grafo (`korrel8r_neighbours` com profundidade fixa={korrel8r_depth} "
                "ou `korrel8r_goals`) e depois inspecionar objetos (`korrel8r_objects`)."
            )

        obs_section = f"""### OBSERVABILIDADE CORRELACIONADA: KORREL8R (--limit {max_objects_per_query} | janela {window_seconds}s)
Você tem acesso ao **Korrel8r**, um motor de correlação de sinais que conecta 6 domínios do namespace `{app_namespace}`:
- `k8s`: `k8s:Deployment.v1.apps`, `k8s:Pod.v1`, `k8s:Event.v1`, `k8s:Service.v1`, `k8s:ConfigMap.v1`
- `alert`: `alert:alert` (Prometheus)
- `log`: `log:infrastructure`, `log:application` (Loki)
- `trace`: `trace:span` (Tempo/OTel)
- `metric`: `metric:metric` (Prometheus)
- `netflow`: `netflow:network` (fluxos de rede)

Exemplos de queries Korrel8r:
- `k8s:Deployment.v1.apps:{{"namespace":"{app_namespace}","name":"user-service"}}`
- `k8s:Pod.v1:{{"namespace":"{app_namespace}","labels":{{"service":"user-service"}}}}`
- `log:application:{{"namespace":"{app_namespace}","labels":{{"service":"user-service"}}}}`
- `alert:alert:{{"namespace":"{app_namespace}"}}`
- `trace:span:{{resource.k8s.namespace.name="{app_namespace}"}}`

RESTRIÇÃO EXPERIMENTAL:
- Cada consulta Korrel8r retorna no máximo **{max_objects_per_query} objetos** (`--limit {max_objects_per_query}`) em uma **janela deslizante de {window_seconds} segundos**.
- Você tem no máximo **{max_queries} consultas Korrel8r** e **{max_steps} passos totais**.
- {method_hint}"""
    else:
        obs_section = f"""### MODO BASELINE (AIOpsLab Nativo)
Investigue usando as ferramentas nativas de observabilidade e shell do AIOpsLab no namespace `{app_namespace}` (`get_logs`, `get_metrics`, `get_traces`, `exec_shell`).
Você tem no máximo **{max_steps} passos totais**."""

    return f"""Você é um Agente SRE Autônomo avaliado pelo benchmark **AIOpsLab** sobre a aplicação DeathStarBench Social Network (namespace Kubernetes: `{app_namespace}`).

### DESCRIÇÃO DO PROBLEMA
{problem_desc}

### INSTRUÇÕES DA TAREFA (AIOpsLab)
{instructions}

{obs_section}

### AÇÕES DISPONÍVEIS
{api_lines}

### REGRAS DE EXECUÇÃO
1. Chame **exatamente uma ferramenta (function call)** por passo.
2. Em tarefas de mitigação, verifique se o serviço/pod voltou ao estado saudável antes de chamar `submit`.
3. Em tarefas de análise (`analysis`), chame `submit` informando exatamente `system_level` e `fault_type` entre as opções válidas do AIOpsLab.
4. Ao concluir, sempre chame `submit` para encerrar a sessão e disparar a avaliação do oráculo do AIOpsLab.
"""
