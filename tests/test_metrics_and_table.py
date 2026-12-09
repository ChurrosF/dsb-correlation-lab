"""Testes unitários de métricas, MTTR restrito a RESOLVED e geração de tabelas."""

import json
import unittest
from pathlib import Path

from benchmark.evaluation import paper_table


class TestMetricsAndPaperTable(unittest.TestCase):
    def _make_run(
        self,
        status: str,
        success: bool,
        agent_time: float,
        ttm: float | None,
        tokens: int,
        queries: int,
        limit: int = 20,
    ) -> dict:
        return {
            "framework": "aiopslab",
            "config": {
                "model": "nvidia/nemotron-3.5-lightning",
                "agent_mode": "korrel8r",
                "korrel8r_object_limit": limit,
            },
            "problem": {
                "id": "social_net_pod_crashloop-mitigation-1",
                "task_type": "mitigation",
            },
            "outcome": {"status": status, "success": success},
            "causal_accuracy": {"component_hit": success, "detection_hit": None},
            "timings": {
                "setup_seconds": 15.0,
                "agent_duration_seconds": agent_time,
                "ttd_seconds": None,
                "ttrc_seconds": None,
                "ttm_seconds": ttm,
            },
            "efficiency": {
                "steps_used": 6,
                "queries_used": queries,
                "total_tokens": tokens,
                "cost_usd": 0.005,
            },
        }

    def test_mttr_excludes_budget_exhausted_and_failed_runs(self):
        runs = [
            self._make_run("RESOLVED", True, agent_time=12.0, ttm=12.0, tokens=40000, queries=2),
            self._make_run("RESOLVED", True, agent_time=16.0, ttm=16.0, tokens=50000, queries=3),
            # Run falho/esgotado com tempo muito alto não deve entrar no MTTR!
            self._make_run("BUDGET_EXHAUSTED", False, agent_time=240.0, ttm=None, tokens=120000, queries=10),
        ]
        rows = paper_table.aggregate_runs(runs, stats_mode="mean_std")
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertAlmostEqual(row["sr"], 66.7, places=1)
        self.assertAlmostEqual(row["ber"], 33.3, places=1)
        # MTTR deve ser média de [12.0, 16.0] = 14.0 (não incluindo 240.0)
        self.assertAlmostEqual(row["mttr"][0], 14.0, places=2)
        self.assertGreater(row["agent_time"][0], 80.0)

    def test_median_iqr_and_exporters(self):
        runs = [
            self._make_run("RESOLVED", True, 10.0, 10.0, 30000, 2, limit=20),
            self._make_run("RESOLVED", True, 12.0, 12.0, 40000, 3, limit=20),
            self._make_run("RESOLVED", True, 14.0, 14.0, 50000, 3, limit=20),
            self._make_run("RESOLVED", True, 16.0, 16.0, 60000, 4, limit=20),
        ]
        rows = paper_table.aggregate_runs(runs, stats_mode="median_iqr")
        self.assertAlmostEqual(rows[0]["mttr"][0], 13.0, places=2)
        self.assertAlmostEqual(rows[0]["mttr"][1], 3.0, places=2)

        md = paper_table.to_markdown(rows)
        tex = paper_table.to_latex(rows, caption="Teste", label="tab:test")
        csv_out = paper_table.to_csv(rows)

        self.assertIn("MTTR*", md)
        self.assertIn(r"\begin{table}", tex)
        self.assertIn("mttr_resolved_center", csv_out)

    def test_legacy_results_compatibility(self):
        legacy_dir = Path(__file__).resolve().parent.parent / "results" / "legacy"
        if not legacy_dir.exists():
            self.skipTest("results/legacy not present")
        legacy_runs = [
            json.loads(p.read_text(encoding="utf-8"))
            for p in sorted(legacy_dir.glob("run_*.json"))
        ]
        self.assertGreater(len(legacy_runs), 0)
        rows = paper_table.aggregate_runs(legacy_runs, stats_mode="mean_std")
        # Deve agrupar pelos 3 limites (5, 20, 100) sem erros
        limits = sorted(r["limit"] for r in rows)
        self.assertEqual(limits, [5, 20, 100])
        # Verifica que o MTTR efetivo (descontando TTD bimodal) no limit=20 é bem menor que 61.7s de desvio!
        lim20 = next(r for r in rows if r["limit"] == 20)
        self.assertLess(lim20["mttr"][1], 10.0)


if __name__ == "__main__":
    unittest.main()
