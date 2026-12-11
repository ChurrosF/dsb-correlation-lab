"""Agente compatível com a interface oficial do Microsoft AIOpsLab usando OpenRouter + Korrel8r."""

from __future__ import annotations

import json
import re
import time
from typing import Any, Callable, Dict, List, Optional

from ..korrel8r.actions import KORREL8R_ACTION_NAMES, build_openai_tools_schema
from .budget_manager import BudgetManager
from .openrouter_client import OpenRouterClient
from .prompts import build_system_prompt


def infer_task_type(problem_id: str = "", instructions: str = "") -> str:
    """Infere o tipo de tarefa AIOpsLab (detection, localization, analysis, mitigation)."""
    combined = f"{problem_id} {instructions}".lower()
    for kind in ("mitigation", "localization", "detection", "analysis"):
        if kind in combined:
            return kind
    return "mitigation"


def format_aiopslab_action(
    tool_name: str,
    arguments: Dict[str, Any],
    task_type: str = "mitigation",
    app_namespace: str = "test-social-network",
    fixed_depth: Optional[int] = None,
) -> str:
    """
    Traduz uma chamada estruturada (OpenAI tool_call) para o formato de bloco
    de ação esperado pelo `ResponseParser` do AIOpsLab:
        ```
        <api_name>(...)
        ```
    """
    args = arguments or {}

    if tool_name == "korrel8r_neighbours":
        query = str(args.get("query", ""))
        depth = int(fixed_depth) if fixed_depth is not None else int(args.get("depth", 3))
        call = f"korrel8r_neighbours(query={query!r}, depth={depth})"
    elif tool_name == "korrel8r_goals":
        query = str(args.get("query", ""))
        goals = args.get("goal_classes") or []
        if isinstance(goals, str):
            goals = [goals]
        call = f"korrel8r_goals(query={query!r}, goal_classes={list(goals)!r})"
    elif tool_name == "korrel8r_objects":
        query = str(args.get("query", ""))
        call = f"korrel8r_objects(query={query!r})"
    elif tool_name == "korrel8r_list_goals":
        query = str(args.get("query", ""))
        goals = args.get("goal_classes") or []
        if isinstance(goals, str):
            goals = [goals]
        call = f"korrel8r_list_goals(query={query!r}, goal_classes={list(goals)!r})"
    elif tool_name == "korrel8r_domains":
        call = "korrel8r_domains()"
    elif tool_name == "korrel8r_classes":
        domain = str(args.get("domain", ""))
        call = f"korrel8r_classes(domain={domain!r})"
    elif tool_name == "korrel8r_help":
        domain = args.get("domain")
        call = f"korrel8r_help(domain={str(domain)!r})" if domain else "korrel8r_help()"
    elif tool_name == "exec_shell":
        cmd = str(args.get("command", ""))
        call = f"exec_shell({cmd!r})"
    elif tool_name == "get_logs":
        service = str(args.get("service", ""))
        namespace = str(args.get("namespace") or app_namespace)
        call = f"get_logs(namespace={namespace!r}, service={service!r})"
    elif tool_name in {"get_metrics", "get_traces"}:
        namespace = str(args.get("namespace") or app_namespace)
        duration = int(args.get("duration", 5))
        call = f"{tool_name}(namespace={namespace!r}, duration={duration})"
    elif tool_name == "submit":
        answer = args.get("answer")
        if task_type == "mitigation":
            # No AIOpsLab, MitigationTask.submit() não aceita argumentos posicionais
            call = "submit()"
        elif task_type == "detection":
            norm = str(answer or "Yes").strip().lower()
            val = "No" if norm in {"no", "false", "0", "não", "nao"} else "Yes"
            call = f"submit({val!r})"
        elif task_type == "localization":
            if isinstance(answer, list):
                items = [str(x).strip() for x in answer if str(x).strip()]
            elif answer is not None and str(answer).strip() != "":
                raw = str(answer).strip()
                items = [part.strip() for part in raw.split(",") if part.strip()]
            else:
                items = []
            # LocalizationActions.submit(faulty_components: list[str])
            call = f"submit({items!r})"
        elif task_type == "analysis":
            sys_level = args.get("system_level")
            fault_type = args.get("fault_type")
            if sys_level is None and fault_type is None:
                raw_ans = args.get("analysis", answer)
                if isinstance(raw_ans, dict):
                    sys_level = raw_ans.get("system_level", "")
                    fault_type = raw_ans.get("fault_type", "")
                elif isinstance(raw_ans, str) and raw_ans.strip():
                    try:
                        parsed = json.loads(raw_ans)
                        if isinstance(parsed, dict):
                            sys_level = parsed.get("system_level", "")
                            fault_type = parsed.get("fault_type", "")
                    except Exception:
                        pass
            analysis_payload = {
                "system_level": str(sys_level or "").strip(),
                "fault_type": str(fault_type or "").strip(),
            }
            call = f"submit({analysis_payload!r})"
        elif answer is not None and str(answer).strip() != "":
            call = f"submit({str(answer).strip()!r})"
        else:
            call = "submit()"
    else:
        # Fallback genérico para qualquer outra ação exposta pelo AIOpsLab
        rendered = ", ".join(f"{k}={v!r}" for k, v in args.items())
        call = f"{tool_name}({rendered})"

    return f"```\n{call}\n```"


