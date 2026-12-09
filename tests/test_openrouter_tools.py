"""Testes unitários de schemas OpenAI, OpenRouterClient e modos korrel8r/baseline."""

import json
import unittest
import urllib.error
from unittest.mock import MagicMock, patch

from benchmark.agent.openrouter_client import OpenRouterClient
from benchmark.config import OpenRouterConfig
from benchmark.korrel8r.actions import build_openai_tools_schema


class TestOpenRouterTools(unittest.TestCase):
    def test_tools_schema_korrel8r_vs_baseline(self):
        apis = {
            "get_logs(namespace: str, service: str)": "logs",
            "get_metrics(namespace: str, duration: int)": "metrics",
            "get_traces(namespace: str, duration: int)": "traces",
            "exec_shell(command: str)": "shell",
            "submit(answer: str)": "submit",
        }
        korr_tools = build_openai_tools_schema(
            apis=apis, max_objects_per_query=15, include_korrel8r=True
        )
        base_tools = build_openai_tools_schema(
            apis=apis, max_objects_per_query=15, include_korrel8r=False
        )
        korr_names = {t["function"]["name"] for t in korr_tools}
        base_names = {t["function"]["name"] for t in base_tools}

        self.assertIn("korrel8r_neighbours", korr_names)
        self.assertIn("korrel8r_objects", korr_names)
        self.assertIn("exec_shell", korr_names)
        self.assertIn("submit", korr_names)
        self.assertNotIn("get_logs", korr_names)
        self.assertNotIn("get_metrics", korr_names)
        self.assertNotIn("get_traces", korr_names)

        self.assertNotIn("korrel8r_neighbours", base_names)
        self.assertSetEqual(
            base_names, {"get_logs", "get_metrics", "get_traces", "exec_shell", "submit"}
        )

    def test_mock_sequence_tool_calling_korrel8r(self):
        client = OpenRouterClient(OpenRouterConfig(), dry_run=True)
        tools = build_openai_tools_schema(
            apis={"exec_shell(command: str)": "s", "submit()": "sub"},
            max_objects_per_query=20,
            include_korrel8r=True,
        )
        r1 = client.chat_completion(messages=[], tools=tools)
        self.assertEqual(r1.tool_calls[0].name, "korrel8r_neighbours")
        r2 = client.chat_completion(messages=[], tools=tools)
        self.assertEqual(r2.tool_calls[0].name, "korrel8r_objects")
        r3 = client.chat_completion(messages=[], tools=tools)
        self.assertEqual(r3.tool_calls[0].name, "exec_shell")
        r4 = client.chat_completion(messages=[], tools=tools)
        self.assertEqual(r4.tool_calls[0].name, "submit")

    def test_model_alias_resolution(self):
        client = OpenRouterClient(
            OpenRouterConfig(), model="nemotron-3.5-lightning", dry_run=True
        )
        self.assertEqual(client.model, "nvidia/nemotron-3.5-lightning")

    @patch("benchmark.agent.openrouter_client.time.sleep", return_value=None)
    @patch("benchmark.agent.openrouter_client.urllib.request.urlopen")
    def test_retry_on_transient_network_error(self, mock_urlopen, _mock_sleep):
        fake_resp = MagicMock()
        fake_resp.__enter__.return_value.read.return_value = json.dumps(
            {
                "choices": [{"message": {"role": "assistant", "content": "ok"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            }
        ).encode("utf-8")

        mock_urlopen.side_effect = [
            urllib.error.URLError("Connection refused / transient socket drop"),
            fake_resp,
        ]
        client = OpenRouterClient(
            OpenRouterConfig(), api_key="test-key", dry_run=False
        )
        resp = client.chat_completion(messages=[], tools=[], max_retries=2)
        self.assertEqual(resp.content, "ok")
        self.assertEqual(mock_urlopen.call_count, 2)


if __name__ == "__main__":
    unittest.main()
