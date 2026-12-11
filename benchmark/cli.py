"""CLI principal do benchmark SocialNetwork + Korrel8r integrado ao AIOpsLab."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List

from .config import (
    BenchmarkConfig,
    OFAT_BASELINE_DEPTH,
    OFAT_BASELINE_EXPLORATION,
    OFAT_BASELINE_LIMIT,
    OFAT_BASELINE_WINDOW,
    OFAT_DEFAULT_DEPTHS,
    OFAT_DEFAULT_EXPLORATIONS,
    OFAT_DEFAULT_LIMITS,
    OFAT_DEFAULT_MODELS,
    OFAT_DEFAULT_REPETITIONS,
    OFAT_DEFAULT_SCENARIOS,
    OFAT_DEFAULT_TASKS,
    OFAT_DEFAULT_WINDOWS,
)
from .evaluation import paper_table
from .evaluation.metrics import (
    CausalAccuracyMetrics,
    EfficiencyMetrics,
    ExperimentEvaluation,
    OutcomeMetrics,
    TimingMetrics,
)
from .evaluation.reporter import BenchmarkReporter
from .integration.orchestrator_bridge import OrchestratorBridge
from .integration.problems import list_social_network_problems


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="benchmark",
        description="Benchmark AIOpsLab (DeathStarBench SocialNetwork) com Agente OpenRouter + Korrel8r",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # list-problems
    sub.add_parser(
        "list-problems",
        help="Lista os problemas do SocialNetwork disponíveis (customizados + nativos AIOpsLab)",
    )

    # run
    p_run = sub.add_parser("run", help="Executa uma rodada individual via AIOpsLab")
    p_run.add_argument(
        "--problem",
        default=None,
        help="ID do problema AIOpsLab (padrão definido em config.yaml)",
    )
    p_run.add_argument("--model", default=None, help="Modelo OpenRouter")
    p_run.add_argument(
        "--mode",
        choices=["korrel8r", "baseline"],
        default=None,
        help="Modo de observabilidade: 'korrel8r' ou 'baseline' (nativo AIOpsLab)",
    )
    p_run.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Limite máximo de objetos por query do Korrel8r (ex: 5, 10, 25, 50, 100)",
    )
    p_run.add_argument(
        "--window",
        type=int,
        default=None,
        help="Janela deslizante de coleta do Korrel8r em segundos (ex: 60, 300, 900, 1800)",
    )
    p_run.add_argument(
        "--depth",
        type=int,
        default=None,
        help="Profundidade fixa da busca por vizinhança no Korrel8r (ex: 1, 3, 5)",
    )
    p_run.add_argument(
        "--exploration",
        default=None,
        help="Método de exploração do Korrel8r: neighbours (vizinhança), goals (objetivo) ou both (ambos)",
    )
    p_run.add_argument(
        "--korrel8r-only",
        action="store_true",
        help="Desabilita exec_shell e restringe o agente exclusivamente às ferramentas do Korrel8r (incluindo domains/classes/help)",
    )
    p_run.add_argument("--results-dir", default=None, help="Diretório alternativo para salvar JSONs")
    p_run.add_argument("--max-steps", type=int, default=None, help="Máximo de passos na sessão")
    p_run.add_argument("--api-key", default=None, help="Chave OPENROUTER_API_KEY")
    p_run.add_argument(
        "--dry-run",
        action="store_true",
        help="Executa todo o pipeline AIOpsLab em modo simulado (sem cluster nem API)",
    )

    # matrix
    p_mat = sub.add_parser(
        "matrix",
        help="Executa matriz comparativa variando modelos, limites Korrel8r e repetições",
    )
    p_mat.add_argument("--problem", default=None, help="ID do problema AIOpsLab")
    p_mat.add_argument(
        "--models",
        default=None,
        help="Lista de modelos OpenRouter separados por vírgula",
    )
    p_mat.add_argument(
        "--mode",
        choices=["korrel8r", "baseline"],
        default=None,
        help="Modo do agente (korrel8r ou baseline)",
    )
    p_mat.add_argument(
        "--limits",
        default="5,10,25,50,100",
        help="Lista de limites Korrel8r separados por vírgula (padrão: 5,10,25,50,100)",
    )
    p_mat.add_argument("--window", type=int, default=None, help="Janela deslizante em segundos")
    p_mat.add_argument("--depth", type=int, default=None, help="Profundidade fixa do Korrel8r")
    p_mat.add_argument("--exploration", default=None, help="Modo de exploração (neighbours/goals/both)")
    p_mat.add_argument(
        "--korrel8r-only",
        action="store_true",
        help="Desabilita exec_shell e restringe o agente exclusivamente às ferramentas do Korrel8r",
    )
    p_mat.add_argument("--results-dir", default=None, help="Diretório alternativo para salvar JSONs")
    p_mat.add_argument("--repetitions", type=int, default=1, help="Repetições por combinação")
    p_mat.add_argument("--max-steps", type=int, default=None, help="Máximo de passos por sessão")
    p_mat.add_argument("--api-key", default=None, help="Chave OPENROUTER_API_KEY")
    p_mat.add_argument("--dry-run", action="store_true", help="Executa em modo simulado")

    # ofat
    p_ofat = sub.add_parser(
        "ofat",
        help="Executa varredura OFAT de parâmetros do Korrel8r (window, limit, depth, exploration) com checkpoint/resume",
    )
    p_ofat.add_argument(
        "--models",
        default=",".join(OFAT_DEFAULT_MODELS),
        help=f"Modelos separados por vírgula (padrão: {','.join(OFAT_DEFAULT_MODELS)})",
    )
    p_ofat.add_argument(
        "--scenarios",
        default=",".join(OFAT_DEFAULT_SCENARIOS),
        help=f"Cenários separados por vírgula (padrão: {','.join(OFAT_DEFAULT_SCENARIOS)})",
    )
    p_ofat.add_argument(
        "--tasks",
        default=",".join(OFAT_DEFAULT_TASKS),
        help=f"Tarefas separadas por vírgula (padrão: {','.join(OFAT_DEFAULT_TASKS)})",
    )
    p_ofat.add_argument(
        "--windows",
        default=",".join(map(str, OFAT_DEFAULT_WINDOWS)),
        help=f"Janelas em segundos (padrão: {','.join(map(str, OFAT_DEFAULT_WINDOWS))})",
    )
    p_ofat.add_argument(
        "--limits",
        default=",".join(map(str, OFAT_DEFAULT_LIMITS)),
        help=f"Limites de objetos (padrão: {','.join(map(str, OFAT_DEFAULT_LIMITS))})",
    )
    p_ofat.add_argument(
        "--depths",
        default=",".join(map(str, OFAT_DEFAULT_DEPTHS)),
        help=f"Profundidades (padrão: {','.join(map(str, OFAT_DEFAULT_DEPTHS))})",
    )
    p_ofat.add_argument(
        "--explorations",
        default=",".join(OFAT_DEFAULT_EXPLORATIONS),
        help=f"Métodos de exploração (padrão: {','.join(OFAT_DEFAULT_EXPLORATIONS)})",
    )
    p_ofat.add_argument("--default-window", type=int, default=OFAT_BASELINE_WINDOW)
    p_ofat.add_argument("--default-limit", type=int, default=OFAT_BASELINE_LIMIT)
    p_ofat.add_argument("--default-depth", type=int, default=OFAT_BASELINE_DEPTH)
    p_ofat.add_argument("--default-exploration", default=OFAT_BASELINE_EXPLORATION)
    p_ofat.add_argument("--repetitions", type=int, default=OFAT_DEFAULT_REPETITIONS)
    p_ofat.add_argument("--cooldown", type=int, default=3, help="Pausa em segundos entre rodadas reais")
    p_ofat.add_argument("--max-steps", type=int, default=None, help="Máximo de passos por sessão")
    p_ofat.add_argument("--api-key", default=None, help="Chave OPENROUTER_API_KEY")
    p_ofat.add_argument("--results-dir", default=None, help="Diretório para salvar resultados e checkpoint")
    p_ofat.add_argument(
        "--pilot",
        action="store_true",
        help="Executa apenas o ponto base default com 1 repetição (30 rodadas no setup padrão)",
    )
    p_ofat.add_argument(
        "--shard",
        default=None,
        help="Divide a bateria OFAT em sessões menores no formato K/N (ex: --shard 1/2 e --shard 2/2)",
    )
    p_ofat.add_argument(
        "--no-resume",
        action="store_true",
        help="Desabilita retomada automática e reexecuta todas as combinações",
    )
    p_ofat.add_argument(
        "--korrel8r-only",
        action="store_true",
        help="Desabilita exec_shell e restringe o agente exclusivamente às ferramentas do Korrel8r (com todas as opções de descoberta e prioridade de grafo)",
    )
    p_ofat.add_argument("--dry-run", action="store_true", help="Executa em modo simulado")

    # results
    p_res = sub.add_parser("results", help="Exibe resumo das execuções salvas em results/")
    p_res.add_argument("--last", type=int, default=20)
    p_res.add_argument("--results-dir", default=None, help="Diretório alternativo (ex: results/legacy)")

    # table
    p_tab = sub.add_parser(
        "table",
        help="Gera tabela agregada (LaTeX, Markdown ou CSV) com MTTR apenas em RESOLVED",
    )
    p_tab.add_argument("--format", choices=["latex", "markdown", "csv"], default="markdown")
    p_tab.add_argument(
        "--stats",
        choices=["mean_std", "median_iqr"],
        default="mean_std",
        help="Estatística de resumo: mean_std (média ± dp) ou median_iqr (mediana e IQR)",
    )
    p_tab.add_argument("--model", default=None, help="Filtra por modelo")
    p_tab.add_argument("--problem", default=None, help="Filtra por problema/cenário")
    p_tab.add_argument("--mode", default=None, help="Filtra por modo (korrel8r/baseline)")
    p_tab.add_argument("--last", type=int, default=1000)
    p_tab.add_argument("--results-dir", default=None, help="Diretório alternativo (ex: results/legacy)")
    p_tab.add_argument("--output", default=None, help="Salva saída em arquivo")
    p_tab.add_argument(
        "--caption",
        default="Desempenho do agente LLM no AIOpsLab (SocialNetwork) com Korrel8r.",
    )
    p_tab.add_argument("--label", default="tab:aiopslab-korrel8r")

    return parser


def _dict_to_eval(d: dict) -> ExperimentEvaluation:
    tim = d.get("timings", {})
    eff = d.get("efficiency", {})
    ca = d.get("causal_accuracy", {})
    out = d.get("outcome", {})
    prob = d.get("problem") or {
        "id": d.get("scenario", {}).get("name", "?"),
        "task_type": "mitigation",
        "app": "social-network",
        "target_service": d.get("scenario", {}).get("target_service", ""),
        "fault_type": d.get("scenario", {}).get("fault_type", ""),
    }
    agent_dur = tim.get("agent_duration_seconds")
    if agent_dur is None:
        ttrec = tim.get("ttrec_seconds", 0.0) or 0.0
        ttd = tim.get("ttd_seconds") or 0.0
        agent_dur = max(0.0, float(ttrec) - float(ttd)) if ttd else float(ttrec)

    return ExperimentEvaluation(
        experiment_id=d.get("experiment_id", ""),
        timestamp=d.get("timestamp", ""),
        framework=d.get("framework", "legacy"),
        config=d.get("config", {}),
        problem=prob,
        outcome=OutcomeMetrics(
            status=out.get("status", "UNKNOWN"),
            success=bool(out.get("success", False)),
            aiopslab_eval=out.get("aiopslab_eval", {}),
            failure_reason=out.get("failure_reason"),
        ),
        causal_accuracy=CausalAccuracyMetrics(
            detection_hit=ca.get("detection_hit"),
            component_hit=ca.get("component_hit"),
            evidence_domains=ca.get("evidence_domains", []),
            submitted_answer=ca.get("submitted_answer", ca.get("submitted_component", "")),
        ),
        timings=TimingMetrics(
            setup_seconds=float(tim.get("setup_seconds", 0.0)),
            agent_duration_seconds=float(agent_dur),
            ttd_seconds=tim.get("ttd_seconds"),
            ttrc_seconds=tim.get("ttrc_seconds"),
            ttm_seconds=tim.get("ttm_seconds"),
        ),
        efficiency=EfficiencyMetrics(
            steps_used=int(eff.get("steps_used", eff.get("turns_used", 0))),
            max_steps=int(eff.get("max_steps", eff.get("max_turns", 15))),
            queries_used=int(eff.get("queries_used", 0)),
            max_queries=int(eff.get("max_queries", 10)),
            prompt_tokens=int(eff.get("prompt_tokens", 0)),
            completion_tokens=int(eff.get("completion_tokens", 0)),
            total_tokens=int(eff.get("total_tokens", 0)),
            cost_usd=float(eff.get("cost_usd", 0.0)),
            token_efficiency_ratio=float(eff.get("token_efficiency_ratio", 0.0)),
        ),
        trajectory=d.get("trajectory", []),
    )


def main(argv: List[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    config = BenchmarkConfig.load()

    if args.command == "list-problems":
        print("Problemas SocialNetwork disponíveis (AIOpsLab + customizados):")
        for spec in list_social_network_problems():
            print(
                f"  - {spec.problem_id:<44} [{spec.task_type:<12} | {spec.source:<8}] "
                f"{spec.description}"
            )
        return 0

    if args.command == "results":
        res_dir = Path(args.results_dir) if args.results_dir else config.results_dir
        reporter = BenchmarkReporter(res_dir)
        raw_list = reporter.load_all_results(limit=args.last)
        if not raw_list:
            print(f"Nenhum resultado encontrado em {res_dir}")
            return 0
        evals = [_dict_to_eval(item) for item in raw_list]
        print(BenchmarkReporter.format_matrix_markdown(evals))
        return 0

    if args.command == "table":
        res_dir = Path(args.results_dir) if args.results_dir else config.results_dir
        reporter = BenchmarkReporter(res_dir)
        runs = reporter.load_all_results(limit=args.last)
        if args.model:
            runs = [r for r in runs if r.get("config", {}).get("model") == args.model]
        if args.problem:
            runs = [
                r
                for r in runs
                if (
                    r.get("problem", {}).get("id") == args.problem
                    or r.get("scenario", {}).get("name") == args.problem
                )
            ]
        if args.mode:
            runs = [
                r
                for r in runs
                if (
                    "korrel8r-only"
                    if r.get("config", {}).get("agent_mode", "korrel8r") == "korrel8r"
                    and r.get("config", {}).get("korrel8r_only")
                    else r.get("config", {}).get("agent_mode", "korrel8r")
                )
                == args.mode
            ]
        if not runs:
            print(f"Nenhum resultado encontrado em {res_dir}")
            return 0
        rows = paper_table.aggregate_runs(runs, stats_mode=args.stats)
        if args.format == "latex":
            text = paper_table.to_latex(rows, args.caption, args.label)
        elif args.format == "csv":
            text = paper_table.to_csv(rows)
        else:
            text = paper_table.to_markdown(rows)
        if args.output:
            Path(args.output).write_text(text, encoding="utf-8")
            print(f"Tabela salva em: {args.output}")
        else:
            print(text)
        return 0

    if getattr(args, "results_dir", None) and args.command in {"run", "matrix", "ofat"}:
        config.results_dir = Path(args.results_dir).resolve()

    bridge = OrchestratorBridge(config=config)

    if args.command == "run":
        bridge.run_single_experiment(
            problem_id=args.problem,
            model=args.model,
            korrel8r_limit=args.limit,
            korrel8r_window_seconds=args.window,
            korrel8r_depth=args.depth,
            korrel8r_exploration_mode=args.exploration,
            agent_mode=args.mode,
            korrel8r_only=True if args.korrel8r_only else None,
            max_steps=args.max_steps,
            api_key=args.api_key,
            dry_run=args.dry_run,
            verbose=True,
        )
        return 0

    if args.command == "matrix":
        models = (
            [m.strip() for m in args.models.split(",") if m.strip()]
            if args.models
            else None
        )
        limits = [int(x.strip()) for x in args.limits.split(",") if x.strip()]
        bridge.run_matrix(
            problem_id=args.problem,
            models=models,
            limits=limits,
            window_seconds=args.window,
            depth=args.depth,
            exploration_mode=args.exploration,
            agent_mode=args.mode,
            korrel8r_only=True if args.korrel8r_only else None,
            repetitions=args.repetitions,
            max_steps=args.max_steps,
            api_key=args.api_key,
            dry_run=args.dry_run,
        )
        return 0

    if args.command == "ofat":
        models = [m.strip() for m in args.models.split(",") if m.strip()]
        scenarios = [s.strip() for s in args.scenarios.split(",") if s.strip()]
        tasks = [t.strip() for t in args.tasks.split(",") if t.strip()]
        windows = [int(x.strip()) for x in args.windows.split(",") if x.strip()]
        limits = [int(x.strip()) for x in args.limits.split(",") if x.strip()]
        depths = [int(x.strip()) for x in args.depths.split(",") if x.strip()]
        explorations = [e.strip() for e in args.explorations.split(",") if e.strip()]
        shard_idx = None
        shard_tot = None
        if args.shard:
            parts = args.shard.strip().split("/")
            if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
                parser.error(f"--shard inválido: {args.shard!r}. Use o formato K/N (ex: 1/2).")
            shard_idx, shard_tot = int(parts[0]), int(parts[1])
        bridge.run_ofat(
            models=models,
            scenarios=scenarios,
            tasks=tasks,
            windows=windows,
            limits=limits,
            depths=depths,
            exploration_modes=explorations,
            default_window=args.default_window,
            default_limit=args.default_limit,
            default_depth=args.default_depth,
            default_exploration=args.default_exploration,
            repetitions=args.repetitions,
            max_steps=args.max_steps,
            api_key=args.api_key,
            dry_run=args.dry_run,
            cooldown_seconds=args.cooldown,
            resume=not args.no_resume,
            pilot=args.pilot,
            shard_index=shard_idx,
            shard_total=shard_tot,
            korrel8r_only=True if args.korrel8r_only else None,
            verbose=True,
        )
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