class Korrel8rAIOpsLabAgent:
    """
    Agente LLM (via OpenRouter) aderente ao protocolo do Microsoft AIOpsLab:
      - `init_context(problem_desc, instructions, apis)`
      - `async get_action(observation) -> str`
    """

    def __init__(
        self,
        llm_client: OpenRouterClient,
        budget: BudgetManager,
        max_objects_per_query: int = 25,
        window_seconds: int = 300,
        korrel8r_depth: Optional[int] = 3,
        exploration_mode: str = "both",
        app_namespace: str = "test-social-network",
        agent_mode: str = "korrel8r",
        problem_id: str = "",
        on_step_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
        korrel8r_only: bool = False,
    ):
        self.llm = llm_client
        self.budget = budget
        self.max_objects_per_query = max_objects_per_query
        self.window_seconds = window_seconds
        self.korrel8r_depth = korrel8r_depth
        self.exploration_mode = exploration_mode
        self.app_namespace = app_namespace
        self.agent_mode = agent_mode
        self.problem_id = problem_id
        self.on_step_callback = on_step_callback
        self.korrel8r_only = bool(korrel8r_only)

        self.problem_desc: str = ""
        self.instructions: str = ""
        self.apis: Dict[str, str] = {}
        self.task_type: str = infer_task_type(problem_id=problem_id)
        self.tools_schema: List[Dict[str, Any]] = []
        self.messages: List[Dict[str, Any]] = []

        # Telemetria da sessão do agente
        self.prompt_tokens: int = 0
        self.completion_tokens: int = 0
        self.steps_used: int = 0
        self.korrel8r_queries_used: int = 0
        self.submitted: bool = False
        self.submitted_answer: str = ""
        self.started_at: Optional[float] = None
        self.first_action_at: Optional[float] = None
        self.submitted_at: Optional[float] = None
        self.api_error: str = ""
        self.trajectory: List[Dict[str, Any]] = []
        self._last_tool_call_id: Optional[str] = None
        self._last_tool_name: Optional[str] = None

    def init_context(
        self,
        problem_desc: str,
        instructions: str,
        apis: Dict[str, str],
    ) -> None:
        """Inicializa o prompt de sistema e schemas de ferramentas a partir do AIOpsLab."""
        self.problem_desc = problem_desc or ""
        self.instructions = instructions or ""
        self.apis = dict(apis or {})
        self.task_type = infer_task_type(self.problem_id, self.instructions)
        self.started_at = time.time()

        self.tools_schema = build_openai_tools_schema(
            apis=self.apis,
            max_objects_per_query=self.max_objects_per_query,
            app_namespace=self.app_namespace,
            include_korrel8r=(self.agent_mode == "korrel8r"),
            window_seconds=self.window_seconds,
            fixed_depth=self.korrel8r_depth,
            exploration_mode=self.exploration_mode,
            task_type=self.task_type,
            korrel8r_only=self.korrel8r_only,
        )
        sys_prompt = build_system_prompt(
            problem_desc=self.problem_desc,
            instructions=self.instructions,
            apis=self.apis,
            app_namespace=self.app_namespace,
            max_objects_per_query=self.max_objects_per_query,
            max_steps=self.budget.max_turns,
            max_queries=self.budget.max_queries,
            agent_mode=self.agent_mode,
            window_seconds=self.window_seconds,
            korrel8r_depth=self.korrel8r_depth,
            exploration_mode=self.exploration_mode,
            korrel8r_only=self.korrel8r_only,
        )
        self.messages = [{"role": "system", "content": sys_prompt}]

    def _append_observation(self, observation: str) -> None:
        obs_text = (observation or "").strip()
        if self.trajectory and obs_text:
            self.trajectory[-1]["observation_preview"] = obs_text[:1000]
        banner = self.budget.get_status_banner()
        if self._last_tool_call_id is not None:
            content = json.dumps(
                {"observation": obs_text, "budget": banner},
                ensure_ascii=False,
            )
            self.messages.append(
                {
                    "role": "tool",
                    "tool_call_id": self._last_tool_call_id,
                    "name": self._last_tool_name or "action",
                    "content": content,
                }
            )
            self._last_tool_call_id = None
            self._last_tool_name = None
        else:
            initial_msg = obs_text or (
                f"Inicie a investigação no namespace `{self.app_namespace}` e resolva a tarefa."
            )
            self.messages.append(
                {
                    "role": "user",
                    "content": f"{initial_msg}\n\n{banner}",
                }
            )

    @staticmethod
    def _extract_code_block(text: str) -> Optional[str]:
        match = re.search(r"```(?:\w+)?\n(.*?)```", text or "", flags=re.DOTALL)
        if match:
            inner = match.group(1).strip()
            if inner:
                return f"```\n{inner}\n```"
        return None

    async def get_action(self, observation: str) -> str:
        """
        Método assíncrono invocado a cada passo pelo `Orchestrator` do AIOpsLab.
        Retorna a próxima ação formatada em bloco de código para o `ResponseParser`.
        """
        if self.started_at is None:
            self.started_at = time.time()

        if self.budget.is_timed_out():
            return format_aiopslab_action("submit", {}, task_type=self.task_type)

        self.steps_used += 1
        self._append_observation(observation)

        try:
            llm_resp = self.llm.chat_completion(
                messages=self.messages,
                tools=self.tools_schema,
                deadline_epoch=self.budget.deadline_epoch,
            )
        except Exception as exc:
            if isinstance(exc, TimeoutError) and self.budget.remaining_seconds <= 1.5:
                self.budget.started_at = min(
                    self.budget.started_at,
                    time.time() - self.budget.timeout_seconds,
                )
            if self.budget.is_timed_out():
                return format_aiopslab_action("submit", {}, task_type=self.task_type)
            self.api_error = str(exc)
            step_record = {
                "step": self.steps_used,
                "action": "llm_error",
                "error": self.api_error,
                "timestamp": time.time(),
            }
            self.trajectory.append(step_record)
            if self.on_step_callback:
                self.on_step_callback(step_record)
            raise

        self.prompt_tokens += llm_resp.prompt_tokens
        self.completion_tokens += llm_resp.completion_tokens

        now = time.time()
        if self.first_action_at is None:
            self.first_action_at = now

        if llm_resp.tool_calls:
            tc = llm_resp.tool_calls[0]
            # Mantém o histórico compatível com OpenAI (apenas a tool_call executada neste turno)
            self.messages.append(
                {
                    "role": "assistant",
                    "content": llm_resp.content or "",
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                            },
                        }
                    ],
                }
            )
            self._last_tool_call_id = tc.id
            self._last_tool_name = tc.name

            if tc.name in KORREL8R_ACTION_NAMES:
                self.korrel8r_queries_used += 1
            if tc.name == "submit":
                self.submitted = True
                self.submitted_at = now
                if self.task_type == "analysis" and (
                    "system_level" in tc.arguments or "fault_type" in tc.arguments
                ):
                    self.submitted_answer = json.dumps(
                        {
                            "system_level": tc.arguments.get("system_level", ""),
                            "fault_type": tc.arguments.get("fault_type", ""),
                        },
                        ensure_ascii=False,
                    )
                else:
                    self.submitted_answer = str(tc.arguments.get("answer", "")).strip()

            action_block = format_aiopslab_action(
                tool_name=tc.name,
                arguments=tc.arguments,
                task_type=self.task_type,
                app_namespace=self.app_namespace,
                fixed_depth=self.korrel8r_depth,
            )
            step_record = {
                "step": self.steps_used,
                "action": tc.name,
                "arguments": tc.arguments,
                "rendered_action": action_block,
                "thought": llm_resp.content,
                "prompt_tokens": llm_resp.prompt_tokens,
                "completion_tokens": llm_resp.completion_tokens,
                "timestamp": now,
            }
            self.trajectory.append(step_record)
            if self.on_step_callback:
                self.on_step_callback(step_record)
            return action_block

        # Caso o modelo retorne texto sem tool_calls, tenta extrair bloco de código ou força lembrete
        self.messages.append({"role": "assistant", "content": llm_resp.content or ""})
        extracted = self._extract_code_block(llm_resp.content)
        step_record = {
            "step": self.steps_used,
            "action": "raw_block" if extracted else "assistant_thought",
            "thought": llm_resp.content,
            "rendered_action": extracted or "",
            "prompt_tokens": llm_resp.prompt_tokens,
            "completion_tokens": llm_resp.completion_tokens,
            "timestamp": now,
        }
        self.trajectory.append(step_record)
        if self.on_step_callback:
            self.on_step_callback(step_record)

        if extracted:
            if "submit(" in extracted:
                self.submitted = True
                self.submitted_at = now
                m_sub = re.search(r"submit\((.*)\)", extracted, flags=re.DOTALL)
                if m_sub:
                    self.submitted_answer = m_sub.group(1).strip()
            return extracted

        if self.agent_mode == "korrel8r" and self.korrel8r_only:
            ns_query = f'k8s:Deployment.v1.apps:{{"namespace":"{self.app_namespace}"}}'
            if self.exploration_mode == "goals":
                return format_aiopslab_action(
                    "korrel8r_goals",
                    {
                        "query": ns_query,
                        "goal_classes": ["k8s:Pod.v1", "k8s:Event.v1", "log:application", "alert:alert"],
                    },
                    task_type=self.task_type,
                    app_namespace=self.app_namespace,
                    fixed_depth=self.korrel8r_depth,
                )
            return format_aiopslab_action(
                "korrel8r_neighbours",
                {"query": ns_query},
                task_type=self.task_type,
                app_namespace=self.app_namespace,
                fixed_depth=self.korrel8r_depth,
            )

        return "```\nexec_shell('kubectl -n " + self.app_namespace + " get pods')\n```"
