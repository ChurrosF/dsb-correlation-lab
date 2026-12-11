"""Agrega resultados por (modelo, problema, modo, limit, window, depth, exploração) e gera tabelas de artigo."""

from __future__ import annotations

import csv
import io
import statistics
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

Key = Tuple[str, str, str, int, Optional[int], Optional[int], str]


def _summary_stats(
    values: List[Optional[float]],
    stats_mode: str = "mean_std",
) -> Tuple[Optional[float], Optional[float]]:
    """
    Retorna (centro, dispersão):
      - `mean_std`: (média, desvio padrão amostral)
      - `median_iqr`: (mediana, intervalo interquartil Q3 - Q1)
    """
    vals = sorted(float(v) for v in values if v is not None)
    if not vals:
        return None, None
    if stats_mode == "median_iqr":
        med = statistics.median(vals)
        if len(vals) < 2:
            return med, 0.0
        qs = statistics.quantiles(vals, n=4, method="inclusive")
        iqr = qs[2] - qs[0]
        return med, iqr
    mean = statistics.mean(vals)
    std = statistics.stdev(vals) if len(vals) > 1 else 0.0
    return mean, std


def _extract_problem_name(run: Dict[str, Any]) -> str:
    if "problem" in run and isinstance(run["problem"], dict):
        return str(run["problem"].get("id", "?"))
    if "scenario" in run and isinstance(run["scenario"], dict):
        return str(run["scenario"].get("name", "?"))
    return "?"


def _extract_agent_time(run: Dict[str, Any]) -> Optional[float]:
    tim = run.get("timings", {})
    if tim.get("agent_duration_seconds") is not None:
        return float(tim["agent_duration_seconds"])
    # Compatibilidade com resultados legados: desconta o TTD bimodal se disponível
    ttrc = tim.get("ttrc_seconds")
    ttrec = tim.get("ttrec_seconds")
    ttd = tim.get("ttd_seconds")
    if ttrec is not None and ttd is not None:
        return max(0.0, float(ttrec) - float(ttd))
    if ttrc is not None and ttd is not None:
        return max(0.0, float(ttrc) - float(ttd))
    return float(ttrec) if ttrec is not None else None


def _extract_mttr_resolved(run: Dict[str, Any]) -> Optional[float]:
    """MTTR calculado estritamente sobre execuções resolvidas (status == RESOLVED)."""
    outcome = run.get("outcome", {})
    if outcome.get("status") != "RESOLVED" and not outcome.get("success"):
        return None
    tim = run.get("timings", {})
    if tim.get("ttm_seconds") is not None:
        return float(tim["ttm_seconds"])
    return _extract_agent_time(run)


def _extract_diag_hit(run: Dict[str, Any]) -> bool:
    outcome = run.get("outcome", {})
    ca = run.get("causal_accuracy", {})
    if outcome.get("success"):
        return True
    if "fault_match" in ca:
        return bool(ca.get("component_hit") and ca.get("fault_match"))
    return bool(ca.get("component_hit") or ca.get("detection_hit"))


