"""Testes unitários do KrknRunner e catálogo de cenários."""

import unittest

from testbed.chaos.catalog import get_scenario
from testbed.chaos.krkn_runner import KrknRunner


class TestKrknRunner(unittest.TestCase):
    def test_build_command_and_dry_run(self):
        runner = KrknRunner()
        flags = {
            "--namespace": "default",
            "--pod-label": "service=user-service",
            "--disruption-count": "1",
        }
        cmd = runner.build_command("pod-scenarios", flags)
        self.assertIn("run", cmd)
        self.assertIn("pod-scenarios", cmd)
        self.assertIn("--pod-label", cmd)
        self.assertIn("service=user-service", cmd)

        res = runner.run_scenario("pod-scenarios", flags, dry_run=True)
        self.assertTrue(res.dry_run)
        self.assertEqual(res.returncode, 0)

    def test_scenario_catalog_lifecycle_dry_run(self):
        for name in ["pod_kill", "container_kill", "app_outage"]:
            scenario = get_scenario(name, target_service="user-service")
            gt = scenario.get_ground_truth()
            self.assertEqual(gt.target_service, "user-service")
            self.assertTrue(scenario.pre_check(dry_run=True))
            inj = scenario.inject(dry_run=True)
            self.assertEqual(inj["scenario"], name)
            self.assertTrue(scenario.verify_recovery(dry_run=True))
            scenario.teardown(dry_run=True)
            self.assertFalse(scenario.active)


if __name__ == "__main__":
    unittest.main()

