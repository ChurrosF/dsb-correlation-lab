"""Gerador de relatórios JSON e tabelas Markdown/Console para os experimentos."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from .metrics import BenchmarkEvaluator, ExperimentEvaluation


class BenchmarkReporter:
    """Salva artefatos JSON de execução e formata tabelas comparativas."""

    def __init__(self, results_dir: Path):
        self.results_dir = results_dir
        self.results_dir.mkdir(parents=True, exist_ok=True)

    def save_evaluation(self, evaluation: ExperimentEvaluation) -> Path:
        file_path = self.results_dir / f"run_{evaluation.experiment_id}.json"
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(evaluation.to_dict(), f, indent=2, ensure_ascii=False)
        return file_path

    def load_all_results(self, limit: int = 50) -> List[Dict[str, Any]]:
        files = sorted(
            self.results_dir.glob("run_*.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        results: List[Dict[str, Any]] = []
        for p in files[:limit]:
            try:
                with open(p, "r", encoding="utf-8") as f:
                    results.append(json.load(f))
            except Exception:
                continue
        return results

    @staticmethod
    def format_single_summary(ev: ExperimentEvaluation) -> str:
        lines = [
            "=" * 78,
            f"RELATÓRIO DE EXECUÇÃO: {ev.experiment_id}",
            "=" * 78,
            f"Modelo (OpenRouter)     : {ev.config.get('model')}",
            f"Limite Objetos Korrel8r : --limit {ev.config.get('korrel8r_object_limit')}",
            f"Cenário / Alvo          : {ev.scenario.get('name')} ({ev.scenario.get('target_service')})",
            "-" * 78,
            "1. DESFECHO OPERACIONAL (Outcome):",
            f"   Status Formal        : {ev.outcome.status}",
            f"   Sucesso Pleno (SR)   : {'SIM' if ev.outcome.success else 'NÃO'}",
        ]
        if ev.outcome.failure_reason:
            lines.append(f"   Motivo Limite/Falha  : {ev.outcome.failure_reason}")

        lines.extend(
            [
                "-" * 78,
                "2. ACURÁCIA CAUSAL (Ground Truth Alignment):",
                f"   Top-1 Component Hit  : {'SIM' if ev.causal_accuracy.component_hit else 'NÃO'} (Submetido: '{ev.causal_accuracy.submitted_component}')",
                f"   Fault Category Match : {'SIM' if ev.causal_accuracy.fault_match else 'NÃO'} (Submetido: '{ev.causal_accuracy.submitted_fault_category}')",
                f"   Domínios Percorridos : {', '.join(ev.causal_accuracy.evidence_domains) or 'nenhum'}",
                f"   Alucinação de Alvo   : {'SIM' if ev.causal_accuracy.hallucinated_component else 'NÃO'}",
                "-" * 78,
                "3. LATÊNCIA E TIMINGS:",
                f"   TTD (1ª Consulta)    : {ev.timings.ttd_seconds}s",
                f"   TTRC (Diagnóstico)   : {ev.timings.ttrc_seconds}s",
                f"   TTR (Remediação)     : {ev.timings.ttr_seconds}s",
                f"   TTRec (Total Sessão) : {ev.timings.ttrec_seconds}s",
                "-" * 78,
                "4. EFICIÊNCIA DE CONTEXTO E CUSTO:",
                f"   Turnos ReAct Usados  : {ev.efficiency.turns_used} / {ev.efficiency.max_turns}",
                f"   Queries Korrel8r     : {ev.efficiency.queries_used} / {ev.efficiency.max_queries}",
                f"   Retries Remediação   : {ev.efficiency.remediations_used} / {ev.efficiency.max_remediations}",
                f"   Tokens (Prompt/Comp) : {ev.efficiency.prompt_tokens} + {ev.efficiency.completion_tokens} = {ev.efficiency.total_tokens}",
                f"   Custo Estimado (USD) : ${ev.efficiency.cost_usd:.6f}",
                "=" * 78,
            ]
        )
        return "\n".join(lines)

    @staticmethod
    def format_matrix_markdown(evaluations: List[ExperimentEvaluation]) -> str:
        header = (
            "| Modelo | Korrel8r Limit | Status | Comp. Hit | Fault Match | "
            "Queries | Remediações | Tokens | TTRec (s) | Custo ($) |\n"
            "|---|---:|---|:---:|:---:|---:|---:|---:|---:|---:|"
        )
        rows = [header]
        for ev in evaluations:
            rows.append(
                f"| `{ev.config.get('model')}` "
                f"| `{ev.config.get('korrel8r_object_limit')}` "
                f"| **{ev.outcome.status}** "
                f"| {'✅' if ev.causal_accuracy.component_hit else '❌'} "
                f"| {'✅' if ev.causal_accuracy.fault_match else '❌'} "
                f"| {ev.efficiency.queries_used}/{ev.efficiency.max_queries} "
                f"| {ev.efficiency.remediations_used}/{ev.efficiency.max_remediations} "
                f"| {ev.efficiency.total_tokens} "
                f"| {ev.timings.ttrec_seconds:.1f}s "
                f"| ${ev.efficiency.cost_usd:.5f} |"
            )

        agg = BenchmarkEvaluator.aggregate(evaluations)
        rows.extend(
            [
                "",
                "### Métricas Agregadas da Matriz",
                f"- **Total de Execuções**: {agg.total_runs}",
                f"- **Success Rate (SR - RESOLVED)**: {agg.success_rate_pct}%",
                f"- **Diagnostic Accuracy Rate (DR)**: {agg.diagnostic_accuracy_rate_pct}%",
                f"- **Budget Exhaustion Rate (BER)**: {agg.budget_exhaustion_rate_pct}%",
                f"- **Top-1 Component Hit Rate**: {agg.component_hit_rate_pct}%",
                f"- **Média de Queries Korrel8r**: {agg.avg_queries_used}",
                f"- **Média de Tokens por Sessão**: {agg.avg_total_tokens}",
                f"- **MTTR Médio (TTRec)**: {agg.avg_ttrec_seconds}s",
                f"- **Custo Total Acumulado**: ${agg.total_cost_usd:.6f}",
            ]
        )
        return "\n".join(rows)

