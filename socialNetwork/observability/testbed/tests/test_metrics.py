"""Testes unitários do motor de avaliação e métricas (SR, DR, BER, Ground Truth)."""

import time
import unittest

from testbed.agent.agent_loop import AgentExecutionResult
from testbed.chaos.base_scenario import GroundTruth
from testbed.config import TestbedConfig
from testbed.evaluation.metrics import BenchmarkEvaluator


class TestBenchmarkMetrics(unittest.TestCase):
    def setUp(self):
        self.cfg = TestbedConfig()
        self.evaluator = BenchmarkEvaluator(self.cfg)
        self.gt = GroundTruth(
            scenario_name="pod_kill",
            target_service="user-service",
            namespace="default",
            fault_category="POD_CRASHLOOP",
            fault_keywords=["user-service", "crashloop", "exit 1"],
        )

    def test_resolved_outcome_and_accuracy(self):
        t0 = time.time() - 60
        agent_res = AgentExecutionResult(
            status="RESOLVED",
            diagnosis_submitted=True,
            root_cause_component="user-service",
            fault_category="POD_CRASHLOOP",
            explanation="Container exited with exit 1 causing CrashLoopBackOff",
            remediation_applied="rollout_undo",
            remediation_succeeded=True,
            first_query_at=t0 + 5,
            remediated_at=t0 + 40,
            diagnosed_at=t0 + 50,
            finished_at=t0 + 55,
            prompt_tokens=5000,
            completion_tokens=500,
            turns_used=4,
            queries_used=2,
            remediations_used=1,
        )
        ev = self.evaluator.evaluate_run(
            experiment_id="test_001",
            model="google/gemini-2.5-flash",
            korrel8r_object_limit=20,
            ground_truth=self.gt,
            injected_at=t0,
            agent_result=agent_res,
            domains_traversed={"k8s", "log", "alert"},
        )
        self.assertEqual(ev.outcome.status, "RESOLVED")
        self.assertTrue(ev.outcome.success)
        self.assertTrue(ev.causal_accuracy.component_hit)
        self.assertTrue(ev.causal_accuracy.fault_match)
        self.assertFalse(ev.causal_accuracy.hallucinated_component)
        self.assertAlmostEqual(ev.timings.ttd_seconds, 5.0, places=1)
        self.assertAlmostEqual(ev.timings.ttrc_seconds, 50.0, places=1)

    def test_aggregate_metrics_sr_dr_ber(self):
        t0 = time.time() - 30
        ev_resolved = self.evaluator.evaluate_run(
            experiment_id="r1",
            model="google/gemini-2.5-flash",
            korrel8r_object_limit=20,
            ground_truth=self.gt,
            injected_at=t0,
            agent_result=AgentExecutionResult(
                status="RESOLVED",
                diagnosis_submitted=True,
                root_cause_component="user-service",
                fault_category="POD_CRASHLOOP",
                explanation="crashloop",
                remediation_succeeded=True,
                turns_used=4,
                queries_used=2,
                remediations_used=1,
                prompt_tokens=4000,
                completion_tokens=400,
            ),
            domains_traversed={"k8s", "log"},
        )
        ev_diagnosed_only = self.evaluator.evaluate_run(
            experiment_id="r2",
            model="google/gemini-2.5-flash",
            korrel8r_object_limit=5,
            ground_truth=self.gt,
            injected_at=t0,
            agent_result=AgentExecutionResult(
                status="DIAGNOSED_ONLY",
                diagnosis_submitted=True,
                root_cause_component="user-service",
                fault_category="POD_CRASHLOOP",
                explanation="crashloop",
                remediation_succeeded=False,
                turns_used=6,
                queries_used=5,
                remediations_used=2,
                prompt_tokens=8000,
                completion_tokens=600,
            ),
            domains_traversed={"k8s"},
        )
        ev_exhausted = self.evaluator.evaluate_run(
            experiment_id="r3",
            model="google/gemini-2.5-flash",
            korrel8r_object_limit=5,
            ground_truth=self.gt,
            injected_at=t0,
            agent_result=AgentExecutionResult(
                status="BUDGET_EXHAUSTED",
                diagnosis_submitted=False,
                turns_used=10,
                queries_used=10,
                remediations_used=0,
                prompt_tokens=15000,
                completion_tokens=1000,
            ),
            domains_traversed={"k8s"},
        )

        agg = BenchmarkEvaluator.aggregate(
            [ev_resolved, ev_diagnosed_only, ev_exhausted]
        )
        self.assertEqual(agg.total_runs, 3)
        self.assertAlmostEqual(agg.success_rate_pct, 33.3, places=1)
        self.assertAlmostEqual(agg.diagnostic_accuracy_rate_pct, 66.7, places=1)
        self.assertAlmostEqual(agg.budget_exhaustion_rate_pct, 33.3, places=1)


if __name__ == "__main__":
    unittest.main()