def aggregate_runs(
    runs: List[Dict[str, Any]],
    stats_mode: str = "mean_std",
) -> List[Dict[str, Any]]:
    groups: Dict[Key, List[Dict[str, Any]]] = defaultdict(list)
    for r in runs:
        cfg = r.get("config", {})
        raw_win = cfg.get("korrel8r_window_seconds")
        raw_dep = cfg.get("korrel8r_depth")
        base_mode = str(cfg.get("agent_mode", "korrel8r"))
        mode_label = (
            "korrel8r-only"
            if base_mode == "korrel8r" and cfg.get("korrel8r_only")
            else base_mode
        )
        key: Key = (
            str(cfg.get("model", "?")),
            _extract_problem_name(r),
            mode_label,
            int(cfg.get("korrel8r_object_limit", 0)),
            int(raw_win) if raw_win is not None else None,
            int(raw_dep) if raw_dep is not None else None,
            str(cfg.get("korrel8r_exploration_mode") or ""),
        )
        groups[key].append(r)

    def _sort_key(item: Tuple[Key, List[Dict[str, Any]]]) -> Tuple[Any, ...]:
        m, p, mode, lim, win, dep, exp = item[0]
        return (m, p, mode, lim, win if win is not None else -1, dep if dep is not None else -1, exp)

    rows: List[Dict[str, Any]] = []
    for (model, problem, mode, limit, window_s, depth, exp_mode), items in sorted(
        groups.items(), key=_sort_key
    ):
        n = len(items)
        status = [i.get("outcome", {}).get("status") for i in items]
        eff = [i.get("efficiency", {}) for i in items]
        resolved_count = sum(s == "RESOLVED" for s in status)
        diag_count = sum(_extract_diag_hit(i) for i in items)
        ber_count = sum(s in {"BUDGET_EXHAUSTED", "TIMEOUT"} for s in status)
        rows.append(
            {
                "model": model,
                "problem": problem,
                "mode": mode,
                "limit": limit,
                "window_seconds": window_s,
                "depth": depth,
                "exploration_mode": exp_mode,
                "n": n,
                "resolved_count": resolved_count,
                "diag_count": diag_count,
                "ber_count": ber_count,
                "stats_mode": stats_mode,
                "sr": 100.0 * resolved_count / n,
                "dr": 100.0 * diag_count / n,
                "ber": 100.0 * ber_count / n,
                "steps": _summary_stats(
                    [
                        e.get("steps_used")
                        if e.get("steps_used") is not None
                        else e.get("turns_used")
                        for e in eff
                    ],
                    stats_mode,
                ),
                "queries": _summary_stats([e.get("queries_used") for e in eff], stats_mode),
                "tokens": _summary_stats([e.get("total_tokens") for e in eff], stats_mode),
                "agent_time": _summary_stats([_extract_agent_time(i) for i in items], stats_mode),
                "mttr": _summary_stats([_extract_mttr_resolved(i) for i in items], stats_mode),
                "cost": _summary_stats([e.get("cost_usd") for e in eff], stats_mode),
            }
        )
    return rows


def _fmt(
    stat: Tuple[Optional[float], Optional[float]],
    stats_mode: str = "mean_std",
    digits: int = 1,
    scale: float = 1.0,
) -> str:
    c, d = stat
    if c is None:
        return "--"
    d_val = d or 0.0
    if stats_mode == "median_iqr":
        return f"{c / scale:.{digits}f} ({d_val / scale:.{digits}f})"
    return f"{c / scale:.{digits}f} ± {d_val / scale:.{digits}f}"


def _best(rows: List[Dict[str, Any]], field: str, higher: bool) -> Dict[Tuple[str, str], float]:
    best: Dict[Tuple[str, str], float] = {}
    for r in rows:
        v = r[field] if not isinstance(r[field], tuple) else r[field][0]
        if v is None:
            continue
        k = (r["model"], r["problem"])
        if k not in best or (v > best[k] if higher else v < best[k]):
            best[k] = v
    return best


