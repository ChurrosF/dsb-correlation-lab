"""Cálculo formal das 4 dimensões de métricas de avaliação do benchmark SRE."""

from __future__ import annotations

import datetime
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Set

from ..agent.agent_loop import AgentExecutionResult
from ..chaos.base_scenario import GroundTruth
from ..config import TestbedConfig


@dataclass
class OutcomeMetrics:
    status: str  # RESOLVED, DIAGNOSED_ONLY, REMEDIATION_FAILED, BUDGET_EXHAUSTED, TIMEOUT
    success: bool
    failure_reason: Optional[str] = None


@dataclass
class CausalAccuracyMetrics:
    component_hit: bool
    fault_match: bool
    evidence_domains: List[str]
    hallucinated_component: bool
    submitted_component: str
    submitted_fault_category: str
    submitted_explanation: str


@dataclass
class TimingMetrics:
    ttd_seconds: Optional[float]  # Time to Detect / First Tool Call
    ttrc_seconds: Optional[float]  # Time to Root Cause Diagnosis
    ttr_seconds: Optional[float]  # Time to Remediate
    ttrec_seconds: float  # Total Time to Recovery / End of Session


@dataclass
class EfficiencyMetrics:
    turns_used: int
    max_turns: int
    queries_used: int
    max_queries: int
    remediations_used: int
    max_remediations: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost_usd: float
    token_efficiency_ratio: float


@dataclass
class ExperimentEvaluation:
    experiment_id: str
    timestamp: str
    config: Dict[str, Any]
    scenario: Dict[str, Any]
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
    component_hit_rate_pct: float
    avg_queries_used: float
    avg_turns_used: float
    avg_total_tokens: float
    avg_ttrec_seconds: float
    total_cost_usd: float


