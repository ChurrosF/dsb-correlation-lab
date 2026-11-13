"""Testes unitários para enforcement do limite de objetos por query no Korrel8r."""

import unittest

from testbed.config import Korrel8rConfig
from testbed.korrel8r.cli_wrapper import Korrel8rCLIWrapper


class TestKorrel8rObjectLimit(unittest.TestCase):
    def test_objects_respects_max_objects_per_query(self):
        cfg = Korrel8rConfig()
        for limit in [2, 5, 20, 50]:
            wrapper = Korrel8rCLIWrapper(
                cfg, max_objects_per_query=limit, dry_run=True
            )
            res = wrapper.objects(
                'log:infrastructure:{"namespace":"default","labels":{"service":"user-service"}}'
            )
            self.assertEqual(res["korrel8r_object_limit"], limit)
            self.assertLessEqual(len(res["objects"]), limit)
            self.assertEqual(res["objects_returned"], len(res["objects"]))
            self.assertIn("log", wrapper.domains_traversed)

    def test_neighbours_and_goals_enforce_limits_and_track_domains(self):
        cfg = Korrel8rConfig()
        wrapper = Korrel8rCLIWrapper(
            cfg, max_objects_per_query=2, dry_run=True
        )
        res = wrapper.neighbours(
            'k8s:Deployment.v1.apps:{"namespace":"default","name":"user-service"}',
            depth=2,
        )
        self.assertLessEqual(len(res["nodes"]), 2)
        self.assertIn("k8s", wrapper.domains_traversed)

        goals_res = wrapper.goals(
            'k8s:Pod.v1:{"namespace":"default"}',
            ["trace:span", "log:infrastructure"],
        )
        self.assertLessEqual(len(goals_res["nodes"]), 2)
        self.assertIn("trace", wrapper.domains_traversed)
        self.assertIn("log", wrapper.domains_traversed)


if __name__ == "__main__":
    unittest.main()

