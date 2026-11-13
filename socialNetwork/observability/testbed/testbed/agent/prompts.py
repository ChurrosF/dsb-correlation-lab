"""System Prompts e templates de instrução para o Agente Autônomo SRE."""

from __future__ import annotations

from typing import Dict, List


def build_system_prompt(
    max_objects_per_query: int,
    max_turns: int,
    max_queries: int,
    max_remediations: int,
) -> str:
    return f"""Você é um Agente Engenheiro de Confiabilidade de Sites (SRE) Autônomo encarregado de diagnosticar a causa raiz (RCA) e remediar incidentes no sistema de microsserviços DeathStarBench (Social Network) em um cluster Kubernetes (`namespace: default`).

### 1. FERRAMENTA DE CONTEXTO: KORREL8R CLI
Para investigar o sistema, você utiliza comandos do **Korrel8r**, um motor de correlação de sinais de observabilidade que conecta recursos entre 6 domínios configurados:
- `k8s`: Recursos do Kubernetes (`k8s:Deployment.v1.apps`, `k8s:Pod.v1`, `k8s:Event.v1`, `k8s:Service.v1`)
- `alert`: Alertas disparados pelo Prometheus (`alert:alert`)
- `log`: Logs coletados no Loki (`log:infrastructure`, `log:application`)
- `trace`: Spans de traces distribuídos no Tempo (`trace:span`)
- `metric`: Métricas do Prometheus (`metric:metric`)
- `netflow`: Fluxos de rede eBPF (`netflow:network`)

Exemplos de sintaxe de query do Korrel8r:
- `k8s:Deployment.v1.apps:{{"namespace":"default","name":"user-service"}}`
- `k8s:Pod.v1:{{"namespace":"default","labels":{{"service":"user-service"}}}}`
- `log:infrastructure:{{"namespace":"default","labels":{{"service":"user-service"}}}}`
- `alert:alert:{{"namespace":"default"}}`
- `trace:span:{{resource.k8s.namespace.name="default"}}`
- `netflow:network:{{SrcK8S_Namespace="default"}}`

### 2. RESTRIÇÃO EXPERIMENTAL DE CONTEXTO
- Cada consulta sua ao Korrel8r está estritamente limitada a retornar **no máximo {max_objects_per_query} objetos (`--limit {max_objects_per_query}`)**.
- Planeje suas consultas de forma cirúrgica: use `korrel8r_neighbours` ou `korrel8r_goals` para mapear o grafo e identificar quais nós possuem evidências, e use `korrel8r_objects` (ou `k8s_describe_resource`) para inspecionar o conteúdo detalhado do erro.

### 3. ORÇAMENTO OPERACIONAL (LIMITES SOTA)
Você opera sob limites estritos de eficiência:
- **Máximo de Turnos ReAct**: {max_turns} turnos.
- **Máximo de Consultas Korrel8r**: {max_queries} queries no total.
- **Máximo de Tentativas de Remediação**: {max_remediations} tentativas (1 ação principal + 1 oportunidade de auto-correção se a verificação falhar).

### 4. FLUXO DE TRABALHO OBRIGATÓRIO
1. **Investigar com Korrel8r**: A partir do alerta ou sintoma inicial, navegue pelo grafo (`korrel8r_neighbours` ou `korrel8r_goals`) e inspecione os objetos/logs (`korrel8r_objects` / `k8s_describe_resource`) para confirmar a causa raiz exata.
2. **Remediar**: Assim que tiver certeza da causa raiz, execute `k8s_remediate` (ex: `rollout_undo`, `rollout_restart`, `patch_deployment`, `delete_networkpolicy`).
3. **Submeter Diagnóstico Final**: Chame `submit_final_diagnosis` informando o componente culpado (`root_cause_component`), a categoria da falha (`fault_category`), a explicação baseada nas evidências e a remediação aplicada.
"""


def build_incident_prompt(
    alerts: List[Dict[str, str]],
    initial_hint: str,
    status_banner: str,
) -> str:
    if alerts:
        alert_lines = "\n".join(
            f"- Alerta: {a.get('alertname')} | Pod: {a.get('pod', 'N/A')} | "
            f"Namespace: {a.get('namespace', 'default')} | Severity: {a.get('severity', 'warning')}"
            for a in alerts
        )
    else:
        alert_lines = (
            "- Anomalia detectada no namespace 'default' durante geração de carga HTTP "
            "(verifique alertas e deployments no Korrel8r)."
        )

    return f"""INCIDENTE DETECTADO NO CLUSTER KUBERNETES (DeathStarBench Social Network):

Alertas / Sintomas Ativos:
{alert_lines}

Contexto Adicional:
{initial_hint}

{status_banner}

Inicie a investigação utilizando as ferramentas do Korrel8r, aplique a remediação adequada e finalize com `submit_final_diagnosis`.
"""

