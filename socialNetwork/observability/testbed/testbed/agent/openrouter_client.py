"""Cliente HTTP OpenAI-compatível direcionado ao OpenRouter."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..config import OpenRouterConfig


@dataclass
class ToolCallItem:
    id: str
    name: str
    arguments: Dict[str, Any]


@dataclass
class LLMResponse:
    content: str = ""
    tool_calls: List[ToolCallItem] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    raw_message: Dict[str, Any] = field(default_factory=dict)


class OpenRouterClient:
    """Cliente para invocação de modelos via OpenRouter API com Function Calling."""

    def __init__(
        self,
        config: OpenRouterConfig,
        model: Optional[str] = None,
        api_key: Optional[str] = None,
        dry_run: bool = False,
    ):
        self.config = config
        self.model = model or config.default_model
        self.api_key = api_key or config.api_key
        self.dry_run = dry_run
        self._mock_step = 0

    def chat_completion(
        self,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        temperature: float = 0.1,
    ) -> LLMResponse:
        if self.dry_run:
            return self._generate_mock_response()

        if not self.api_key:
            raise ValueError(
                "OPENROUTER_API_KEY não definida! Defina a variável de ambiente "
                "OPENROUTER_API_KEY, passe --api-key ou execute com --dry-run."
            )

        url = f"{self.config.base_url.rstrip('/')}/chat/completions"
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
            "temperature": temperature,
        }

        data = json.dumps(payload).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": self.config.site_url,
            "X-Title": self.config.app_name,
        }

        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"Erro na API do OpenRouter (HTTP {exc.code}): {err_body}"
            ) from exc

        choices = body.get("choices") or []
        if not choices:
            raise RuntimeError(f"Resposta vazia do OpenRouter: {body}")

        message = choices[0].get("message") or {}
        content = message.get("content") or ""
        raw_tcs = message.get("tool_calls") or []

        parsed_tcs: List[ToolCallItem] = []
        for tc in raw_tcs:
            fn = tc.get("function") or {}
            raw_args = fn.get("arguments") or "{}"
            if isinstance(raw_args, str):
                try:
                    args_dict = json.loads(raw_args)
                except Exception:
                    args_dict = {}
            elif isinstance(raw_args, dict):
                args_dict = raw_args
            else:
                args_dict = {}
            parsed_tcs.append(
                ToolCallItem(
                    id=tc.get("id") or f"call_{len(parsed_tcs)+1}",
                    name=fn.get("name") or "",
                    arguments=args_dict,
                )
            )

        usage = body.get("usage") or {}
        return LLMResponse(
            content=content,
            tool_calls=parsed_tcs,
            prompt_tokens=int(usage.get("prompt_tokens", 0)),
            completion_tokens=int(usage.get("completion_tokens", 0)),
            raw_message=message,
        )

    def _generate_mock_response(self) -> LLMResponse:
        """Simula um agente SRE investigando com Korrel8r para validação dry-run."""
        self._mock_step += 1
        if self._mock_step == 1:
            return LLMResponse(
                content="Vou explorar a vizinhança do Deployment user-service no Korrel8r.",
                tool_calls=[
                    ToolCallItem(
                        id="call_mock_1",
                        name="korrel8r_neighbours",
                        arguments={
                            "query": 'k8s:Deployment.v1.apps:{"namespace":"default","name":"user-service"}',
                            "depth": 2,
                        },
                    )
                ],
                prompt_tokens=850,
                completion_tokens=110,
                raw_message={
                    "role": "assistant",
                    "content": "Vou explorar a vizinhança do Deployment user-service no Korrel8r.",
                    "tool_calls": [
                        {
                            "id": "call_mock_1",
                            "type": "function",
                            "function": {
                                "name": "korrel8r_neighbours",
                                "arguments": json.dumps(
                                    {
                                        "query": 'k8s:Deployment.v1.apps:{"namespace":"default","name":"user-service"}',
                                        "depth": 2,
                                    }
                                ),
                            },
                        }
                    ],
                },
            )
        if self._mock_step == 2:
            return LLMResponse(
                content="Vou consultar os logs de infraestrutura correlacionados do user-service.",
                tool_calls=[
                    ToolCallItem(
                        id="call_mock_2",
                        name="korrel8r_objects",
                        arguments={
                            "query": 'log:infrastructure:{"namespace":"default","labels":{"service":"user-service"}}'
                        },
                    )
                ],
                prompt_tokens=1420,
                completion_tokens=95,
                raw_message={
                    "role": "assistant",
                    "content": "Vou consultar os logs de infraestrutura correlacionados do user-service.",
                    "tool_calls": [
                        {
                            "id": "call_mock_2",
                            "type": "function",
                            "function": {
                                "name": "korrel8r_objects",
                                "arguments": json.dumps(
                                    {
                                        "query": 'log:infrastructure:{"namespace":"default","labels":{"service":"user-service"}}'
                                    }
                                ),
                            },
                        }
                    ],
                },
            )
        if self._mock_step == 3:
            return LLMResponse(
                content="Logs confirmam falha no container do user-service (exit code 1). Aplicando rollout_undo.",
                tool_calls=[
                    ToolCallItem(
                        id="call_mock_3",
                        name="k8s_remediate",
                        arguments={
                            "action": "rollout_undo",
                            "target_resource": "user-service",
                            "namespace": "default",
                        },
                    )
                ],
                prompt_tokens=1950,
                completion_tokens=120,
                raw_message={
                    "role": "assistant",
                    "content": "Logs confirmam falha no container do user-service (exit code 1). Aplicando rollout_undo.",
                    "tool_calls": [
                        {
                            "id": "call_mock_3",
                            "type": "function",
                            "function": {
                                "name": "k8s_remediate",
                                "arguments": json.dumps(
                                    {
                                        "action": "rollout_undo",
                                        "target_resource": "user-service",
                                        "namespace": "default",
                                    }
                                ),
                            },
                        }
                    ],
                },
            )
        return LLMResponse(
            content="Submetendo o diagnóstico final do incidente resolvido.",
            tool_calls=[
                ToolCallItem(
                    id="call_mock_4",
                    name="submit_final_diagnosis",
                    arguments={
                        "root_cause_component": "user-service",
                        "fault_category": "POD_CRASHLOOP",
                        "explanation": (
                            "O grafo do Korrel8r e os logs de infraestrutura revelaram "
                            "que o pod do user-service estava em CrashLoopBackOff devido a exit code 1."
                        ),
                        "remediation_applied": "rollout_undo no deployment/user-service",
                    },
                )
            ],
            prompt_tokens=2300,
            completion_tokens=140,
            raw_message={
                "role": "assistant",
                "content": "Submetendo o diagnóstico final do incidente resolvido.",
                "tool_calls": [
                    {
                        "id": "call_mock_4",
                        "type": "function",
                        "function": {
                            "name": "submit_final_diagnosis",
                            "arguments": json.dumps(
                                {
                                    "root_cause_component": "user-service",
                                    "fault_category": "POD_CRASHLOOP",
                                    "explanation": (
                                        "O grafo do Korrel8r e os logs de infraestrutura revelaram "
                                        "que o pod do user-service estava em CrashLoopBackOff devido a exit code 1."
                                    ),
                                    "remediation_applied": "rollout_undo no deployment/user-service",
                                }
                            ),
                        },
                    }
                ],
            },
        )

