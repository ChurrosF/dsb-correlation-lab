#!/usr/bin/env python3
"""Gera tabelas agregadas separadas por tipo de falha (fault_type) a partir de results/."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from benchmark.evaluation import paper_table


def _extract_fault_type(run: Dict[str, Any]) -> str:
    prob = run.get("problem")
    if isinstance(prob, dict) and prob.get("fault_type"):
        return str(prob["fault_type"]).strip().upper()
    scen = run.get("scenario")
    if isinstance(scen, dict) and scen.get("fault_type"):
        return str(scen["fault_type"]).strip().upper()
    return "UNKNOWN"


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "unknown"


def load_runs(results_dir: Path, include_legacy: bool = False) -> List[Dict[str, Any]]:
    files = sorted(results_dir.glob("run_*.json"))
    if include_legacy:
        legacy_dir = results_dir / "legacy"
        if legacy_dir.is_dir():
            files.extend(sorted(legacy_dir.glob("run_*.json")))

    runs: List[Dict[str, Any]] = []
    for path in files:
        try:
            runs.append(json.loads(path.read_text(encoding="utf-8")))
        except Exception as exc:
            print(f"[AVISO] Ignorando arquivo inválido {path.name}: {exc}", file=sys.stderr)
    return runs


def group_by_fault_type(runs: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for run in runs:
        grouped[_extract_fault_type(run)].append(run)
    return dict(sorted(grouped.items()))


def generate_tables(
    results_dir: Path,
    output_dir: Path,
    stats_mode: str = "mean_std",
    fmt: str = "all",
    include_legacy: bool = False,
) -> Dict[str, List[Dict[str, Any]]]:
    runs = load_runs(results_dir, include_legacy=include_legacy)
    if not runs:
        print(f"Nenhuma execução encontrada em {results_dir}")
        return {}

    grouped = group_by_fault_type(runs)
    output_dir.mkdir(parents=True, exist_ok=True)

    summary_md_parts: List[str] = [
        f"# Resultados Agrupados por Tipo de Falha (`{stats_mode}`)",
        "",
        f"Total de execuções analisadas: **{len(runs)}** | Tipos de falha: **{len(grouped)}**",
        "",
    ]
    all_rows_by_fault: Dict[str, List[Dict[str, Any]]] = {}
    latex_sections: List[tuple[str, List[Dict[str, Any]]]] = []

    for fault_type, fault_runs in grouped.items():
        rows = paper_table.aggregate_runs(fault_runs, stats_mode=stats_mode)
        all_rows_by_fault[fault_type] = rows
        latex_sections.append((fault_type, rows))
        slug = _slugify(fault_type)

        md_text = paper_table.to_markdown(rows)
        tex_text = paper_table.to_latex_publication(
            [(fault_type, rows)],
            caption=(
                f"Desempenho do agente LLM no AIOpsLab (SocialNetwork) para "
                f"\\texttt{{{fault_type.replace('_', r'\_')}}} ({len(fault_runs)} execuções)."
            ),
            label=f"tab:fault-{slug}",
        )
        csv_text = paper_table.to_csv(rows)

        summary_md_parts.extend(
            [
                f"## Falha: `{fault_type}` (n_total = {len(fault_runs)})",
                "",
                md_text,
                "",
            ]
        )

        if fmt in {"markdown", "all"}:
            (output_dir / f"table_{slug}.md").write_text(
                f"# Falha: `{fault_type}`\n\n{md_text}\n", encoding="utf-8"
            )
        if fmt in {"latex", "all"}:
            (output_dir / f"table_{slug}.tex").write_text(tex_text + "\n", encoding="utf-8")
        if fmt in {"csv", "all"}:
            (output_dir / f"table_{slug}.csv").write_text(csv_text, encoding="utf-8")

    summary_md = "\n".join(summary_md_parts)
    if fmt in {"markdown", "all"}:
        (output_dir / "summary_by_fault.md").write_text(summary_md, encoding="utf-8")
    if fmt in {"latex", "all"} and latex_sections:
        combined_tex = paper_table.to_latex_publication(
            latex_sections,
            caption=(
                f"Recuperação e consumo médio de recursos no AIOpsLab (SocialNetwork) "
                f"agrupados por tipo de falha ({len(runs)} execuções totais)."
            ),
            label="tab:outcomes-by-fault",
        )
        (output_dir / "table_all_faults.tex").write_text(combined_tex + "\n", encoding="utf-8")

    print(summary_md)
    print(f"Arquivos salvos em: {output_dir}")
    return all_rows_by_fault


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Agrupa execuções de results/ por tipo de falha (fault_type) e gera tabelas."
    )
    parser.add_argument(
        "--results-dir",
        default="results",
        help="Diretório contendo os arquivos run_*.json (padrão: results)",
    )
    parser.add_argument(
        "--output-dir",
        default="results/tables",
        help="Diretório de saída para as tabelas geradas (padrão: results/tables)",
    )
    parser.add_argument(
        "--stats",
        choices=["mean_std", "median_iqr"],
        default="mean_std",
        help="Estatística de resumo: mean_std ou median_iqr (padrão: mean_std)",
    )
    parser.add_argument(
        "--format",
        choices=["markdown", "latex", "csv", "all"],
        default="all",
        help="Formato de saída (padrão: all)",
    )
    parser.add_argument(
        "--include-legacy",
        action="store_true",
        help="Inclui também execuções de results/legacy/",
    )
    args = parser.parse_args(argv)

    res_dir = Path(args.results_dir)
    if not res_dir.is_absolute():
        res_dir = (REPO_ROOT / res_dir).resolve()
    out_dir = Path(args.output_dir)
    if not out_dir.is_absolute():
        out_dir = (REPO_ROOT / out_dir).resolve()

    generate_tables(
        results_dir=res_dir,
        output_dir=out_dir,
        stats_mode=args.stats,
        fmt=args.format,
        include_legacy=args.include_legacy,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
