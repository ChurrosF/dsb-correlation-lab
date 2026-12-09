"""Testes de integração dry-run do OrchestratorBridge (AIOpsLab + Korrel8r)."""

import tempfile
import unittest
from pathlib import Path

from benchmark.config import BenchmarkConfig
from benchmark.integration.orchestrator_bridge import OrchestratorBridge


class TestOrchestratorBridge(unittest.TestCase):
    def test_dry_run_mitigation_korrel8r_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = BenchmarkConfig.load()
            cfg.results_dir = Path(tmp)
            bridge = OrchestratorBridge(config=cfg)

            ev = bridge.run_single_experiment(
                problem_id="social_net_pod_crashloop-mitigation-1",
                model="nvidia/nemotron-3.5-lightning",
                korrel8r_limit=20,
                agent_mode="korrel8r",
                dry_run=True,
                verbose=False,
            )
            self.assertEqual(ev.framework, "aiopslab")
            self.assertEqual(ev.outcome.status, "RESOLVED")
            self.assertTrue(ev.outcome.success)
            self.assertEqual(ev.config["agent_mode"], "korrel8r")
            self.assertEqual(ev.config["korrel8r_object_limit"], 20)
            self.assertEqual(ev.efficiency.queries_used, 2)
            self.assertIn("k8s", ev.causal_accuracy.evidence_domains)
            self.assertIn("log", ev.causal_accuracy.evidence_domains)
            self.assertIsNotNone(ev.timings.ttm_seconds)
            self.assertGreaterEqual(ev.timings.agent_duration_seconds, 0.0)
            saved_files = list(Path(tmp).glob("run_*.json"))
            self.assertEqual(len(saved_files), 1)

    def test_dry_run_localization_baseline_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = BenchmarkConfig.load()
            cfg.results_dir = Path(tmp)
            bridge = OrchestratorBridge(config=cfg)

            ev = bridge.run_single_experiment(
                problem_id="social_net_pod_crashloop-localization-1",
                model="nvidia/nemotron-3.5-lightning",
                agent_mode="baseline",
                dry_run=True,
                verbose=False,
            )
            self.assertEqual(ev.outcome.status, "RESOLVED")
            self.assertTrue(ev.outcome.success)
            self.assertEqual(ev.config["agent_mode"], "baseline")
            self.assertEqual(ev.config["korrel8r_object_limit"], 0)
            self.assertEqual(ev.efficiency.queries_used, 0)
            self.assertIsNotNone(ev.timings.ttrc_seconds)
            self.assertIsNone(ev.timings.ttm_seconds)


if __name__ == "__main__":
    unittest.main()
