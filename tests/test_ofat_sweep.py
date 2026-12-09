"""Testes unitários e de integração (--dry-run) para a varredura OFAT do Korrel8r."""

from __future__ import annotations

import datetime
import json
from pathlib import Path

import pytest

from benchmark.agent.aiopslab_agent import format_aiopslab_action
from benchmark.agent.budget_manager import BudgetManager
from benchmark.cli import main as cli_main
from benchmark.config import (
    BenchmarkConfig,
    Korrel8rConfig,
    OFAT_BASELINE_DEPTH,
    OFAT_BASELINE_EXPLORATION,
    OFAT_BASELINE_LIMIT,
    OFAT_BASELINE_WINDOW,
    OFAT_DEFAULT_MODELS,
    OFAT_DEFAULT_SCENARIOS,
    OFAT_DEFAULT_TASKS,
)
from benchmark.evaluation import paper_table
from benchmark.integration.orchestrator_bridge import (
    OrchestratorBridge,
    generate_ofat_configs,
)
from benchmark.integration.problems import (
    CUSTOM_SOCIAL_NET_PROBLEMS,
    _inject_tls_into_mongod_conf,
    _strip_tls_from_mongod_conf,
    resolve_scenario_problem_ids,
)
from benchmark.korrel8r.actions import (
    Korrel8rActions,
    build_openai_tools_schema,
    get_korrel8r_api_docs,
    normalize_exploration_mode,
)
from benchmark.korrel8r.client import Korrel8rClient


def test_generate_ofat_configs_exact_12_unique_points():
    points = generate_ofat_configs()
    assert len(points) == 12

    # Primeiro ponto é sempre o baseline
    base = points[0]
    assert base.factor == "baseline"
    assert base.window_seconds == OFAT_BASELINE_WINDOW == 300
    assert base.object_limit == OFAT_BASELINE_LIMIT == 25
    assert base.depth == OFAT_BASELINE_DEPTH == 3
    assert base.exploration_mode == OFAT_BASELINE_EXPLORATION == "both"

    # Sem duplicatas
    keys = {
        (p.window_seconds, p.object_limit, p.depth, p.exploration_mode) for p in points
    }
    assert len(keys) == 12

    # Contagem por fator
    factors = [p.factor for p in points]
    assert factors.count("baseline") == 1
    assert factors.count("window") == 3  # 60, 900, 1800
    assert factors.count("limit") == 4  # 5, 10, 50, 100
    assert factors.count("depth") == 2  # 1, 5
    assert factors.count("exploration_mode") == 2  # neighbours, goals


def test_resolve_5_scenarios_x_3_tasks_equals_15_problems():
    pids = resolve_scenario_problem_ids(
        list(OFAT_DEFAULT_SCENARIOS), list(OFAT_DEFAULT_TASKS)
    )
    assert len(pids) == 15
    for pid in pids:
        assert pid in CUSTOM_SOCIAL_NET_PROBLEMS
        spec = CUSTOM_SOCIAL_NET_PROBLEMS[pid]
        assert spec.expected_system_level
        assert spec.expected_fault_type
    # Agrupados por cenário: primeiros 3 devem ser tls_required
    assert all(pid.startswith("social_net_tls_required-") for pid in pids[:3])


def test_korrel8r_client_sliding_window_and_fixed_depth():
    cfg = Korrel8rConfig(
        default_object_limit=25,
        window_seconds=300,
        default_depth=3,
    )
    client = Korrel8rClient(
        config=cfg,
        max_objects_per_query=10,
        window_seconds=900,
        fixed_depth=5,
        dry_run=True,
    )
    constraint = client._build_constraint()
    start_dt = datetime.datetime.fromisoformat(constraint["start"].replace("Z", "+00:00"))
    end_dt = datetime.datetime.fromisoformat(constraint["end"].replace("Z", "+00:00"))
    delta = (end_dt - start_dt).total_seconds()
    assert abs(delta - 900.0) < 2.0
    assert constraint["limit"] == 10

    # Mesmo passando depth=1, fixed_depth=5 prevalece
    res = client.neighbours('k8s:Pod.v1:{"namespace":"test-social-network"}', depth=1)
    assert res["korrel8r_depth"] == 5
    assert res["korrel8r_window_seconds"] == 900
    assert res["korrel8r_object_limit"] == 10
    assert "-d 5" in res["cli_command"]
    assert "--since 900s" in res["cli_command"]


