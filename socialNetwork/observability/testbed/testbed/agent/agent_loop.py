"""Loop ReAct autônomo do Agente SRE com enforcement de orçamento e ferramentas Korrel8r."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from ..korrel8r.cli_wrapper import Korrel8rCLIWrapper
from ..korrel8r.tool_definitions import get_agent_tools_schema
from .budget_manager import BudgetExhaustedError, BudgetManager
from .openrouter_client import OpenRouterClient
from .prompts import build_incident_prompt, build_system_prompt


@dataclass
class AgentExecutionResult:
    status: str  # RESOLVED, DIAGNOSED_ONLY, REMEDIATION_FAILED, BUDGET_EXHAUSTED, TIMEOUT
    diagnosis_submitted: bool = False
    root_cause_component: str = ""
    fault_category: str = ""
    explanation: str = ""
    remediation_applied: str = ""
    remediation_succeeded: bool = False
    first_query_at: Optional[float] = None
    diagnosed_at: Optional[float] = None
    remediated_at: Optional[float] = None
    finished_at: float = field(default_factory=time.time)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    turns_used: int = 0
    queries_used: int = 0
    remediations_used: int = 0
    exhausted_reason: str = ""
    trajectory: List[Dict[str, Any]] = field(default_factory=list)


class AutonomousSREAgent:
    """Executa o ciclo ReAct de investigação Korrel8r e remediação Kubernetes."""

    def __init__(
        self,
        llm_client: OpenRouterClient,
        korrel8r_wrapper: Korrel8rCLIWrapper,
        budget: BudgetManager,
        verify_recovery_fn: Optional[Callable[[], bool]] = None,
        on_step_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
    ):
        self.llm = llm_client
        self.korrel8r = korrel8r_wrapper
        self.budget = budget
        self.verify_recovery_fn = verify_recovery_fn
        self.on_step_callback = on_step_callback

    def run(
        self,
        alerts: List[Dict[str, str]],
        initial_hint: str = "",
    ) -> AgentExecutionResult:
        res = AgentExecutionResult(status="BUDGET_EXHAUSTED")
        tools_schema = get_agent_tools_schema(self.korrel8r.max_objects_per_query)

        sys_prompt = build_system_prompt(
            max_objects_per_query=self.korrel8r.max_objects_per_query,
            max_turns=self.budget.max_turns,
            max_queries=self.budget.max_queries,
            max_remediations=self.budget.max_remediations,
        )
        inc_prompt = build_incident_prompt(
            alerts=alerts,
            initial_hint=initial_hint,
            status_banner=self.budget.get_status_banner(),
        )

        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": inc_prompt},
        ]

        while True:
            if self.budget.is_timed_out():
                res.status = "TIMEOUT"
                res.exhausted_reason = f"Timeout de {self.budget.timeout_seconds}s atingido."
                break

            try:
                self.budget.consume_turn()
            except BudgetExhaustedError as exc:
                res.status = "TIMEOUT" if exc.resource == "timeout" else "BUDGET_EXHAUSTED"
                res.exhausted_reason = str(exc)
                break

            turn_idx = self.budget.turns_used
            llm_resp = self.llm.chat_completion(messages=messages, tools=tools_schema)
            res.prompt_tokens += llm_resp.prompt_tokens
            res.completion_tokens += llm_resp.completion_tokens

            # Adiciona a mensagem do assistente na conversa
            if llm_resp.raw_message:
                messages.append(llm_resp.raw_message)
            else:
                messages.append({"role": "assistant", "content": llm_resp.content})

            if not llm_resp.tool_calls:
                step_record = {
                    "turn": turn_idx,
                    "action": "assistant_thought",
                    "thought": llm_resp.content,
                    "remaining_queries": self.budget.remaining_queries,
                    "remaining_remediations": self.budget.remaining_remediations,
                }
                res.trajectory.append(step_record)
                if self.on_step_callback:
                    self.on_step_callback(step_record)
                # Pede ao modelo para invocar ferramenta ou submeter diagnóstico
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"Você não invocou nenhuma ferramenta. Use as ferramentas do Korrel8r, "
                            f"`k8s_remediate` ou finalize com `submit_final_diagnosis`.\n"
                            f"{self.budget.get_status_banner()}"
                        ),
                    }
                )
                continue

            should_terminate = False
            for tc in llm_resp.tool_calls:
                tool_output, finished = self._execute_tool_call(
                    turn_idx=turn_idx,
                    tool_name=tc.name,
                    args=tc.arguments,
                    thought=llm_resp.content,
                    res=res,
                )
                tool_msg_content = json.dumps(
                    {
                        "result": tool_output,
                        "budget": self.budget.get_status_banner(),
                    },
                    ensure_ascii=False,
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": tc.name,
                        "content": tool_msg_content,
                    }
                )
                if finished:
                    should_terminate = True
                    break

            if should_terminate:
                break

        res.finished_at = time.time()
        res.turns_used = self.budget.turns_used
        res.queries_used = self.budget.queries_used
        res.remediations_used = self.budget.remediations_used

        # Determina o desfecho formal (Outcome Classification)
        if res.status not in {"TIMEOUT"}:
            if res.remediation_succeeded:
                res.status = "RESOLVED"
            elif res.remediations_used > 0 and not res.remediation_succeeded:
                res.status = (
                    "DIAGNOSED_ONLY"
                    if res.diagnosis_submitted
                    else "REMEDIATION_FAILED"
                )
            elif res.diagnosis_submitted:
                res.status = "DIAGNOSED_ONLY"
            else:
                res.status = "BUDGET_EXHAUSTED"

        return res

    def _execute_tool_call(
        self,
        turn_idx: int,
        tool_name: str,
        args: Dict[str, Any],
        thought: str,
        res: AgentExecutionResult,
    ) -> tuple[Dict[str, Any], bool]:
        now = time.time()
        korrel8r_tools = {
            "korrel8r_neighbours",
            "korrel8r_goals",
            "korrel8r_objects",
            "korrel8r_list_goals",
        }

        if tool_name in korrel8r_tools:
            if res.first_query_at is None:
                res.first_query_at = now
            try:
                self.budget.consume_korrel8r_query()
            except BudgetExhaustedError as exc:
                res.exhausted_reason = str(exc)
                step_info = {
                    "turn": turn_idx,
                    "action": tool_name,
                    "arguments": args,
                    "status": "BLOCKED_BUDGET_EXHAUSTED",
                    "remaining_queries": self.budget.remaining_queries,
                    "remaining_remediations": self.budget.remaining_remediations,
                }
                res.trajectory.append(step_info)
                if self.on_step_callback:
                    self.on_step_callback(step_info)
                return (
                    {
                        "error": (
                            f"Orçamento de consultas ao Korrel8r esgotado ({self.budget.max_queries} queries). "
                            "Aplique a remediação com base nas evidências já obtidas e chame `submit_final_diagnosis`."
                        )
                    },
                    False,
                )

            try:
                if tool_name == "korrel8r_neighbours":
                    out = self.korrel8r.neighbours(
                        query=str(args.get("query", "")),
                        depth=int(args.get("depth", 2)),
                    )
                elif tool_name == "korrel8r_goals":
                    out = self.korrel8r.goals(
                        query=str(args.get("query", "")),
                        goal_classes=list(args.get("goal_classes") or []),
                    )
                elif tool_name == "korrel8r_objects":
                    out = self.korrel8r.objects(query=str(args.get("query", "")))
                else:
                    out = self.korrel8r.list_goals(
                        query=str(args.get("query", "")),
                        goal_classes=list(args.get("goal_classes") or []),
                    )
            except Exception as exc:
                out = {"error": str(exc)}

            step_info = {
                "turn": turn_idx,
                "action": tool_name,
                "arguments": args,
                "thought": thought,
                "status": "OK" if "error" not in out else "ERROR",
                "remaining_queries": self.budget.remaining_queries,
                "remaining_remediations": self.budget.remaining_remediations,
            }
            res.trajectory.append(step_info)
            if self.on_step_callback:
                self.on_step_callback(step_info)
            return out, False

        if tool_name == "k8s_describe_resource":
            if res.first_query_at is None:
                res.first_query_at = now
            out = self.korrel8r.k8s_describe(
                kind=str(args.get("kind", "pod")),
                name=str(args.get("name", "")),
                namespace=str(args.get("namespace", "default")),
            )
            step_info = {
                "turn": turn_idx,
                "action": tool_name,
                "arguments": args,
                "thought": thought,
                "status": "OK",
                "remaining_queries": self.budget.remaining_queries,
                "remaining_remediations": self.budget.remaining_remediations,
            }
            res.trajectory.append(step_info)
            if self.on_step_callback:
                self.on_step_callback(step_info)
            return out, False

        if tool_name == "k8s_remediate":
            try:
                self.budget.consume_remediation()
            except BudgetExhaustedError as exc:
                res.exhausted_reason = str(exc)
                step_info = {
                    "turn": turn_idx,
                    "action": tool_name,
                    "arguments": args,
                    "status": "BLOCKED_REMEDIATION_BUDGET_EXHAUSTED",
                    "remaining_queries": self.budget.remaining_queries,
                    "remaining_remediations": self.budget.remaining_remediations,
                }
                res.trajectory.append(step_info)
                if self.on_step_callback:
                    self.on_step_callback(step_info)
                return (
                    {
                        "error": (
                            f"Limite de tentativas de remediação atingido ({self.budget.max_remediations}). "
                            "Submeta imediatamente o diagnóstico final com `submit_final_diagnosis`."
                        )
                    },
                    False,
                )

            out = self.korrel8r.k8s_remediate(
                action=str(args.get("action", "")),
                target_resource=str(args.get("target_resource", "")),
                namespace=str(args.get("namespace", "default")),
                parameters=args.get("parameters") or {},
            )
            res.remediated_at = time.time()
            res.remediation_applied = f"{args.get('action')} -> {args.get('target_resource')}"

            recovered = False
            if out.get("success") and self.verify_recovery_fn is not None:
                recovered = bool(self.verify_recovery_fn())
            elif out.get("success") and self.verify_recovery_fn is None:
                recovered = True

            res.remediation_succeeded = recovered
            out["cluster_verified_healthy"] = recovered
            if not recovered:
                out["feedback"] = (
                    f"Ação executada, mas o health check indicou que o serviço ainda não estabilizou. "
                    f"Tentativas de remediação restantes: {self.budget.remaining_remediations}."
                )
            else:
                out["feedback"] = (
                    "Serviço recuperado e saudável! Agora chame `submit_final_diagnosis` para concluir."
                )

            step_info = {
                "turn": turn_idx,
                "action": tool_name,
                "arguments": args,
                "thought": thought,
                "status": "RECOVERED" if recovered else "NOT_RECOVERED",
                "remaining_queries": self.budget.remaining_queries,
                "remaining_remediations": self.budget.remaining_remediations,
            }
            res.trajectory.append(step_info)
            if self.on_step_callback:
                self.on_step_callback(step_info)
            return out, False

        if tool_name == "submit_final_diagnosis":
            res.diagnosis_submitted = True
            res.diagnosed_at = now
            res.root_cause_component = str(args.get("root_cause_component", "")).strip()
            res.fault_category = str(args.get("fault_category", "")).strip()
            res.explanation = str(args.get("explanation", "")).strip()
            if args.get("remediation_applied"):
                res.remediation_applied = str(args.get("remediation_applied")).strip()

            step_info = {
                "turn": turn_idx,
                "action": tool_name,
                "arguments": args,
                "thought": thought,
                "status": "DIAGNOSIS_SUBMITTED",
                "remaining_queries": self.budget.remaining_queries,
                "remaining_remediations": self.budget.remaining_remediations,
            }
            res.trajectory.append(step_info)
            if self.on_step_callback:
                self.on_step_callback(step_info)
            return {"status": "Diagnosis recorded. Session complete."}, True

        return {"error": f"Ferramenta desconhecida: {tool_name}"}, False

