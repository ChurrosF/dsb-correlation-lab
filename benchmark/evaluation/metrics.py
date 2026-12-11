"""Cálculo de métricas sobre sessões do AIOpsLab (sem TTD bimodal e MTTR apenas em RESOLVED)."""

from __future__ import annotations

import datetime
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Set

from ..config import BenchmarkConfig

if TYPE_CHECKING:
    from ..agent.aiopslab_agent import Korrel8rAIOpsLabAgent
    from ..integration.problems import ProblemSpec


@dataclass
class OutcomeMetrics:
    status: str  # RESOLVED, FAILED, BUDGET_EXHAUSTED, TIMEOUT, API_ERROR
    success: bool
    aiopslab_eval: Dict[str, Any] = field(default_factory=dict)
    failure_reason: Optional[str] = None


@dataclass
class CausalAccuracyMetrics:
    detection_hit: Optional[bool]
    component_hit: Optional[bool]
    evidence_domains: List[str]
    submitted_answer: str


@dataclass
class TimingMetrics:
    setup_seconds: float  # Tempo de deploy/injeção/estabilização (fora do cronômetro do agente)
    agent_duration_seconds: float  # Tempo efetivo do agente no loop AIOpsLab
    ttd_seconds: Optional[float]  # Time to Detect (tarefas detection)
    ttrc_seconds: Optional[float]  # Time to Root Cause / Localization (tarefas localization/analysis)
    ttm_seconds: Optional[float]  # Time to Mitigate / MTTR (apenas tarefas mitigation resolvidas)


@dataclass
class EfficiencyMetrics:
    steps_used: int
    max_steps: int
    queries_used: int
    max_queries: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost_usd: float
    token_efficiency_ratio: float


@dataclass
class ExperimentEvaluation:
    experiment_id: str
    timestamp: str
    framework: str
    config: Dict[str, Any]
    problem: Dict[str, Any]
    outcome: OutcomeMetrics
    causal_accuracy: CausalAccuracyMetrics
    timings: TimingMetrics
    efficiency: EfficiencyMetrics
    trajectory: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class AggregateMetrics:
    total_runs: int
    success_rate_pct: float  # SR
    diagnostic_accuracy_rate_pct: float  # DR
    budget_exhaustion_rate_pct: float  # BER
    avg_steps_used: float
    avg_queries_used: float
    avg_total_tokens: float
    avg_agent_duration_seconds: float
    avg_mttr_resolved_seconds: Optional[float]
    total_cost_usd: float


def _extract_aiopslab_success(aiopslab_eval: Dict[str, Any]) -> bool:
    if not aiopslab_eval:
        return False
    if "success" in aiopslab_eval:
        val = aiopslab_eval["success"]
        if isinstance(val, bool):
            return val
        return str(val).strip().lower() in {"true", "1", "yes", "correct", "pass", "passed"}
    for key in ("Detection Accuracy", "Localization Accuracy", "Analysis Accuracy", "Mitigation"):
        if key in aiopslab_eval:
            val = str(aiopslab_eval[key]).strip().lower()
            if val in {"correct", "true", "pass", "passed", "1.0", "100"}:
                return True
    return False