def test_exploration_mode_filtering_and_fixed_depth_schema():
    assert normalize_exploration_mode("vizinhança") == "neighbours"
    assert normalize_exploration_mode("objetivo") == "goals"
    assert normalize_exploration_mode("ambos") == "both"
    with pytest.raises(ValueError):
        normalize_exploration_mode("invalid-mode")

    cfg = Korrel8rConfig()
    budget = BudgetManager(max_turns=15, max_queries=10)
    client = Korrel8rClient(config=cfg, fixed_depth=3, window_seconds=300, dry_run=True)

    # Modo neighbours
    act_n = Korrel8rActions(client, budget, exploration_mode="neighbours", fixed_depth=3)
    assert set(act_n.as_dict().keys()) == {"korrel8r_neighbours", "korrel8r_objects"}
    denied = json.loads(act_n.korrel8r_goals("k8s:Pod.v1:{}", ["log:application"]))
    assert "error" in denied

    tools_n = build_openai_tools_schema(
        apis={"exec_shell(cmd)": "", "submit()": ""},
        max_objects_per_query=25,
        window_seconds=300,
        fixed_depth=3,
        exploration_mode="neighbours",
        task_type="mitigation",
    )
    names_n = {t["function"]["name"] for t in tools_n}
    assert "korrel8r_neighbours" in names_n
    assert "korrel8r_objects" in names_n
    assert "korrel8r_goals" not in names_n
    assert "korrel8r_list_goals" not in names_n
    # Profundidade travada não deve ser editável pelo LLM
    nb_tool = next(t for t in tools_n if t["function"]["name"] == "korrel8r_neighbours")
    assert "depth" not in nb_tool["function"]["parameters"]["properties"]

    # Modo goals
    act_g = Korrel8rActions(client, budget, exploration_mode="goals", fixed_depth=3)
    assert set(act_g.as_dict().keys()) == {
        "korrel8r_goals",
        "korrel8r_list_goals",
        "korrel8r_objects",
    }
    docs_g = get_korrel8r_api_docs(25, exploration_mode="goals", fixed_depth=3)
    assert all("korrel8r_neighbours" not in k for k in docs_g)

    # Schema de submit para analysis
    tools_a = build_openai_tools_schema(
        apis={"exec_shell(cmd)": "", "submit()": ""},
        exploration_mode="both",
        task_type="analysis",
    )
    sub_tool = next(t for t in tools_a if t["function"]["name"] == "submit")
    sub_props = sub_tool["function"]["parameters"]["properties"]
    assert "system_level" in sub_props
    assert "fault_type" in sub_props


def test_format_aiopslab_action_for_analysis_and_fixed_depth():
    block_nb = format_aiopslab_action(
        "korrel8r_neighbours",
        {"query": "k8s:Pod.v1:{}", "depth": 1},
        fixed_depth=5,
    )
    assert "depth=5" in block_nb

    block_analysis = format_aiopslab_action(
        "submit",
        {"system_level": "Virtualization", "fault_type": "Misconfiguration"},
        task_type="analysis",
    )
    assert "'system_level': 'Virtualization'" in block_analysis
    assert "'fault_type': 'Misconfiguration'" in block_analysis


def test_mongod_conf_tls_inject_and_strip():
    base_conf = "storage:\n  dbPath: /data/db\nnet:\n  port: 27017\n"
    injected = _inject_tls_into_mongod_conf(base_conf)
    assert "requireTLS" in injected
    assert "/etc/tls/tls.pem" in injected
    stripped = _strip_tls_from_mongod_conf(injected)
    assert "requireTLS" not in stripped
    assert "27017" in stripped


