"""Testes unitários do agente Korrel8rAIOpsLabAgent (interface oficial AIOpsLab)."""

import asyncio
import unittest

from benchmark.agent.aiopslab_agent import (
    Korrel8rAIOpsLabAgent,
    format_aiopslab_action,
)
from benchmark.agent.budget_manager import BudgetManager
from benchmark.agent.openrouter_client import OpenRouterClient
from benchmark.config import OpenRouterConfig
from benchmark.integration.orchestrator_bridge import _parse_action_block


class TestAIOpsLabAgent(unittest.TestCase):
    def test_format_aiopslab_action_parseable(self):
        block = format_aiopslab_action(
            "korrel8r_neighbours",
            {"query": 'k8s:Pod.v1:{"namespace":"test-social-network"}', "depth": 3},
            task_type="mitigation",
        )
        fn, pos, kw = _parse_action_block(block)
        self.assertEqual(fn, "korrel8r_neighbours")
        self.assertEqual(pos, [])
        self.assertEqual(kw["depth"], 3)
        self.assertIn("test-social-network", kw["query"])

    def test_submit_formatting_varies_by_task_type(self):
        mit_block = format_aiopslab_action(
            "submit", {"answer": "user-service"}, task_type="mitigation"
        )
        fn, pos, kw = _parse_action_block(mit_block)
        self.assertEqual(fn, "submit")
        self.assertEqual(pos, [])

        loc_block = format_aiopslab_action(
            "submit", {"answer": "user-service"}, task_type="localization"
        )
        fn, pos, _ = _parse_action_block(loc_block)
        self.assertEqual(fn, "submit")
        self.assertEqual(pos, [["user-service"]])

        det_block = format_aiopslab_action(
            "submit", {"answer": "yes"}, task_type="detection"
        )
        fn, pos, _ = _parse_action_block(det_block)
        self.assertEqual(fn, "submit")
        self.assertEqual(pos, ["Yes"])

    def test_real_aiopslab_response_parser_compatibility(self):
        import importlib.util
        from pathlib import Path
        from benchmark.integration.socialnet_app import ensure_aiopslab_config

        cfg_path = ensure_aiopslab_config()
        if cfg_path is None:
            self.skipTest("aiopslab not installed in this interpreter")

        parser_file = cfg_path.parent / "orchestrator" / "parser.py"
        if not parser_file.is_file():
            self.skipTest("aiopslab parser.py not found")

        spec = importlib.util.spec_from_file_location("aiopslab_real_parser", parser_file)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        ResponseParser = mod.ResponseParser

        parser = ResponseParser()
        samples = [
            format_aiopslab_action(
                "korrel8r_neighbours",
                {"query": 'k8s:Deployment.v1.apps:{"namespace":"test-social-network","name":"user-service"}', "depth": 2},
                task_type="mitigation",
            ),
            format_aiopslab_action(
                "korrel8r_goals",
                {"query": 'k8s:Pod.v1:{"namespace":"test-social-network"}', "goal_classes": ["log:infrastructure", "trace:span"]},
                task_type="mitigation",
            ),
            format_aiopslab_action(
                "exec_shell",
                {"command": "kubectl -n test-social-network rollout undo deployment/user-service"},
                task_type="mitigation",
            ),
            format_aiopslab_action("get_logs", {"service": "user-service"}, task_type="localization"),
            format_aiopslab_action("submit", {}, task_type="mitigation"),
            format_aiopslab_action("submit", {"answer": "user-service"}, task_type="localization"),
            format_aiopslab_action("submit", {"answer": "Yes"}, task_type="detection"),
        ]
        for s in samples:
            parsed = parser.parse(s)
            self.assertIn("api_name", parsed)
            self.assertTrue(parsed["api_name"])

    def test_agent_init_context_and_async_get_action(self):
        client = OpenRouterClient(OpenRouterConfig(), dry_run=True)
        budget = BudgetManager(max_turns=10, max_queries=10)
        agent = Korrel8rAIOpsLabAgent(
            llm_client=client,
            budget=budget,
            max_objects_per_query=20,
            app_namespace="test-social-network",
            agent_mode="korrel8r",
            problem_id="social_net_pod_crashloop-mitigation-1",
        )
        agent.init_context(
            problem_desc="CrashLoopBackOff in SocialNetwork",
            instructions="Mitigate the faulty service and call submit().",
            apis={"exec_shell(command: str)": "run shell", "submit()": "finish"},
        )

        act1 = asyncio.run(agent.get_action("Incident started."))
        fn1, _, kw1 = _parse_action_block(act1)
        self.assertEqual(fn1, "korrel8r_neighbours")
        self.assertIn("test-social-network", kw1["query"])
        self.assertEqual(agent.steps_used, 1)
        self.assertEqual(agent.korrel8r_queries_used, 1)
        self.assertGreater(agent.prompt_tokens, 0)


if __name__ == "__main__":
    unittest.main()