class BenchmarkEvaluator:
    """Converte o resultado da sessão AIOpsLab em métricas padronizadas."""

    def __init__(self, config: BenchmarkConfig):
        self.config = config

    def evaluate_aiopslab_run(
        self,
        experiment_id: str,
        spec: ProblemSpec,
        model: str,
        agent_mode: str,
        korrel8r_object_limit: int,
        max_steps: int,
        max_queries: int,
        agent: Korrel8rAIOpsLabAgent,
        domains_traversed: Set[str],
        aiopslab_eval: Dict[str, Any],
        setup_seconds: float,
        session_started_at: float,
        finished_at: float,
        korrel8r_window_seconds: Optional[int] = None,
        korrel8r_depth: Optional[int] = None,
        korrel8r_exploration_mode: Optional[str] = None,
        korrel8r_only: bool = False,
        ofat_factor: Optional[str] = None,
        repetition: Optional[int] = None,
        run_key: Optional[str] = None,
    ) -> ExperimentEvaluation:
        now_iso = (
            datetime.datetime.now(datetime.timezone.utc)
            .isoformat()
            .replace("+00:00", "Z")
        )

        success = _extract_aiopslab_success(aiopslab_eval)
        agent_duration = round(max(0.0, finished_at - session_started_at), 2)

        failure_reason: Optional[str] = None
        if agent.api_error:
            status = "API_ERROR"
            success = False
            failure_reason = agent.api_error
        elif agent.budget.is_timed_out() and not success:
            status = "TIMEOUT"
            failure_reason = f"TIMEOUT ({agent.budget.timeout_seconds}s)"
        elif success:
            status = "RESOLVED"
        elif not agent.submitted and agent.steps_used >= max_steps:
            status = "BUDGET_EXHAUSTED"
            failure_reason = f"MAX_STEPS ({max_steps} passos atingidos sem submit)"
        else:
            status = "FAILED"
            failure_reason = agent.budget.exhausted_reason or None

        # Acurácia causal / tarefa
        det_hit: Optional[bool] = None
        comp_hit: Optional[bool] = None
        if spec.task_type == "detection":
            det_hit = success
        elif spec.task_type in {"localization", "analysis"}:
            comp_hit = success
        else:
            # Em mitigação, verifica se o serviço alvo aparece na resposta ou se a mitigação funcionou
            ans_low = agent.submitted_answer.lower()
            comp_hit = bool(
                success
                or (spec.target_service and spec.target_service.lower() in ans_low)
            )

        # Métricas temporais (estritamente sobre o tempo do agente, sem setup/TTD bimodal)
        ttd: Optional[float] = None
        ttrc: Optional[float] = None
        ttm: Optional[float] = None
        if spec.task_type == "detection" and agent.submitted:
            ttd = round(float(aiopslab_eval.get("TTD", agent_duration)), 2)
        elif spec.task_type == "localization" and agent.submitted:
            raw_ttrc = aiopslab_eval.get("TTL", aiopslab_eval.get("TTRC", agent_duration))
            ttrc = round(float(raw_ttrc), 2)
        elif spec.task_type == "analysis" and agent.submitted:
            raw_ttrc = aiopslab_eval.get("TTA", aiopslab_eval.get("TTRC", agent_duration))
            ttrc = round(float(raw_ttrc), 2)
        elif spec.task_type == "mitigation" and success:
            ttm = round(float(aiopslab_eval.get("TTM", agent_duration)), 2)

        total_tokens = agent.prompt_tokens + agent.completion_tokens
        cost_usd = self.config.openrouter.estimate_cost(
            model=model,
            prompt_tokens=agent.prompt_tokens,
            completion_tokens=agent.completion_tokens,
        )
        eff_ratio = (
            round((1.0 if success else 0.0) / (total_tokens / 10_000.0), 4)
            if total_tokens > 0
            else 0.0
        )

        config_meta: Dict[str, Any] = {
            "model": model,
            "agent_mode": agent_mode,
            "korrel8r_only": bool(korrel8r_only) if agent_mode == "korrel8r" else False,
            "korrel8r_object_limit": korrel8r_object_limit,
            "korrel8r_window_seconds": korrel8r_window_seconds,
            "korrel8r_depth": korrel8r_depth,
            "korrel8r_exploration_mode": korrel8r_exploration_mode,
            "max_steps": max_steps,
            "max_queries": max_queries,
            "app_namespace": self.config.aiopslab.app_namespace,
        }
        if ofat_factor is not None:
            config_meta["ofat_factor"] = ofat_factor
        if repetition is not None:
            config_meta["repetition"] = repetition
        if run_key is not None:
            config_meta["run_key"] = run_key

        return ExperimentEvaluation(
            experiment_id=experiment_id,
            timestamp=now_iso,
            framework="aiopslab",
            config=config_meta,
            problem={
                "id": spec.problem_id,
                "scenario_group": getattr(spec, "scenario_group", ""),
                "task_type": spec.task_type,
                "app": "social-network",
                "target_service": spec.target_service,
                "fault_type": spec.fault_type,
                "source": spec.source,
            },
            outcome=OutcomeMetrics(
                status=status,
                success=success,
                aiopslab_eval=dict(aiopslab_eval or {}),
                failure_reason=failure_reason,
            ),
            causal_accuracy=CausalAccuracyMetrics(
                detection_hit=det_hit,
                component_hit=comp_hit,
                evidence_domains=sorted(domains_traversed),
                submitted_answer=agent.submitted_answer,
            ),
            timings=TimingMetrics(
                setup_seconds=setup_seconds,
                agent_duration_seconds=agent_duration,
                ttd_seconds=ttd,
                ttrc_seconds=ttrc,
                ttm_seconds=ttm,
            ),
            efficiency=EfficiencyMetrics(
                steps_used=agent.steps_used,
                max_steps=max_steps,
                queries_used=max(agent.korrel8r_queries_used, agent.budget.queries_used),
                max_queries=max_queries,
                prompt_tokens=agent.prompt_tokens,
                completion_tokens=agent.completion_tokens,
                total_tokens=total_tokens,
                cost_usd=cost_usd,
                token_efficiency_ratio=eff_ratio,
            ),
            trajectory=agent.trajectory,
        )

    @staticmethod
    def aggregate(evaluations: List[ExperimentEvaluation]) -> AggregateMetrics:
        total = len(evaluations)
        if total == 0:
            return AggregateMetrics(0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, None, 0.0)

        resolved = [e for e in evaluations if e.outcome.status == "RESOLVED"]
        diag_hits = sum(
            1
            for e in evaluations
            if e.outcome.success
            or e.causal_accuracy.component_hit is True
            or e.causal_accuracy.detection_hit is True
        )
        budget_ex = sum(
            1 for e in evaluations if e.outcome.status in {"BUDGET_EXHAUSTED", "TIMEOUT"}
        )

        resolved_times = [
            e.timings.ttm_seconds
            if e.timings.ttm_seconds is not None
            else e.timings.agent_duration_seconds
            for e in resolved
        ]
        avg_mttr = (
            round(sum(resolved_times) / len(resolved_times), 2)
            if resolved_times
            else None
        )

        return AggregateMetrics(
            total_runs=total,
            success_rate_pct=round((len(resolved) / total) * 100.0, 1),
            diagnostic_accuracy_rate_pct=round((diag_hits / total) * 100.0, 1),
            budget_exhaustion_rate_pct=round((budget_ex / total) * 100.0, 1),
            avg_steps_used=round(
                sum(e.efficiency.steps_used for e in evaluations) / total, 2
            ),
            avg_queries_used=round(
                sum(e.efficiency.queries_used for e in evaluations) / total, 2
            ),
            avg_total_tokens=round(
                sum(e.efficiency.total_tokens for e in evaluations) / total, 1
            ),
            avg_agent_duration_seconds=round(
                sum(e.timings.agent_duration_seconds for e in evaluations) / total, 2
            ),
            avg_mttr_resolved_seconds=avg_mttr,
            total_cost_usd=round(sum(e.efficiency.cost_usd for e in evaluations), 6),
        )
