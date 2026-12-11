"""Persistência de relatórios JSON e formatação de resumos Markdown/Console."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Set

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

    def load_completed_run_keys(self, retry_api_errors: bool = True) -> Set[str]:
        """Lê `run_key` de todas as execuções já concluídas em `results_dir` (checkpoint/resume)."""
        completed: Set[str] = set()
        for p in self.results_dir.glob("run_*.json"):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    data = json.load(f)
                rk = (data.get("config") or {}).get("run_key")
                status = (data.get("outcome") or {}).get("status", "")
                if rk and (not retry_api_errors or status != "API_ERROR"):
                    completed.add(str(rk))
            except Exception:
                continue
        return completed

    def load_all_results(self, limit: int = 100) -> List[Dict[str, Any]]:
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
            f"RELATÓRIO AIOPSLAB: {ev.experiment_id}",
            "=" * 78,
            f"Modelo (OpenRouter)     : {ev.config.get('model')}",
            f"Modo / Korrel8r Params  : {ev.config.get('agent_mode')}{'-only' if ev.config.get('korrel8r_only') else ''} | limit={ev.config.get('korrel8r_object_limit')} | window={ev.config.get('korrel8r_window_seconds')}s | depth={ev.config.get('korrel8r_depth')} | exp={ev.config.get('korrel8r_exploration_mode')}",
            f"Problema / Tarefa       : {ev.problem.get('id')} ({ev.problem.get('task_type')})",
            "-" * 78,
            "1. DESFECHO (Oráculo AIOpsLab):",
            f"   Status Formal        : {ev.outcome.status}",
            f"   Sucesso (SR)         : {'SIM' if ev.outcome.success else 'NÃO'}",
            f"   Eval AIOpsLab        : {ev.outcome.aiopslab_eval}",
        ]
        if ev.outcome.failure_reason:
            lines.append(f"   Motivo               : {ev.outcome.failure_reason}")

        lines.extend(
            [
                "-" * 78,
                "2. OBSERVABILIDADE E DIAGNÓSTICO:",
                f"   Domínios Korrel8r    : {', '.join(ev.causal_accuracy.evidence_domains) or 'nenhum'}",
                f"   Resposta Submetida   : {ev.causal_accuracy.submitted_answer or '(mitigação sem texto)'}",
                "-" * 78,
                "3. TEMPOS (SEM TTD BIMODAL DE SETUP):",
                f"   Setup (Helm/Injeção) : {ev.timings.setup_seconds}s",
                f"   Tempo do Agente      : {ev.timings.agent_duration_seconds}s",
                f"   TTD / TTRC / TTM     : {ev.timings.ttd_seconds} / {ev.timings.ttrc_seconds} / {ev.timings.ttm_seconds}",
                "-" * 78,
                "4. EFICIÊNCIA E CUSTO:",
                f"   Passos Usados        : {ev.efficiency.steps_used} / {ev.efficiency.max_steps}",
                f"   Queries Korrel8r     : {ev.efficiency.queries_used} / {ev.efficiency.max_queries}",
                f"   Tokens (Prompt+Comp) : {ev.efficiency.prompt_tokens} + {ev.efficiency.completion_tokens} = {ev.efficiency.total_tokens}",
                f"   Custo Estimado (USD) : ${ev.efficiency.cost_usd:.6f}",
                "=" * 78,
            ]
        )
        return "\n".join(lines)

    @staticmethod
    def format_matrix_markdown(evaluations: List[ExperimentEvaluation]) -> str:
        header = (
            "| Modelo | Modo | Limit | Window (s) | Depth | Exploração | Problema | Status | Passos | Queries | "
            "Tokens | Tempo Agente (s) | Custo ($) |\n"
            "|---|---|---:|---:|---:|---|---|---|---|---:|---:|---:|---:|"
        )
        rows = [header]
        for ev in evaluations:
            win = ev.config.get("korrel8r_window_seconds")
            dep = ev.config.get("korrel8r_depth")
            exp = ev.config.get("korrel8r_exploration_mode") or "--"
            mode_str = str(ev.config.get("agent_mode", "korrel8r"))
            if mode_str == "korrel8r" and ev.config.get("korrel8r_only"):
                mode_str = "korrel8r-only"
            rows.append(
                f"| `{ev.config.get('model')}` "
                f"| `{mode_str}` "
                f"| `{ev.config.get('korrel8r_object_limit')}` "
                f"| `{win if win is not None else '--'}` "
                f"| `{dep if dep is not None else '--'}` "
                f"| `{exp}` "
                f"| `{ev.problem.get('id')}` "
                f"| **{ev.outcome.status}** "
                f"| {ev.efficiency.steps_used}/{ev.efficiency.max_steps} "
                f"| {ev.efficiency.queries_used}/{ev.efficiency.max_queries} "
                f"| {ev.efficiency.total_tokens} "
                f"| {ev.timings.agent_duration_seconds:.2f}s "
                f"| ${ev.efficiency.cost_usd:.5f} |"
            )

        agg = BenchmarkEvaluator.aggregate(evaluations)
        mttr_str = (
            f"{agg.avg_mttr_resolved_seconds:.2f}s"
            if agg.avg_mttr_resolved_seconds is not None
            else "--"
        )
        rows.extend(
            [
                "",
                "### Métricas Agregadas",
                f"- **Execuções**: {agg.total_runs}",
                f"- **Success Rate (SR)**: {agg.success_rate_pct}%",
                f"- **Diagnostic Rate (DR)**: {agg.diagnostic_accuracy_rate_pct}%",
                f"- **Budget Exhaustion Rate (BER)**: {agg.budget_exhaustion_rate_pct}%",
                f"- **Média de Passos / Queries Korrel8r**: {agg.avg_steps_used} / {agg.avg_queries_used}",
                f"- **Média de Tokens**: {agg.avg_total_tokens}",
                f"- **Tempo Médio do Agente**: {agg.avg_agent_duration_seconds}s",
                f"- **MTTR (apenas RESOLVED)**: {mttr_str}",
                f"- **Custo Total**: ${agg.total_cost_usd:.6f}",
            ]
        )
        return "\n".join(rows)
