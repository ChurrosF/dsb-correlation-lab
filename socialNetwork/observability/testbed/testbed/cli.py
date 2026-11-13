"""Interface de Linha de Comando (CLI) do Testbed Autônomo Korrel8r + OpenRouter."""

from __future__ import annotations

import argparse
import sys
from typing import List

from .chaos.catalog import SCENARIO_REGISTRY
from .config import TestbedConfig
from .evaluation.metrics import (
    CausalAccuracyMetrics,
    EfficiencyMetrics,
    ExperimentEvaluation,
    OutcomeMetrics,
    TimingMetrics,
)
from .evaluation.reporter import BenchmarkReporter
from .orchestrator import TestOrchestrator


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="testbed",
        description="Benchmark Autônomo de RCA e Remediação com LLMs (OpenRouter), krknctl e Korrel8r CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # Subcomando: run
    p_run = sub.add_parser(
        "run", help="Executa uma rodada de teste com um agente e limite específico"
    )
    p_run.add_argument(
        "--scenario",
        default="pod_kill",
        choices=sorted(SCENARIO_REGISTRY.keys()),
        help="Cenário de falha do catálogo (padrão: pod_kill)",
    )
    p_run.add_argument(
        "--target",
        default="user-service",
        help="Microsserviço alvo da falha (padrão: user-service)",
    )
    p_run.add_argument(
        "--model",
        default=None,
        help="Modelo no OpenRouter (ex: google/gemini-2.5-flash, anthropic/claude-3.5-sonnet)",
    )
    p_run.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Limite máximo de objetos retornados por query do Korrel8r (ex: 5, 20, 50, 100)",
    )
    p_run.add_argument(
        "--api-key",
        default=None,
        help="Chave OPENROUTER_API_KEY (opcional se já definida no ambiente)",
    )
    p_run.add_argument(
        "--no-workload",
        action="store_true",
        help="Desabilita o disparo automático de tráfego wrk2",
    )
    p_run.add_argument(
        "--alert-wait",
        type=int,
        default=None,
        help="Segundos máximos aguardando alerta Prometheus antes de acionar o agente",
    )
    p_run.add_argument(
        "--dry-run",
        action="store_true",
        help="Executa todo o fluxo em modo simulado (sem chamadas reais ao cluster ou OpenRouter)",
    )

    # Subcomando: matrix
    p_matrix = sub.add_parser(
        "matrix",
        help="Executa uma bateria comparativa variando modelos e limites de objetos do Korrel8r",
    )
    p_matrix.add_argument(
        "--scenario",
        default="pod_kill",
        choices=sorted(SCENARIO_REGISTRY.keys()),
        help="Cenário de falha do catálogo (padrão: pod_kill)",
    )
    p_matrix.add_argument(
        "--target",
        default="user-service",
        help="Microsserviço alvo da falha (padrão: user-service)",
    )
    p_matrix.add_argument(
        "--models",
        default="google/gemini-2.5-flash",
        help="Lista de modelos separados por vírgula",
    )
    p_matrix.add_argument(
        "--limits",
        default="5,20,50,100",
        help="Lista de limites de objetos do Korrel8r separados por vírgula (padrão: 5,20,50,100)",
    )
    p_matrix.add_argument(
        "--repetitions",
        type=int,
        default=1,
        help="Número de repetições por combinação (padrão: 1)",
    )
    p_matrix.add_argument(
        "--api-key",
        default=None,
        help="Chave OPENROUTER_API_KEY",
    )
    p_matrix.add_argument(
        "--no-workload",
        action="store_true",
        help="Desabilita o disparo de tráfego wrk2",
    )
    p_matrix.add_argument(
        "--dry-run",
        action="store_true",
        help="Executa a matriz em modo simulado",
    )

    # Subcomando: list-scenarios
    sub.add_parser(
        "list-scenarios", help="Lista todos os cenários de falha disponíveis"
    )

    # Subcomando: results
    p_res = sub.add_parser(
        "results", help="Exibe tabela consolidada dos resultados salvos em results/"
    )
    p_res.add_argument(
        "--last",
        type=int,
        default=20,
        help="Número de execuções recentes para exibir (padrão: 20)",
    )

    return parser


def _dict_to_eval(d: dict) -> ExperimentEvaluation:
    return ExperimentEvaluation(
        experiment_id=d.get("experiment_id", ""),
        timestamp=d.get("timestamp", ""),
        config=d.get("config", {}),
        scenario=d.get("scenario", {}),
        outcome=OutcomeMetrics(**d.get("outcome", {"status": "UNKNOWN", "success": False})),
        causal_accuracy=CausalAccuracyMetrics(
            **d.get(
                "causal_accuracy",
                {
                    "component_hit": False,
                    "fault_match": False,
                    "evidence_domains": [],
                    "hallucinated_component": False,
                    "submitted_component": "",
                    "submitted_fault_category": "",
                    "submitted_explanation": "",
                },
            )
        ),
        timings=TimingMetrics(
            **d.get(
                "timings",
                {
                    "ttd_seconds": None,
                    "ttrc_seconds": None,
                    "ttr_seconds": None,
                    "ttrec_seconds": 0.0,
                },
            )
        ),
        efficiency=EfficiencyMetrics(
            **d.get(
                "efficiency",
                {
                    "turns_used": 0,
                    "max_turns": 10,
                    "queries_used": 0,
                    "max_queries": 10,
                    "remediations_used": 0,
                    "max_remediations": 2,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                    "cost_usd": 0.0,
                    "token_efficiency_ratio": 0.0,
                },
            )
        ),
        trajectory=d.get("trajectory", []),
    )


def main(argv: List[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    config = TestbedConfig.load()

    if args.command == "list-scenarios":
        print("Cenários de caos disponíveis no catálogo:")
        for name, cls in sorted(SCENARIO_REGISTRY.items()):
            inst = cls()
            gt = inst.get_ground_truth()
            print(
                f"  - {name:<16} : {cls.description} "
                f"(Categoria: {gt.fault_category}, Domínios: {','.join(gt.expected_evidence_domains)})"
            )
        return 0

    if args.command == "results":
        reporter = BenchmarkReporter(config.results_dir)
        raw_list = reporter.load_all_results(limit=args.last)
        if not raw_list:
            print(f"Nenhum resultado encontrado em {config.results_dir}")
            return 0
        evals = [_dict_to_eval(item) for item in raw_list]
        print(BenchmarkReporter.format_matrix_markdown(evals))
        return 0

    orchestrator = TestOrchestrator(config=config)

    if args.command == "run":
        orchestrator.run_single_experiment(
            scenario_name=args.scenario,
            target_service=args.target,
            model=args.model,
            korrel8r_limit=args.limit,
            api_key=args.api_key,
            enable_workload=False if args.no_workload else None,
            alert_wait_seconds=args.alert_wait,
            dry_run=args.dry_run,
            verbose=True,
        )
        return 0

    if args.command == "matrix":
        models = [m.strip() for m in args.models.split(",") if m.strip()]
        limits = [int(x.strip()) for x in args.limits.split(",") if x.strip()]
        orchestrator.run_matrix(
            scenario_name=args.scenario,
            target_service=args.target,
            models=models,
            limits=limits,
            repetitions=args.repetitions,
            api_key=args.api_key,
            enable_workload=False if args.no_workload else None,
            dry_run=args.dry_run,
        )
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
