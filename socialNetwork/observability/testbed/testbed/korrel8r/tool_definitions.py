"""Definições JSON Schema de Function Calling para o Agente SRE."""

from __future__ import annotations

from typing import Any, Dict, List


def get_agent_tools_schema(max_objects_per_query: int) -> List[Dict[str, Any]]:
    """
    Retorna a lista de ferramentas compatível com o formato OpenAI / OpenRouter
    (`tools`), informando explicitamente o teto `max_objects_per_query`.
    """
    return [
        {
            "type": "function",
            "function": {
                "name": "korrel8r_neighbours",
                "description": (
                    f"Equivalente a `korrel8rcli neighbours -q <query> -d <depth> --limit {max_objects_per_query}`. "
                    "Explora o grafo de correlação a partir de um objeto inicial (Deployment, Pod, Alert) "
                    f"retornando nós e arestas vizinhas (limitado a {max_objects_per_query} objetos por consulta)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": (
                                "Query Korrel8r inicial. Exemplos: "
                                '\'k8s:Deployment.v1.apps:{"namespace":"default","name":"user-service"}\' ou '
                                '\'alert:alert:{"namespace":"default"}\''
                            ),
                        },
                        "depth": {
                            "type": "integer",
                            "description": "Profundidade da busca de vizinhança (1 a 4). Padrão: 2.",
                            "default": 2,
                        },
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "korrel8r_goals",
                "description": (
                    f"Equivalente a `korrel8rcli goals <goal_classes...> -q <query> --limit {max_objects_per_query}`. "
                    "Encontra caminhos diretos entre o recurso na query e classes-alvo de evidência "
                    "(ex: trace:span, log:infrastructure, metric:metric, netflow:network, k8s:Event.v1)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Query Korrel8r de origem.",
                        },
                        "goal_classes": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": (
                                "Lista de classes-alvo do Korrel8r. Ex: "
                                '["log:infrastructure", "trace:span", "alert:alert"]'
                            ),
                        },
                    },
                    "required": ["query", "goal_classes"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "korrel8r_objects",
                "description": (
                    f"Equivalente a `korrel8rcli objects <query> --limit {max_objects_per_query}`. "
                    "Busca os registros/objetos brutos correspondentes a uma query específica "
                    f"(limitado a no máximo {max_objects_per_query} objetos)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": (
                                "Query Korrel8r obtida do grafo ou construída manualmente. "
                                'Ex: \'log:infrastructure:{"namespace":"default","labels":{"service":"user-service"}}\''
                            ),
                        }
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "korrel8r_list_goals",
                "description": (
                    "Equivalente a `korrel8rcli list-goals <goal_classes...> -q <query>`. "
                    "Verifica rapidamente quais classes de destino são alcançáveis a partir da origem."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "goal_classes": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                    },
                    "required": ["query", "goal_classes"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "k8s_describe_resource",
                "description": (
                    "Executa `kubectl -n <namespace> describe <kind> <name>` para inspecionar "
                    "eventos, estado de containers, exit codes e configuração de um recurso."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "kind": {
                            "type": "string",
                            "description": "Tipo do recurso (deployment, pod, service, networkpolicy).",
                        },
                        "name": {
                            "type": "string",
                            "description": "Nome do recurso (ex: user-service).",
                        },
                        "namespace": {
                            "type": "string",
                            "description": "Namespace Kubernetes (padrão: default).",
                            "default": "default",
                        },
                    },
                    "required": ["kind", "name"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "k8s_remediate",
                "description": (
                    "Executa uma ação corretiva real no cluster Kubernetes para remediar o incidente. "
                    "ATENÇÃO: Você possui orçamento estritamente limitado de tentativas de remediação!"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": [
                                "rollout_undo",
                                "rollout_restart",
                                "patch_deployment",
                                "delete_networkpolicy",
                            ],
                            "description": (
                                "Ação de remediação: 'rollout_undo' (reverte deployment defeituoso), "
                                "'rollout_restart' (reinicia pods), 'patch_deployment' (aplica patch JSON), "
                                "'delete_networkpolicy' (remove bloqueio de rede)."
                            ),
                        },
                        "target_resource": {
                            "type": "string",
                            "description": "Nome do recurso alvo (ex: user-service).",
                        },
                        "namespace": {
                            "type": "string",
                            "default": "default",
                        },
                        "parameters": {
                            "type": "object",
                            "description": "Parâmetros opcionais da ação (ex: to_revision ou patch_json).",
                        },
                    },
                    "required": ["action", "target_resource"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "submit_final_diagnosis",
                "description": (
                    "Registra formalmente o diagnóstico final da causa raiz (RCA) e encerra a investigação."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "root_cause_component": {
                            "type": "string",
                            "description": "Nome exato do microsserviço causador (ex: user-service).",
                        },
                        "fault_category": {
                            "type": "string",
                            "description": (
                                "Categoria da falha identificada (ex: POD_CRASHLOOP, POD_TERMINATION, "
                                "CONTAINER_KILL, NETWORK_OUTAGE, OOM_KILLED, CPU_SATURATION)."
                            ),
                        },
                        "explanation": {
                            "type": "string",
                            "description": "Explicação técnica concisa citando as evidências obtidas no Korrel8r.",
                        },
                        "remediation_applied": {
                            "type": "string",
                            "description": "Resumo da ação de remediação executada.",
                        },
                    },
                    "required": [
                        "root_cause_component",
                        "fault_category",
                        "explanation",
                    ],
                },
            },
        },
    ]