def test_ofat_dry_run_pilot_and_resume_and_table(tmp_path: Path):
    cfg = BenchmarkConfig.load()
    cfg.results_dir = tmp_path / "ofat_results"
    bridge = OrchestratorBridge(config=cfg)

    # 1. Piloto: 1 ponto (baseline) x 2 modelos x 5 cenários x 3 tarefas x 1 rep = 30 runs
    evals = bridge.run_ofat(
        models=list(OFAT_DEFAULT_MODELS),
        scenarios=list(OFAT_DEFAULT_SCENARIOS),
        tasks=list(OFAT_DEFAULT_TASKS),
        pilot=True,
        dry_run=True,
        verbose=False,
    )
    assert len(evals) == 30
    assert (cfg.results_dir / "ofat_manifest.json").is_file()

    # Verifica metadados OFAT persistidos
    sample = evals[0]
    assert sample.config["korrel8r_window_seconds"] == 300
    assert sample.config["korrel8r_object_limit"] == 25
    assert sample.config["korrel8r_depth"] == 3
    assert sample.config["korrel8r_exploration_mode"] == "both"
    assert sample.config["ofat_factor"] == "baseline"
    assert sample.config["repetition"] == 1
    assert sample.config["run_key"]

    # 2. Resume deve pular 100% das 30 rodadas já concluídas
    evals_resumed = bridge.run_ofat(
        models=list(OFAT_DEFAULT_MODELS),
        scenarios=list(OFAT_DEFAULT_SCENARIOS),
        tasks=list(OFAT_DEFAULT_TASKS),
        pilot=True,
        resume=True,
        dry_run=True,
        verbose=False,
    )
    assert len(evals_resumed) == 0

    # 3. Agregação no paper_table preserva novos parâmetros
    raw_runs = bridge.reporter.load_all_results(limit=100)
    assert len(raw_runs) == 30
    rows = paper_table.aggregate_runs(raw_runs)
    assert len(rows) == 30
    assert all(r["window_seconds"] == 300 and r["depth"] == 3 for r in rows)
    md = paper_table.to_markdown(rows)
    assert "Window (s)" in md
    tex = paper_table.to_latex(rows, "Cap", "tab:test")
    assert "Janela (s)" in tex
    csv_out = paper_table.to_csv(rows)
    assert "window_seconds,depth,exploration_mode" in csv_out


def test_cli_ofat_subset_dry_run(tmp_path: Path):
    out_dir = tmp_path / "cli_ofat"
    rc = cli_main(
        [
            "ofat",
            "--models",
            "nvidia/nemotron-3.5-super-vl",
            "--scenarios",
            "wrong_target_port",
            "--tasks",
            "localization,analysis,mitigation",
            "--repetitions",
            "1",
            "--results-dir",
            str(out_dir),
            "--dry-run",
        ]
    )
    assert rc == 0
    # 12 pontos OFAT x 1 modelo x 1 cenário x 3 tarefas x 1 rep = 36 arquivos
    saved = list(out_dir.glob("run_*.json"))
    assert len(saved) == 36


def test_ofat_sharding_splits_cleanly_into_two_sessions(tmp_path: Path):
    out_dir = tmp_path / "sharded_ofat"
    base_args = [
        "ofat",
        "--pilot",
        "--results-dir",
        str(out_dir),
        "--dry-run",
    ]
    # Sessão 1/2: primeiras 15 de 30 rodadas
    assert cli_main([*base_args, "--shard", "1/2"]) == 0
    saved_after_1 = list(out_dir.glob("run_*.json"))
    assert len(saved_after_1) == 15
    assert (out_dir / "ofat_manifest_shard1of2.json").is_file()

    # Sessão 2/2: restantes 15 de 30 rodadas (total 30 sem sobreposição)
    assert cli_main([*base_args, "--shard", "2/2"]) == 0
    saved_after_2 = list(out_dir.glob("run_*.json"))
    assert len(saved_after_2) == 30
    assert (out_dir / "ofat_manifest_shard2of2.json").is_file()

    keys = {json.loads(p.read_text(encoding="utf-8"))["config"]["run_key"] for p in saved_after_2}
    assert len(keys) == 30