def to_markdown(rows: List[Dict[str, Any]]) -> str:
    stats_mode = rows[0]["stats_mode"] if rows else "mean_std"
    out = [
        "| Modelo | Problema | Modo | Limit | Window (s) | Depth | Exploração | n | SR (%) ↑ | DR (%) ↑ | BER (%) ↓ | Queries ↓ | Tokens (k) ↓ | Agente (s) ↓ | MTTR* (s) ↓ |",
        "|---|---|---|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        win = r.get("window_seconds")
        dep = r.get("depth")
        exp = r.get("exploration_mode") or "--"
        out.append(
            f"| {r['model']} | {r['problem']} | {r['mode']} | {r['limit']} "
            f"| {win if win is not None else '--'} | {dep if dep is not None else '--'} | {exp} | {r['n']} "
            f"| {r['sr']:.1f} | {r['dr']:.1f} | {r['ber']:.1f} "
            f"| {_fmt(r['queries'], stats_mode)} | {_fmt(r['tokens'], stats_mode, 1, 1000)} "
            f"| {_fmt(r['agent_time'], stats_mode)} | {_fmt(r['mttr'], stats_mode)} |"
        )
    out.append("")
    desc = (
        "mediana (IQR)" if stats_mode == "median_iqr" else "média ± desvio padrão"
    )
    out.append(
        f"Valores contínuos: {desc}. *MTTR calculado apenas sobre execuções RESOLVED (excluindo tempo de setup/injeção)."
    )
    return "\n".join(out)


def _tex_escape(s: str) -> str:
    return s.replace("_", r"\_").replace("&", r"\&").replace("%", r"\%")


def to_latex(rows: List[Dict[str, Any]], caption: str, label: str) -> str:
    stats_mode = rows[0]["stats_mode"] if rows else "mean_std"
    best_sr = _best(rows, "sr", True)
    best_dr = _best(rows, "dr", True)
    best_tok = _best(rows, "tokens", False)
    best_mttr = _best(rows, "mttr", False)

    def bold(val_str: str, val: Optional[float], best: Dict, k: Tuple[str, str]) -> str:
        if val is not None and k in best and abs(val - best[k]) < 1e-9:
            if val_str.startswith("$") and val_str.endswith("$"):
                return r"$\boldsymbol{" + val_str[1:-1] + "}$"
            return r"\textbf{" + val_str + "}"
        return val_str

    def fmt_tex(stat: Tuple[Optional[float], Optional[float]], digits: int = 1, scale: float = 1.0) -> str:
        c, d = stat
        if c is None:
            return "--"
        d_val = d or 0.0
        if stats_mode == "median_iqr":
            return f"${c / scale:.{digits}f}\\ ({d_val / scale:.{digits}f})$"
        return f"${c / scale:.{digits}f} \\pm {d_val / scale:.{digits}f}$"

    lines = [
        r"\begin{table}[t]",
        r"\centering",
        r"\caption{" + caption + "}",
        r"\label{" + label + "}",
        r"\resizebox{\linewidth}{!}{%",
        r"\begin{tabular}{llllrrrrrrrrrr}",
        r"\toprule",
        r"Modelo & Problema & Modo & Limit & Janela (s) & Prof. & Expl. & SR (\%) $\uparrow$ & DR (\%) $\uparrow$ & BER (\%) $\downarrow$ "
        r"& Queries $\downarrow$ & Tokens (k) $\downarrow$ & Agente (s) $\downarrow$ & MTTR$^*$ (s) $\downarrow$ \\",
        r"\midrule",
    ]
    prev = None
    for r in rows:
        k = (r["model"], r["problem"])
        if prev is not None and k != prev:
            lines.append(r"\midrule")
        first = k != prev
        prev = k
        model = r"\texttt{" + _tex_escape(r["model"]) + "}" if first else ""
        prob = _tex_escape(r["problem"]) if first else ""
        win = r.get("window_seconds")
        dep = r.get("depth")
        exp = _tex_escape(r.get("exploration_mode") or "--")
        lines.append(
            f"{model} & {prob} & {_tex_escape(r['mode'])} & {r['limit']} "
            f"& {win if win is not None else '--'} & {dep if dep is not None else '--'} & {exp} "
            f"& {bold(f'{r['sr']:.1f}', r['sr'], best_sr, k)} "
            f"& {bold(f'{r['dr']:.1f}', r['dr'], best_dr, k)} "
            f"& {r['ber']:.1f} "
            f"& {fmt_tex(r['queries'])} "
            f"& {bold(fmt_tex(r['tokens'], 1, 1000), r['tokens'][0], best_tok, k)} "
            f"& {fmt_tex(r['agent_time'])} "
            f"& {bold(fmt_tex(r['mttr']), r['mttr'][0], best_mttr, k)} \\\\"
        )
    n_vals = sorted({r["n"] for r in rows})
    stat_note = (
        "Mediana (IQR)" if stats_mode == "median_iqr" else r"Média $\pm$ desvio padrão"
    )
    lines += [
        r"\bottomrule",
        r"\end{tabular}}",
        r"\vspace{2pt}",
        r"\footnotesize{SR: taxa de resolução (oráculo AIOpsLab); DR: acurácia diagnóstica; "
        r"BER: esgotamento de orçamento/timeout; $^*$MTTR calculado apenas sobre execuções RESOLVED (sem tempo de setup). "
        f"{stat_note} sobre $n={','.join(map(str, n_vals))}$ repetições. "
        r"Negrito: melhor valor por modelo/problema.}",
        r"\end{table}",
    ]
    return "\n".join(lines)


def _shade_higher_better(val: Optional[float], vmax: float, max_tint: int = 32) -> int:
    if val is None or vmax <= 0:
        return 0
    return max(0, min(max_tint, int(round(max_tint * (val / vmax)))))


def _shade_lower_better(
    val: Optional[float], vmin: float, vmax: float, max_tint: int = 32
) -> int:
    if val is None:
        return 0
    if vmax <= vmin:
        return max_tint
    ratio = 1.0 - ((val - vmin) / (vmax - vmin))
    return max(0, min(max_tint, int(round(max_tint * ratio))))


def _pretty_model_name(model: str) -> str:
    aliases = {
        "nvidia/nemotron-3.5-lightning": "Nemotron 3.5 Lightning",
        "nvidia/nemotron-3.5-lightning:free": "Nemotron 3.5 Lightning (Free)",
        "nvidia/nemotron-3.5-super-vl": "Nemotron 3.5 Super VL",
        "deepseek/deepseek-v4.1-flash": "DeepSeek V4.1 Flash",
        "google/gemini-2.5-flash": "Gemini 2.5 Flash",
        "google/gemini-2.5-pro": "Gemini 2.5 Pro",
        "anthropic/claude-3.5-sonnet": "Claude 3.5 Sonnet",
        "deepseek/deepseek-chat": "DeepSeek Chat",
        "openai/gpt-4o-mini": "GPT-4o Mini",
    }
    return aliases.get(model, model)


def _pretty_fault_name(fault_type: str) -> str:
    aliases = {
        "POD_CRASHLOOP": "Pod CrashLoop",
        "K8S_TARGET_PORT": "K8s TargetPort Misconfig",
        "WRONG_TARGET_PORT": "Wrong Target Port (text-service)",
        "TLS_REQUIRED": "TLS Required (url-shorten-mongodb)",
        "MISSING_NODE": "Missing Node (user-service)",
        "NETWORK_DELAY": "Network Delay (text-service)",
        "MISSING_CONFIGMAP_KEY": "Missing ConfigMap Key (user-mention)",
        "NETWORK_OUTAGE": "Network Outage",
    }
    return aliases.get(fault_type.upper(), fault_type.replace("_", " ").title())


def _condition_label(row: Dict[str, Any]) -> str:
    if row.get("mode") == "baseline":
        return "Baseline"
    return f"Limit {row['limit']}"


def to_latex_publication(
    sections: List[Tuple[str, List[Dict[str, Any]]]],
    caption: str,
    label: str,
    show_spread: bool = False,
) -> str:
    """
    Gera tabela LaTeX no padrão de artigos (booktabs + xcolor heatmap + divisores
    com \\leaders\\hrule agrupados por tipo de falha e modelo), sem \\resizebox.
    Requer no preâmbulo: \\usepackage[table]{xcolor}, \\usepackage{booktabs}, \\usepackage{array}.
    """
    all_rows = [r for _, sec_rows in sections for r in sec_rows]
    if not all_rows:
        return ""

    stats_mode = all_rows[0].get("stats_mode", "mean_std")

    def _bounds(field: str) -> Tuple[float, float]:
        vals = [r[field][0] for r in all_rows if r[field][0] is not None]
        return (min(vals), max(vals)) if vals else (0.0, 0.0)

    q_min, q_max = _bounds("queries")
    t_min, t_max = _bounds("agent_time")
    m_min, m_max = _bounds("mttr")
    tok_min, tok_max = _bounds("tokens")

    def _cell_metric(
        stat: Tuple[Optional[float], Optional[float]],
        vmin: float,
        vmax: float,
        digits: int = 1,
        scale: float = 1.0,
        suffix: str = "",
    ) -> str:
        c, d = stat
        if c is None:
            return "--"
        tint = _shade_lower_better(c, vmin, vmax)
        c_str = f"{c / scale:.{digits}f}{suffix}"
        if show_spread and d is not None:
            d_str = f"{d / scale:.{digits}f}"
            txt = (
                f"{c_str} ({d_str})"
                if stats_mode == "median_iqr"
                else f"{c_str} $\\pm$ {d_str}"
            )
        else:
            txt = c_str
        return f"\\heat{{{txt}}}{{{tint}}}"

    lines = [
        "% Requer no preâmbulo: \\usepackage[table]{xcolor} \\usepackage{booktabs} \\usepackage{array}",
        r"\begin{table*}[t]",
        r"\centering",
        r"\caption{" + caption + "}",
        r"\label{" + label + "}",
        r"\providecommand{\heat}[2]{\cellcolor{teal!#2!white}#1}",
        r"\footnotesize",
        r"\renewcommand{\arraystretch}{1.05}",
        r"\setlength{\tabcolsep}{5pt}",
        r"\begin{tabular}{@{}lcccccc@{}}",
        r"\toprule",
        r"\textbf{Condition} & \textbf{Queries}$\downarrow$ & \textbf{Recovered (\%)}$\uparrow$ "
        r"& \textbf{Diag. (\%)}$\uparrow$ & \textbf{Agent (s)}$\downarrow$ "
        r"& \textbf{MTTR$^*$ (s)}$\downarrow$ & \textbf{Tokens}$\downarrow$ \\",
        r"\midrule",
    ]

    first_section = True
    for fault_type, sec_rows in sections:
        # Subagrupa por modelo dentro do tipo de falha
        by_model: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for r in sec_rows:
            by_model[r["model"]].append(r)

        for model, m_rows in by_model.items():
            if not first_section:
                lines.append(r"\addlinespace[4pt]")
            first_section = False
            header_title = (
                f"{_tex_escape(_pretty_fault_name(fault_type))} — "
                f"{_tex_escape(_pretty_model_name(model))}"
            )
            lines.append(
                r"\multicolumn{7}{@{}p{0.96\textwidth}@{}}"
                r"{\textit{" + header_title + r"}\enspace\leaders\hrule height 0.65ex depth -0.55ex\hfill\kern0pt} \\"
            )
            for r in sorted(m_rows, key=lambda x: (x["mode"] == "baseline", x["limit"])):
                cond = _tex_escape(_condition_label(r))
                n = r["n"]
                rec_cnt = r.get("resolved_count", int(round(r["sr"] * n / 100.0)))
                diag_cnt = r.get("diag_count", int(round(r["dr"] * n / 100.0)))
                rec_tint = _shade_higher_better(r["sr"], 100.0)
                diag_tint = _shade_higher_better(r["dr"], 100.0)

                rec_cell = f"\\heat{{{r['sr']:.0f}\\% ({rec_cnt}/{n})}}{{{rec_tint}}}"
                diag_cell = f"\\heat{{{r['dr']:.0f}\\% ({diag_cnt}/{n})}}{{{diag_tint}}}"
                q_cell = _cell_metric(r["queries"], q_min, q_max, digits=1)
                t_cell = _cell_metric(r["agent_time"], t_min, t_max, digits=0)
                m_cell = _cell_metric(r["mttr"], m_min, m_max, digits=0)
                tok_cell = _cell_metric(
                    r["tokens"], tok_min, tok_max, digits=0, scale=1000.0, suffix="K"
                )
                lines.append(
                    f"{cond} & {q_cell} & {rec_cell} & {diag_cell} "
                    f"& {t_cell} & {m_cell} & {tok_cell} \\\\"
                )

    lines += [
        r"\bottomrule",
        r"\end{tabular}",
        r"\vspace{2pt}",
        r"\parbox{0.96\textwidth}{\scriptsize $^*$MTTR calculado apenas sobre execuções recuperadas (excluindo tempo de setup/injeção). "
        r"Sombreamento mais intenso indica melhor desempenho relativo na métrica.}",
        r"\end{table*}",
    ]
    return "\n".join(lines)


def to_csv(rows: List[Dict[str, Any]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        [
            "model",
            "problem",
            "mode",
            "limit",
            "window_seconds",
            "depth",
            "exploration_mode",
            "n",
            "stats_mode",
            "sr_pct",
            "dr_pct",
            "ber_pct",
            "steps_center",
            "steps_spread",
            "queries_center",
            "queries_spread",
            "tokens_center",
            "tokens_spread",
            "agent_time_center",
            "agent_time_spread",
            "mttr_resolved_center",
            "mttr_resolved_spread",
            "cost_center",
            "cost_spread",
        ]
    )
    for r in rows:
        w.writerow(
            [
                r["model"],
                r["problem"],
                r["mode"],
                r["limit"],
                r.get("window_seconds") if r.get("window_seconds") is not None else "",
                r.get("depth") if r.get("depth") is not None else "",
                r.get("exploration_mode", ""),
                r["n"],
                r["stats_mode"],
                f"{r['sr']:.1f}",
                f"{r['dr']:.1f}",
                f"{r['ber']:.1f}",
                *r["steps"],
                *r["queries"],
                *r["tokens"],
                *r["agent_time"],
                *r["mttr"],
                *r["cost"],
            ]
        )
    return buf.getvalue()
