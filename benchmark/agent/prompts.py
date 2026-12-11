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
    korrel8r_only: bool = False,
) -> str:
    api_lines = "\n".join(f"- `{sig}`: {desc}" for sig, desc in (apis or {}).items())

    if agent_mode == "korrel8r":
        exp_mode = normalize_exploration_mode(exploration_mode)
        if korrel8r_only:
            if exp_mode == "neighbours":
                method_hint = (
                    "Modo de exploração ativo: **vizinhança (`neighbours`)** — "
                    f"**COMECE SEMPRE por `korrel8r_neighbours`** (profundidade fixa={korrel8r_depth}) "
                    "para mapear a topologia e as correlações entre recursos/sinais do sistema; "
                    "só depois use `korrel8r_objects` nas queries exatas retornadas pelo grafo."
                )
                step1_hint = (
                    f"1. **Mapeie a topologia primeiro com `korrel8r_neighbours`** (profundidade={korrel8r_depth}) "
                    f"partindo de um recurso/sinal do namespace (ex.: `k8s:Event.v1:{{\"namespace\":\"{app_namespace}\"}}`, "
                    f"`k8s:Deployment.v1.apps:{{\"namespace\":\"{app_namespace}\"}}`, "
                    f"`k8s:Pod.v1:{{\"namespace\":\"{app_namespace}\"}}` ou `alert:alert:{{\"namespace\":\"{app_namespace}\"}}`)."
                )
            elif exp_mode == "goals":
                method_hint = (
                    "Modo de exploração ativo: **objetivo (`goals`)** — "
                    "**COMECE SEMPRE por `korrel8r_goals` (e/ou `korrel8r_list_goals`)** "
                    "para descobrir os caminhos de correlação na topologia do sistema até as classes-alvo; "
                    "só depois use `korrel8r_objects` nas queries exatas retornadas pelo grafo."
                )
                step1_hint = (
                    "1. **Mapeie a topologia primeiro com `korrel8r_goals`** (ou verifique alcances com `korrel8r_list_goals`) "
                    f"partindo de um recurso/sinal do namespace (ex.: `k8s:Deployment.v1.apps:{{\"namespace\":\"{app_namespace}\"}}`, "
                    f"`k8s:Pod.v1:{{\"namespace\":\"{app_namespace}\"}}` ou `k8s:Event.v1:{{\"namespace\":\"{app_namespace}\"}}`) "
                    'até classes-alvo como `["k8s:Pod.v1", "k8s:Event.v1", "k8s:Service.v1", "k8s:ConfigMap.v1", "log:application", "trace:span", "alert:alert", "metric:metric", "netflow:network"]`.'
                )
            else:
                method_hint = (
                    "Modo de exploração ativo: **ambos (`both`)** — "
                    f"**COMECE SEMPRE explorando o grafo de correlação com `korrel8r_neighbours` "
                    f"(profundidade fixa={korrel8r_depth}) e/ou `korrel8r_goals` (`korrel8r_list_goals`)** "
                    "para compreender a topologia e as dependências do sistema antes de inspecionar objetos brutos com `korrel8r_objects`."
                )
                step1_hint = (
                    f"1. **Mapeie a topologia primeiro com `korrel8r_neighbours` (profundidade={korrel8r_depth}) "
                    f"e/ou `korrel8r_goals`** partindo de recursos ou eventos do namespace `{app_namespace}` "
                    "para identificar todos os componentes, dependências e domínios correlacionados."
                )

            obs_section = f"""### OBSERVABILIDADE EXCLUSIVA VIA KORREL8R (SEM `exec_shell` | --limit {max_objects_per_query} | janela {window_seconds}s)
Você está operando em modo **100% Korrel8r**: não há acesso a `exec_shell` nem a `kubectl`. Toda a investigação deve usar exclusivamente as ferramentas do **Korrel8r**, que correlaciona todos os domínios do namespace `{app_namespace}`:
- `k8s`: `k8s:Deployment.v1.apps`, `k8s:Pod.v1`, `k8s:Event.v1`, `k8s:Service.v1`, `k8s:Endpoints.v1`, `k8s:ConfigMap.v1`, `k8s:Node.v1`, `k8s:NetworkPolicy.v1.networking.k8s.io`, `k8s:NetworkChaos.v1alpha1.chaos-mesh.org` (use `korrel8r_classes(domain="k8s")` para listar todas as classes)
- `alert`: `alert:alert` (alertas Prometheus)
- `log`: `log:application`, `log:infrastructure`, `log:audit` (logs Loki)
- `trace`: `trace:span` (spans distribuídos Tempo/OTel)
- `metric`: `metric:metric` (séries Prometheus)
- `netflow`: `netflow:network` (fluxos de rede)
- `incident`: `incident:incident` (incidentes de saúde do cluster)

Você também dispõe das ferramentas auxiliares de descoberta/documentação do Korrel8r (não consomem o orçamento de {max_queries} consultas):
- `korrel8r_domains()` — lista domínios e stores ativos
- `korrel8r_classes(domain)` — lista classes válidas de um domínio
- `korrel8r_help(domain)` — retorna a documentação oficial e a sintaxe exata de queries do domínio

Sintaxe válida de queries Korrel8r:
- K8s (JSON): `k8s:Deployment.v1.apps:{{"namespace":"{app_namespace}"}}`, `k8s:Pod.v1:{{"namespace":"{app_namespace}","labels":{{"service":"user-service"}}}}`, `k8s:Service.v1:{{"namespace":"{app_namespace}"}}`, `k8s:ConfigMap.v1:{{"namespace":"{app_namespace}"}}`, `k8s:Event.v1:{{"namespace":"{app_namespace}"}}`, `k8s:Node.v1:{{}}`
- Logs (JSON container selector): `log:application:{{"namespace":"{app_namespace}","labels":{{"service":"user-service"}}}}`
- Alertas (JSON): `alert:alert:{{"namespace":"{app_namespace}"}}`
- Métricas (PromQL): `metric:metric:{{namespace="{app_namespace}"}}`
- Traces (TraceQL): `trace:span:{{resource.k8s.namespace.name="{app_namespace}"}}`
- NetFlow (LogQL): `netflow:network:{{SrcK8S_Namespace="{app_namespace}"}}`

ESTRATÉGIA OBRIGATÓRIA DE INVESTIGAÇÃO (TOPOLOGIA PRIMEIRO):
{step1_hint}
2. **Use as queries geradas pelo grafo**: os nós retornados por `korrel8r_neighbours` / `korrel8r_goals` já trazem o campo `queries` com consultas exatas e prontas. Reutilize essas queries em `korrel8r_objects` para inspecionar eventos, specs de Pods/Services/ConfigMaps/Deployments, logs de erro, traces e alertas correlacionados (evite inventar sintaxe ad-hoc; em dúvida, consulte `korrel8r_help`).
3. **Correlacione antes de concluir**: cruze os sinais retornados (ex.: eventos K8s + pods + logs + serviços/configmaps/nós) para confirmar o componente exato e o tipo/camada da falha, e então chame `submit`.

RESTRIÇÃO EXPERIMENTAL:
- Cada consulta de dados/grafo no Korrel8r retorna no máximo **{max_objects_per_query} objetos** (`--limit {max_objects_per_query}`) em uma **janela deslizante de {window_seconds} segundos**.
- Você tem no máximo **{max_queries} consultas Korrel8r** (`neighbours`/`goals`/`list_goals`/`objects`) e **{max_steps} passos totais**.
- {method_hint}"""
        else:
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

    exec_rules = (
        "1. Chame **exatamente uma ferramenta (function call)** por passo.\n"
        "2. Em tarefas de análise (`analysis`), chame `submit` informando exatamente `system_level` e `fault_type` entre as opções válidas do AIOpsLab.\n"
        "3. Nunca tente chamar `exec_shell` ou comandos `kubectl`; utilize exclusivamente as ferramentas `korrel8r_*` e `submit`.\n"
        "4. Ao concluir, sempre chame `submit` para encerrar a sessão e disparar a avaliação do oráculo do AIOpsLab."
        if (agent_mode == "korrel8r" and korrel8r_only)
        else "1. Chame **exatamente uma ferramenta (function call)** por passo.\n"
        "2. Em tarefas de mitigação, verifique se o serviço/pod voltou ao estado saudável antes de chamar `submit`.\n"
        "3. Em tarefas de análise (`analysis`), chame `submit` informando exatamente `system_level` e `fault_type` entre as opções válidas do AIOpsLab.\n"
        "4. Ao concluir, sempre chame `submit` para encerrar a sessão e disparar a avaliação do oráculo do AIOpsLab."
    )

    return f"""Você é um Agente SRE Autônomo avaliado pelo benchmark **AIOpsLab** sobre a aplicação DeathStarBench Social Network (namespace Kubernetes: `{app_namespace}`).

### DESCRIÇÃO DO PROBLEMA
{problem_desc}

### INSTRUÇÕES DA TAREFA (AIOpsLab)
{instructions}

{obs_section}

### AÇÕES DISPONÍVEIS
{api_lines}

### REGRAS DE EXECUÇÃO
{exec_rules}
"""
