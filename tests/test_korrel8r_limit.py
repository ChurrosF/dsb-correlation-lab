"""Testes unitários de enforcement de --limit no Korrel8rClient e Korrel8rActions."""

import json
import unittest

from benchmark.agent.budget_manager import BudgetManager
from benchmark.config import Korrel8rConfig
from benchmark.korrel8r.actions import Korrel8rActions
from benchmark.korrel8r.client import Korrel8rClient


class TestKorrel8rObjectLimit(unittest.TestCase):
    def test_objects_respects_max_objects_per_query(self):
        cfg = Korrel8rConfig()
        for limit in [2, 5, 20, 50]:
            client = Korrel8rClient(
                cfg,
                max_objects_per_query=limit,
                app_namespace="test-social-network",
                dry_run=True,
            )
            res = client.objects(
                'log:infrastructure:{"namespace":"test-social-network","labels":{"service":"user-service"}}'
            )
            self.assertEqual(res["korrel8r_object_limit"], limit)
            self.assertLessEqual(len(res["objects"]), limit)
            self.assertEqual(res["objects_returned"], len(res["objects"]))
            self.assertIn("log", client.domains_traversed)

    def test_neighbours_and_goals_enforce_limits_and_track_domains(self):
        cfg = Korrel8rConfig()
        client = Korrel8rClient(
            cfg,
            max_objects_per_query=2,
            app_namespace="test-social-network",
            dry_run=True,
        )
        res = client.neighbours(
            'k8s:Deployment.v1.apps:{"namespace":"test-social-network","name":"user-service"}',
            depth=2,
        )
        self.assertLessEqual(len(res["nodes"]), 2)
        self.assertIn("k8s", client.domains_traversed)

        goals_res = client.goals(
            'k8s:Pod.v1:{"namespace":"test-social-network"}',
            ["trace:span", "log:infrastructure"],
        )
        self.assertLessEqual(len(goals_res["nodes"]), 2)
        self.assertIn("trace", client.domains_traversed)
        self.assertIn("log", client.domains_traversed)

    def test_korrel8r_actions_enforce_query_budget(self):
        cfg = Korrel8rConfig()
        client = Korrel8rClient(cfg, max_objects_per_query=5, dry_run=True)
        budget = BudgetManager(max_turns=10, max_queries=2)
        actions = Korrel8rActions(client=client, budget=budget)

        out1 = json.loads(actions.korrel8r_neighbours('k8s:Pod.v1:{"namespace":"test-social-network"}'))
        out2 = json.loads(actions.korrel8r_objects('log:infrastructure:{"namespace":"test-social-network"}'))
        out3 = json.loads(actions.korrel8r_objects('log:infrastructure:{"namespace":"test-social-network"}'))

        self.assertNotIn("error", out1)
        self.assertNotIn("error", out2)
        self.assertIn("error", out3)
        self.assertIn("MAX_KORREL8R_QUERIES", out3["error"])


if __name__ == "__main__":
    unittest.main()
