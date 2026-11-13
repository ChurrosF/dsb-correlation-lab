"""Testes unitários de compatibilidade de schemas de ferramentas e OpenRouterClient."""

import unittest

from testbed.agent.openrouter_client import OpenRouterClient
from testbed.config import OpenRouterConfig
from testbed.korrel8r.tool_definitions import get_agent_tools_schema


class TestOpenRouterTools(unittest.TestCase):
    def test_tools_schema_structure(self):
        tools = get_agent_tools_schema(max_objects_per_query=15)
        self.assertEqual(len(tools), 7)
        names = {t["function"]["name"] for t in tools}
        self.assertSetEqual(
            names,
            {
                "korrel8r_neighbours",
                "korrel8r_goals",
                "korrel8r_objects",
                "korrel8r_list_goals",
                "k8s_describe_resource",
                "k8s_remediate",
                "submit_final_diagnosis",
            },
        )
        for t in tools:
            self.assertEqual(t["type"], "function")
            self.assertIn("parameters", t["function"])

    def test_mock_sequence_tool_calling(self):
        client = OpenRouterClient(OpenRouterConfig(), dry_run=True)
        tools = get_agent_tools_schema(max_objects_per_query=20)
        r1 = client.chat_completion(messages=[], tools=tools)
        self.assertEqual(r1.tool_calls[0].name, "korrel8r_neighbours")
        r2 = client.chat_completion(messages=[], tools=tools)
        self.assertEqual(r2.tool_calls[0].name, "korrel8r_objects")
        r3 = client.chat_completion(messages=[], tools=tools)
        self.assertEqual(r3.tool_calls[0].name, "k8s_remediate")
        r4 = client.chat_completion(messages=[], tools=tools)
        self.assertEqual(r4.tool_calls[0].name, "submit_final_diagnosis")


if __name__ == "__main__":
    unittest.main()