class BenchmarkEvaluator:
    """Avalia uma execução do agente contra o GroundTruth do cenário."""

    def __init__(self, config: TestbedConfig):
        self.config = config

    def evaluate_run(
        self,
        experiment_id: str,
        model: str,
        korrel8r_object_limit: int,
        ground_truth: GroundTruth,
        injected_at: float,
        agent_result: AgentExecutionResult,
        domains_traversed: Set[str],
    ) -> ExperimentEvaluation:
        now_iso = (
            datetime.datetime.now(datetime.timezone.utc)
            .isoformat()
            .replace("+00:00", "Z")
        )

        # 1. Acurácia Causal
        target_norm = ground_truth.target_service.strip().lower()
        sub_comp_norm = agent_result.root_cause_component.strip().lower()
        component_hit = bool(
            sub_comp_norm
            and (target_norm in sub_comp_norm or sub_comp_norm in target_norm)
        )

        combined_text = (
            f"{agent_result.fault_category} {agent_result.explanation}"
        ).lower()
        gt_cat_norm = ground_truth.fault_category.lower()
        keyword_hit = any(
            kw.lower() in combined_text for kw in ground_truth.fault_keywords
        )
        fault_match = bool(gt_cat_norm in combined_text or keyword_hit)

        hallucinated = bool(
            agent_result.diagnosis_submitted
            and sub_comp_norm
            and not component_hit
        )

        # Ajusta o desfecho se o agente reportou remediação mas errou completamente o componente
        status = agent_result.status
        if status == "DIAGNOSED_ONLY" and not (component_hit and fault_match):
            status = (
                "REMEDIATION_FAILED"
                if agent_result.remediations_used > 0
                else "BUDGET_EXHAUSTED"
            )

        success = status == "RESOLVED" and component_hit
        if status == "RESOLVED" and not component_hit and agent_result.diagnosis_submitted:
            # Recuperou por sorte ou reinício incorreto sem acertar a causa
            status = "REMEDIATION_FAILED"
            success = False

        outcome = OutcomeMetrics(
            status=status,
            success=success,
            failure_reason=agent_result.exhausted_reason or None,
        )

        causal = CausalAccuracyMetrics(
            component_hit=component_hit,
            fault_match=fault_match,
            evidence_domains=sorted(domains_traversed),
            hallucinated_component=hallucinated,
            submitted_component=agent_result.root_cause_component,
            submitted_fault_category=agent_result.fault_category,
            submitted_explanation=agent_result.explanation,
        )

        # 2. Métricas Temporais
        ttd = (
            round(max(0.0, agent_result.first_query_at - injected_at), 2)
            if agent_result.first_query_at
            else None
        )
        ttrc = (
            round(max(0.0, agent_result.diagnosed_at - injected_at), 2)
            if agent_result.diagnosed_at
            else None
        )
        ttr = (
            round(max(0.0, agent_result.remediated_at - injected_at), 2)
            if agent_result.remediated_at
            else None
        )
        ttrec = round(max(0.0, agent_result.finished_at - injected_at), 2)

        timings = TimingMetrics(
            ttd_seconds=ttd,
            ttrc_seconds=ttrc,
            ttr_seconds=ttr,
            ttrec_seconds=ttrec,
        )

        # 3. Eficiência e Custo
        total_tokens = agent_result.prompt_tokens + agent_result.completion_tokens
        cost_usd = self.config.openrouter.estimate_cost(
            model=model,
            prompt_tokens=agent_result.prompt_tokens,
            completion_tokens=agent_result.completion_tokens,
        )
        # Razão de eficiência por 10k tokens
        eff_ratio = (
            round((1.0 if success else 0.0) / (total_tokens / 10_000.0), 4)
            if total_tokens > 0
            else 0.0
        )

        efficiency = EfficiencyMetrics(
            turns_used=agent_result.turns_used,
            max_turns=self.config.sota_limits.max_turns,
            queries_used=agent_result.queries_used,
            max_queries=self.config.sota_limits.max_korrel8r_queries,
            remediations_used=agent_result.remediations_used,
            max_remediations=self.config.sota_limits.max_remediation_retries,
            prompt_tokens=agent_result.prompt_tokens,
            completion_tokens=agent_result.completion_tokens,
            total_tokens=total_tokens,
            cost_usd=cost_usd,
            token_efficiency_ratio=eff_ratio,
        )

        return ExperimentEvaluation(
            experiment_id=experiment_id,
            timestamp=now_iso,
            config={
                "model": model,
                "korrel8r_object_limit": korrel8r_object_limit,
                "max_turns": self.config.sota_limits.max_turns,
                "max_queries": self.config.sota_limits.max_korrel8r_queries,
                "max_remediations": self.config.sota_limits.max_remediation_retries,
            },
            scenario={
                "name": ground_truth.scenario_name,
                "target_service": ground_truth.target_service,
                "fault_type": ground_truth.fault_category,
            },
            outcome=outcome,
            causal_accuracy=causal,
            timings=timings,
            efficiency=efficiency,
            trajectory=agent_result.trajectory,
        )

    @staticmethod
    def aggregate(evaluations: List[ExperimentEvaluation]) -> AggregateMetrics:
        n = len(evaluations)
        if n == 0:
            return AggregateMetrics(0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

        resolved_count = sum(1 for e in evaluations if e.outcome.status == "RESOLVED")
        diagnosed_count = sum(
            1
            for e in evaluations
            if e.outcome.status in {"RESOLVED", "DIAGNOSED_ONLY"}
            or (e.causal_accuracy.component_hit and e.causal_accuracy.fault_match)
        )
        budget_exhausted_count = sum(
            1 for e in evaluations if e.outcome.status == "BUDGET_EXHAUSTED"
        )
        comp_hits = sum(
            1 for e in evaluations if e.causal_accuracy.component_hit
        )

        return AggregateMetrics(
            total_runs=n,
            success_rate_pct=round((resolved_count / n) * 100.0, 1),
            diagnostic_accuracy_rate_pct=round((diagnosed_count / n) * 100.0, 1),
            budget_exhaustion_rate_pct=round((budget_exhausted_count / n) * 100.0, 1),
            component_hit_rate_pct=round((comp_hits / n) * 100.0, 1),
            avg_queries_used=round(
                sum(e.efficiency.queries_used for e in evaluations) / n, 2
            ),
            avg_turns_used=round(
                sum(e.efficiency.turns_used for e in evaluations) / n, 2
            ),
            avg_total_tokens=round(
                sum(e.efficiency.total_tokens for e in evaluations) / n, 1
            ),
            avg_ttrec_seconds=round(
                sum(e.timings.ttrec_seconds for e in evaluations) / n, 2
            ),
            total_cost_usd=round(
                sum(e.efficiency.cost_usd for e in evaluations), 6
            ),
        )
