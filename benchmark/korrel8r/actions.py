"""Ações Korrel8r compatíveis com a ACI do AIOpsLab e geração de schemas OpenAI."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..agent.budget_manager import BudgetExhaustedError, BudgetManager
from .client import Korrel8rClient

KORREL8R_ACTION_NAMES: Tuple[str, ...] = (
    "korrel8r_neighbours",
    "korrel8r_goals",
    "korrel8r_objects",
    "korrel8r_list_goals",
)

KORREL8R_DISCOVERY_ACTION_NAMES: Tuple[str, ...] = (
    "korrel8r_domains",
    "korrel8r_classes",
    "korrel8r_help",
)

ALL_KORREL8R_ACTION_NAMES: Tuple[str, ...] = (
    KORREL8R_ACTION_NAMES + KORREL8R_DISCOVERY_ACTION_NAMES
)

VALID_EXPLORATION_MODES: Tuple[str, ...] = ("neighbours", "goals", "both")

EXPLORATION_MODE_ALIASES: Dict[str, str] = {
    "neighbours": "neighbours",
    "neighbors": "neighbours",
    "vizinhanca": "neighbours",
    "vizinhança": "neighbours",
    "goals": "goals",
    "goal": "goals",
    "objetivo": "goals",
    "objetivos": "goals",
    "both": "both",
    "ambos": "both",
}

EXPLORATION_MODE_ACTIONS: Dict[str, Tuple[str, ...]] = {
    "neighbours": ("korrel8r_neighbours", "korrel8r_objects"),
    "goals": ("korrel8r_goals", "korrel8r_list_goals", "korrel8r_objects"),
    "both": KORREL8R_ACTION_NAMES,
}

NATIVE_OBSERVABILITY_ACTIONS = {
    "get_logs",
    "get_metrics",
    "get_traces",
    "read_metrics",
    "read_traces",
}

ANALYSIS_SYSTEM_LEVELS: List[str] = [
    "Hardware",
    "Operating System",
    "Virtualization",
    "Application",
]

ANALYSIS_FAULT_TYPES: List[str] = [
    "Misconfiguration",
    "Code Defect",
    "Authentication Issue",
    "Network/Storage Issue",
    "Operation Error",
    "Dependency Problem",
]


def normalize_exploration_mode(mode: Optional[str]) -> str:
    """Normaliza o método de exploração para 'neighbours', 'goals' ou 'both'."""
    if not mode:
        return "both"
    norm = EXPLORATION_MODE_ALIASES.get(str(mode).strip().lower())
    if norm is None:
        raise ValueError(
            f"Modo de exploração inválido: {mode!r}. "
            f"Use um de: {', '.join(VALID_EXPLORATION_MODES)}."
        )
    return norm


class Korrel8rActions:
    """
    Expõe o Korrel8rClient como ações invocáveis pela ACI do AIOpsLab
    (`Task.perform_action`), aplicando o orçamento `max_queries`, o limite
    de objetos `--limit`, a janela deslizante, a profundidade fixa e o
    método de exploração (`neighbours` / `goals` / `both`).
    """

    def __init__(
        self,
        client: Korrel8rClient,
        budget: BudgetManager,
        exploration_mode: str = "both",
        fixed_depth: Optional[int] = None,
        include_discovery_tools: bool = False,
    ):
        self.client = client
        self.budget = budget
        self.exploration_mode = normalize_exploration_mode(exploration_mode)
        self.fixed_depth: Optional[int] = (
            int(fixed_depth)
            if fixed_depth is not None
            else client.fixed_depth
        )
        self.include_discovery_tools = bool(include_discovery_tools)
        self.allowed_actions = set(EXPLORATION_MODE_ACTIONS[self.exploration_mode])
        if self.include_discovery_tools:
            self.allowed_actions.update(KORREL8R_DISCOVERY_ACTION_NAMES)

    def _check_allowed(self, action_name: str) -> Optional[str]:
        if action_name not in self.allowed_actions:
            return json.dumps(
                {
                    "error": (
                        f"Ação '{action_name}' desabilitada no modo de exploração "
                        f"'{self.exploration_mode}'."
                    ),
                    "allowed_korrel8r_actions": sorted(self.allowed_actions),
                },
                ensure_ascii=False,
            )
        return None

    def _consume_query(self) -> Optional[str]:
        try:
            self.budget.consume_korrel8r_query()
            return None
        except BudgetExhaustedError as exc:
            return json.dumps(
                {
                    "error": str(exc),
                    "hint": "Use as evidências já coletadas para mitigar/concluir via submit().",
                },
                ensure_ascii=False,
            )

    def _format_output(self, data: Dict[str, Any], max_chars: int = 12000) -> str:
        text = json.dumps(data, ensure_ascii=False)
        if len(text) > max_chars:
            text = text[:max_chars] + "... [truncated]"
        return text

    def korrel8r_neighbours(self, query: str, depth: Optional[int] = None) -> str:
        """Explore correlated observability graph neighbors from a Korrel8r query."""
        denied = self._check_allowed("korrel8r_neighbours")
        if denied:
            return denied
        err = self._consume_query()
        if err:
            return err
        effective_depth = (
            self.fixed_depth
            if self.fixed_depth is not None
            else int(depth if depth is not None else self.client.config.default_depth)
        )
        try:
            return self._format_output(
                self.client.neighbours(query=query, depth=effective_depth)
            )
        except Exception as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

    def korrel8r_goals(self, query: str, goal_classes: Sequence[str]) -> str:
        """Find correlation paths from a Korrel8r query to target observability classes."""
        denied = self._check_allowed("korrel8r_goals")
        if denied:
            return denied
        err = self._consume_query()
        if err:
            return err
        classes = [goal_classes] if isinstance(goal_classes, str) else list(goal_classes)
        try:
            return self._format_output(
                self.client.goals(query=query, goal_classes=classes)
            )
        except Exception as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

    def korrel8r_objects(self, query: str) -> str:
        """Fetch raw correlated observability objects (logs, spans, events, alerts) for a query."""
        denied = self._check_allowed("korrel8r_objects")
        if denied:
            return denied
        err = self._consume_query()
        if err:
            return err
        try:
            return self._format_output(self.client.objects(query=query))
        except Exception as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

    def korrel8r_list_goals(self, query: str, goal_classes: Sequence[str]) -> str:
        """List reachable observability goal classes from a starting Korrel8r query."""
        denied = self._check_allowed("korrel8r_list_goals")
        if denied:
            return denied
        err = self._consume_query()
        if err:
            return err
        classes = [goal_classes] if isinstance(goal_classes, str) else list(goal_classes)
        try:
            return self._format_output(
                self.client.list_goals(query=query, goal_classes=classes)
            )
        except Exception as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

    def korrel8r_domains(self) -> str:
        """List all configured Korrel8r observability domains and their stores."""
        denied = self._check_allowed("korrel8r_domains")
        if denied:
            return denied
        try:
            return self._format_output(self.client.domains())
        except Exception as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

    def korrel8r_classes(self, domain: str) -> str:
        """List all valid Korrel8r classes for a given domain (e.g. k8s, log, metric, trace, alert, netflow)."""
        denied = self._check_allowed("korrel8r_classes")
        if denied:
            return denied
        try:
            return self._format_output(self.client.classes(domain=domain))
        except Exception as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

    def korrel8r_help(self, domain: Optional[str] = None) -> str:
        """Fetch built-in Korrel8r documentation and query syntax for a domain (or all domains)."""
        denied = self._check_allowed("korrel8r_help")
        if denied:
            return denied
        try:
            return self._format_output(self.client.help(domain=domain))
        except Exception as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

    def as_dict(self) -> Dict[str, Any]:
        full = {
            "korrel8r_neighbours": self.korrel8r_neighbours,
            "korrel8r_goals": self.korrel8r_goals,
            "korrel8r_objects": self.korrel8r_objects,
            "korrel8r_list_goals": self.korrel8r_list_goals,
            "korrel8r_domains": self.korrel8r_domains,
            "korrel8r_classes": self.korrel8r_classes,
            "korrel8r_help": self.korrel8r_help,
        }
        return {k: v for k, v in full.items() if k in self.allowed_actions}


def get_korrel8r_api_docs(
    max_objects_per_query: int,
    app_namespace: str = "test-social-network",
    window_seconds: int = 300,
    fixed_depth: Optional[int] = None,
    exploration_mode: str = "both",
    include_discovery_tools: bool = False,
) -> Dict[str, str]:
    """Retorna descrições no formato `apis` do AIOpsLab filtradas pelo modo de exploração."""
    mode = normalize_exploration_mode(exploration_mode)
    allowed = set(EXPLORATION_MODE_ACTIONS[mode])
    if include_discovery_tools:
        allowed.update(KORREL8R_DISCOVERY_ACTION_NAMES)
    docs: Dict[str, str] = {}

    if "korrel8r_neighbours" in allowed:
        if fixed_depth is not None:
            sig = "korrel8r_neighbours(query: str)"
            depth_note = f"profundidade fixa={fixed_depth}"
            example = f'korrel8r_neighbours(\'k8s:Deployment.v1.apps:{{"namespace":"{app_namespace}","name":"user-service"}}\')'
        else:
            sig = "korrel8r_neighbours(query: str, depth: int = 3)"
            depth_note = "profundidade padrão=3"
            example = f'korrel8r_neighbours(\'k8s:Deployment.v1.apps:{{"namespace":"{app_namespace}","name":"user-service"}}\', depth=3)'
        docs[sig] = (
            f"Explora o grafo de correlação do Korrel8r ({depth_note}, janela={window_seconds}s, "
            f"limitado a {max_objects_per_query} objetos). Ex: {example}"
        )

    if "korrel8r_goals" in allowed:
        docs["korrel8r_goals(query: str, goal_classes: list[str])"] = (
            f"Busca caminhos de correlação até classes-alvo (janela={window_seconds}s, "
            f"limitado a {max_objects_per_query} objetos). "
            'Ex: goal_classes=["log:application", "trace:span", "alert:alert", "k8s:Event.v1"]'
        )

    if "korrel8r_objects" in allowed:
        docs["korrel8r_objects(query: str)"] = (
            f"Retorna até {max_objects_per_query} objetos brutos na janela de {window_seconds}s "
            f'(ex: \'log:application:{{"namespace":"{app_namespace}","labels":{{"service":"user-service"}}}}\').'
        )

    if "korrel8r_list_goals" in allowed:
        docs["korrel8r_list_goals(query: str, goal_classes: list[str])"] = (
            "Lista quais classes de observabilidade são alcançáveis a partir da query inicial."
        )

    if "korrel8r_domains" in allowed:
        docs["korrel8r_domains()"] = (
            "Lista todos os domínios de observabilidade configurados no Korrel8r e seus stores (k8s, alert, log, metric, trace, netflow)."
        )

    if "korrel8r_classes" in allowed:
        docs["korrel8r_classes(domain: str)"] = (
            "Lista todas as classes válidas de um domínio no Korrel8r (ex: domain='k8s', 'log', 'metric', 'trace', 'alert', 'netflow')."
        )

    if "korrel8r_help" in allowed:
        docs["korrel8r_help(domain: str | None = None)"] = (
            "Retorna a documentação oficial e sintaxe exata de queries do Korrel8r para um domínio específico (ou todos)."
        )

    return docs


def _korrel8r_tools_schema(
    max_objects_per_query: int,
    app_namespace: str,
    window_seconds: int = 300,
    fixed_depth: Optional[int] = None,
    exploration_mode: str = "both",
    include_discovery_tools: bool = False,
) -> List[Dict[str, Any]]:
    mode = normalize_exploration_mode(exploration_mode)
    allowed = set(EXPLORATION_MODE_ACTIONS[mode])
    if include_discovery_tools:
        allowed.update(KORREL8R_DISCOVERY_ACTION_NAMES)
    tools: List[Dict[str, Any]] = []

    if "korrel8r_neighbours" in allowed:
        props: Dict[str, Any] = {
            "query": {
                "type": "string",
                "description": (
                    f'Query Korrel8r inicial. Ex: \'k8s:Deployment.v1.apps:{{"namespace":"{app_namespace}","name":"user-service"}}\''
                ),
            }
        }
        if fixed_depth is None:
            props["depth"] = {
                "type": "integer",
                "description": "Profundidade da busca (1 a 5). Padrão: 3.",
                "default": 3,
            }
            depth_desc = "com profundidade configurável"
        else:
            depth_desc = f"com profundidade fixa={fixed_depth}"

        tools.append(
            {
                "type": "function",
                "function": {
                    "name": "korrel8r_neighbours",
                    "description": (
                        f"Explora o grafo de correlação por vizinhança do Korrel8r ({depth_desc}, "
                        f"janela deslizante={window_seconds}s, até {max_objects_per_query} objetos por query) "
                        "a partir de um recurso inicial (k8s, alert, log, trace, metric, netflow)."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": props,
                        "required": ["query"],
                    },
                },
            }
        )

    if "korrel8r_goals" in allowed:
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": "korrel8r_goals",
                    "description": (
                        f"Encontra caminhos de correlação entre a query inicial e classes-alvo "
                        f"(janela deslizante={window_seconds}s, limitado a {max_objects_per_query} objetos)."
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
                                    'Classes-alvo (ex: ["log:application", "trace:span", "alert:alert", "k8s:Event.v1"]).'
                                ),
                            },
                        },
                        "required": ["query", "goal_classes"],
                    },
                },
            }
        )

    if "korrel8r_objects" in allowed:
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": "korrel8r_objects",
                    "description": (
                        f"Busca objetos/registros brutos no Korrel8r "
                        f"(janela deslizante={window_seconds}s, no máximo {max_objects_per_query} objetos)."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": (
                                    f'Query Korrel8r (ex: \'log:application:{{"namespace":"{app_namespace}","labels":{{"service":"user-service"}}}}\').'
                                ),
                            }
                        },
                        "required": ["query"],
                    },
                },
            }
        )

    if "korrel8r_list_goals" in allowed:
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": "korrel8r_list_goals",
                    "description": "Verifica quais classes-alvo são alcançáveis a partir da query inicial.",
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
            }
        )

    if "korrel8r_domains" in allowed:
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": "korrel8r_domains",
                    "description": (
                        "Lista todos os domínios de observabilidade disponíveis no Korrel8r "
                        "e o status dos seus stores (k8s, alert, log, metric, trace, netflow, incident)."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {},
                    },
                },
            }
        )

    if "korrel8r_classes" in allowed:
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": "korrel8r_classes",
                    "description": (
                        "Lista todas as classes válidas dentro de um domínio Korrel8r "
                        "(ex: 'k8s' para descobrir Deployment, Pod, Service, ConfigMap, Event, Endpoints, Node, NetworkChaos; "
                        "'log' para application/infrastructure/audit)."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "domain": {
                                "type": "string",
                                "description": "Nome do domínio Korrel8r (ex: 'k8s', 'log', 'metric', 'trace', 'alert', 'netflow').",
                            }
                        },
                        "required": ["domain"],
                    },
                },
            }
        )

    if "korrel8r_help" in allowed:
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": "korrel8r_help",
                    "description": (
                        "Retorna documentação embutida e exemplos exatos de sintaxe de queries do Korrel8r "
                        "para um domínio (útil para confirmar sintaxe JSON/PromQL/TraceQL/LogQL)."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "domain": {
                                "type": "string",
                                "description": "Domínio opcional (ex: 'k8s', 'log', 'metric', 'trace', 'alert', 'netflow'). Omita para ajuda geral.",
                            }
                        },
                    },
                },
            }
        )

    return tools


def _build_submit_tool_schema(task_type: str) -> Dict[str, Any]:
    kind = (task_type or "mitigation").strip().lower()
    if kind == "analysis":
        return {
            "type": "function",
            "function": {
                "name": "submit",
                "description": (
                    "Submete a análise de causa raiz no formato exigido pelo AIOpsLab: "
                    "`system_level` (camada do sistema) e `fault_type` (categoria da falha)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "system_level": {
                            "type": "string",
                            "enum": ANALYSIS_SYSTEM_LEVELS,
                            "description": "Camada do sistema onde a falha ocorreu.",
                        },
                        "fault_type": {
                            "type": "string",
                            "enum": ANALYSIS_FAULT_TYPES,
                            "description": "Categoria da falha identificada.",
                        },
                    },
                    "required": ["system_level", "fault_type"],
                },
            },
        }
    if kind == "detection":
        return {
            "type": "function",
            "function": {
                "name": "submit",
                "description": "Submete o resultado da detecção de anomalia ('Yes' ou 'No').",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "answer": {
                            "type": "string",
                            "enum": ["Yes", "No"],
                            "description": "Informe 'Yes' se houver anomalia ou 'No' caso contrário.",
                        }
                    },
                    "required": ["answer"],
                },
            },
        }
    if kind == "localization":
        return {
            "type": "function",
            "function": {
                "name": "submit",
                "description": (
                    "Submete o(s) nome(s) do(s) serviço(s)/componente(s) onde reside a causa raiz "
                    "(ex: 'text-service', 'user-service', 'url-shorten-mongodb')."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "answer": {
                            "type": "string",
                            "description": "Nome do serviço/componente defeituoso (ou lista separada por vírgula).",
                        }
                    },
                    "required": ["answer"],
                },
            },
        }
    return {
        "type": "function",
        "function": {
            "name": "submit",
            "description": (
                "Encerra a tarefa de mitigação no AIOpsLab após verificar que o problema foi "
                "resolvido e os pods/serviços estão saudáveis."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "answer": {
                        "type": "string",
                        "description": "Resumo opcional da mitigação aplicada.",
                    }
                },
            },
        },
    }


def _native_aiopslab_tools_schema(
    available_api_names: set[str],
    app_namespace: str,
    task_type: str = "mitigation",
) -> List[Dict[str, Any]]:
    """Constrói schemas OpenAI para as ações nativas expostas pela Task do AIOpsLab."""
    catalog: Dict[str, Dict[str, Any]] = {
        "exec_shell": {
            "type": "function",
            "function": {
                "name": "exec_shell",
                "description": (
                    f"Executa comando shell/kubectl no ambiente do cluster (namespace '{app_namespace}') "
                    "para inspeção ou remediação (ex: kubectl rollout undo, kubectl patch, kubectl describe)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "command": {
                            "type": "string",
                            "description": f"Comando shell completo (ex: kubectl -n {app_namespace} get pods).",
                        }
                    },
                    "required": ["command"],
                },
            },
        },
        "get_logs": {
            "type": "function",
            "function": {
                "name": "get_logs",
                "description": "Obtém logs de um serviço/pod na aplicação alvo via AIOpsLab.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "service": {
                            "type": "string",
                            "description": "Nome do serviço (ex: user-service).",
                        },
                        "namespace": {
                            "type": "string",
                            "default": app_namespace,
                            "description": f"Namespace Kubernetes (padrão: {app_namespace}).",
                        },
                    },
                    "required": ["service"],
                },
            },
        },
        "get_metrics": {
            "type": "function",
            "function": {
                "name": "get_metrics",
                "description": "Coleta métricas Prometheus da aplicação alvo durante um intervalo.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "duration": {
                            "type": "integer",
                            "default": 5,
                            "description": "Duração da janela em minutos.",
                        }
                    },
                },
            },
        },
        "get_traces": {
            "type": "function",
            "function": {
                "name": "get_traces",
                "description": "Coleta traces distribuídos da aplicação alvo.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "duration": {
                            "type": "integer",
                            "default": 5,
                            "description": "Duração da janela em minutos.",
                        }
                    },
                },
            },
        },
        "submit": _build_submit_tool_schema(task_type),
    }

    selected: List[Dict[str, Any]] = []
    if not available_api_names:
        return list(catalog.values())

    for name, schema in catalog.items():
        if name in available_api_names:
            selected.append(schema)

    if "submit" not in {s["function"]["name"] for s in selected}:
        selected.append(catalog["submit"])

    return selected


def build_openai_tools_schema(
    apis: Optional[Dict[str, str]] = None,
    max_objects_per_query: int = 25,
    app_namespace: str = "test-social-network",
    include_korrel8r: bool = True,
    window_seconds: int = 300,
    fixed_depth: Optional[int] = None,
    exploration_mode: str = "both",
    task_type: str = "mitigation",
    korrel8r_only: bool = False,
) -> List[Dict[str, Any]]:
    """
    Gera a lista de ferramentas OpenAI/OpenRouter combinando as APIs nativas do
    AIOpsLab com as ferramentas do Korrel8r filtradas por `exploration_mode`.
    Quando `korrel8r_only=True`, remove `exec_shell` e expõe também as ferramentas
    de descoberta/documentação do Korrel8r (`domains`, `classes`, `help`).
    """
    available_names: set[str] = set()
    for sig in (apis or {}).keys():
        fn_name = sig.split("(", 1)[0].strip()
        if fn_name:
            available_names.add(fn_name)

    tools: List[Dict[str, Any]] = []
    if include_korrel8r:
        tools.extend(
            _korrel8r_tools_schema(
                max_objects_per_query=max_objects_per_query,
                app_namespace=app_namespace,
                window_seconds=window_seconds,
                fixed_depth=fixed_depth,
                exploration_mode=exploration_mode,
                include_discovery_tools=korrel8r_only,
            )
        )
        excluded_native = set(NATIVE_OBSERVABILITY_ACTIONS)
        if korrel8r_only:
            excluded_native.add("exec_shell")
        filtered_native = (
            available_names - excluded_native
            if available_names
            else ({"submit"} if korrel8r_only else {"exec_shell", "submit"})
        )
        tools.extend(
            _native_aiopslab_tools_schema(
                filtered_native, app_namespace, task_type=task_type
            )
        )
    else:
        tools.extend(
            _native_aiopslab_tools_schema(
                available_names, app_namespace, task_type=task_type
            )
        )
    return tools
