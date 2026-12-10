"""Cliente HTTP OpenAI-compatível direcionado ao OpenRouter."""

from __future__ import annotations

import http.client
import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..config import OpenRouterConfig

RETRYABLE_HTTP_CODES = {408, 429, 500, 502, 503, 504}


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


MODEL_ALIASES: Dict[str, str] = {
    "nemotron-3.5-lightning": "nvidia/nemotron-3.5-lightning",
    "nemotron-3.5-lighting": "nvidia/nemotron-3.5-lightning",
    "nemotron 3.5 lightning": "nvidia/nemotron-3.5-lightning",
    "nemotron 3.5 lighting": "nvidia/nemotron-3.5-lightning",
    "nemotron-3.5-lightning:free": "nvidia/nemotron-3.5-lightning:free",
    "nemotron-3.5-super-vl": "nvidia/nemotron-3.5-super-vl",
    "nemotron 3.5 super vl": "nvidia/nemotron-3.5-super-vl",
    "deepseek-v4.1-flash": "deepseek/deepseek-v4.1-flash",
    "deepseek v4.1 flash": "deepseek/deepseek-v4.1-flash",
}


class OpenRouterClient:
    """Cliente para invocação de modelos via OpenRouter API com Function Calling."""

    def __init__(
        self,
        config: OpenRouterConfig,
        model: Optional[str] = None,
        api_key: Optional[str] = None,
        dry_run: bool = False,
        app_namespace: str = "test-social-network",
    ):
        self.config = config
        raw_model = (model or config.default_model).strip()
        self.model = MODEL_ALIASES.get(raw_model.lower(), raw_model)
        self.api_key = api_key or config.api_key
        self.dry_run = dry_run
        self.app_namespace = app_namespace
        self._mock_step = 0

    def chat_completion(
        self,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        temperature: float = 0.1,
        max_retries: int = 2,
        request_timeout: float = 35.0,
        deadline_epoch: Optional[float] = None,
    ) -> LLMResponse:
        if self.dry_run:
            return self._generate_mock_response(tools=tools)

        if not self.api_key:
            raise ValueError(
                "OPENROUTER_API_KEY não definida! Defina a variável de ambiente "
                "OPENROUTER_API_KEY, coloque em .env, passe --api-key ou execute com --dry-run."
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

        body: Dict[str, Any] = {}
        last_error: Optional[Exception] = None
        for attempt in range(max_retries + 1):
            attempt_timeout = float(request_timeout)
            if deadline_epoch is not None:
                remaining = deadline_epoch - time.time()
                if remaining <= 1.0:
                    raise TimeoutError(
                        "Tempo limite da sessão atingido antes de nova tentativa no OpenRouter."
                    )
                attempt_timeout = min(attempt_timeout, max(1.0, remaining))

            req = urllib.request.Request(url, data=data, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=attempt_timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                last_error = None
                break
            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="replace")
                if exc.code in RETRYABLE_HTTP_CODES and attempt < max_retries:
                    delay = 2 ** (attempt + 1)
                    if deadline_epoch is not None and (time.time() + delay) >= deadline_epoch:
                        raise TimeoutError(
                            f"Tempo limite da sessão atingido após HTTP {exc.code} no OpenRouter."
                        ) from exc
                    print(
                        f"    [OpenRouter] HTTP {exc.code} transitório; "
                        f"tentando novamente em {delay}s ({attempt + 1}/{max_retries})..."
                    )
                    time.sleep(delay)
                    last_error = exc
                    continue
                raise RuntimeError(
                    f"Erro na API do OpenRouter (HTTP {exc.code}): {err_body}"
                ) from exc
            except (
                urllib.error.URLError,
                TimeoutError,
                OSError,
                http.client.HTTPException,
                json.JSONDecodeError,
            ) as exc:
                last_error = exc
                if attempt < max_retries:
                    delay = 2 ** (attempt + 1)
                    if deadline_epoch is not None and (time.time() + delay) >= deadline_epoch:
                        raise TimeoutError(
                            f"Tempo limite da sessão atingido após timeout/erro no OpenRouter: {exc}"
                        ) from exc
                    print(
                        f"    [OpenRouter] Erro de rede/conexão ({exc}); "
                        f"tentando novamente em {delay}s ({attempt + 1}/{max_retries})..."
                    )
                    time.sleep(delay)
                    continue
                raise RuntimeError(
                    f"Falha de conexão com o OpenRouter após {max_retries + 1} tentativas: {exc}"
                ) from exc

        if last_error is not None:
            raise RuntimeError(
                f"Falha ao obter resposta do OpenRouter: {last_error}"
            ) from last_error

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
                    id=tc.get("id") or f"call_{len(parsed_tcs) + 1}",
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

    def _make_mock_tool_resp(
        self,
        call_id: str,
        name: str,
        arguments: Dict[str, Any],
        content: str,
        prompt_tokens: int,
        completion_tokens: int,
    ) -> LLMResponse:
        return LLMResponse(
            content=content,
            tool_calls=[ToolCallItem(id=call_id, name=name, arguments=arguments)],
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            raw_message={
                "role": "assistant",
                "content": content,
                "tool_calls": [
                    {
                        "id": call_id,
                        "type": "function",
                        "function": {
                            "name": name,
                            "arguments": json.dumps(arguments, ensure_ascii=False),
                        },
                    }
                ],
            },
        )

    def _generate_mock_response(self, tools: List[Dict[str, Any]]) -> LLMResponse:
        """Simula um agente SRE operando via AIOpsLab (modos korrel8r/baseline e tarefas)."""
        self._mock_step += 1
        ns = self.app_namespace
        tool_map = {
            (t.get("function") or {}).get("name", ""): (t.get("function") or {})
            for t in (tools or [])
        }
        tool_names = set(tool_map.keys())
        has_neighbours = "korrel8r_neighbours" in tool_names
        has_goals = "korrel8r_goals" in tool_names
        has_objects = "korrel8r_objects" in tool_names
        has_exec_shell = "exec_shell" in tool_names
        submit_props = (
            (tool_map.get("submit") or {}).get("parameters", {}).get("properties", {})
        )
        is_analysis = "system_level" in submit_props and "fault_type" in submit_props

        if self._mock_step == 1:
            if has_neighbours:
                return self._make_mock_tool_resp(
                    call_id="call_mock_1",
                    name="korrel8r_neighbours",
                    arguments={
                        "query": f'k8s:Deployment.v1.apps:{{"namespace":"{ns}","name":"user-service"}}',
                    },
                    content="Explorando a vizinhança de user-service no Korrel8r.",
                    prompt_tokens=850,
                    completion_tokens=110,
                )
            if has_goals:
                return self._make_mock_tool_resp(
                    call_id="call_mock_1",
                    name="korrel8r_goals",
                    arguments={
                        "query": f'k8s:Deployment.v1.apps:{{"namespace":"{ns}","name":"user-service"}}',
                        "goal_classes": ["log:application", "k8s:Event.v1", "trace:span"],
                    },
                    content="Buscando caminhos por objetivo no Korrel8r.",
                    prompt_tokens=850,
                    completion_tokens=110,
                )
            return self._make_mock_tool_resp(
                call_id="call_mock_1",
                name="get_logs" if "get_logs" in tool_names else "exec_shell",
                arguments=(
                    {"service": "user-service", "namespace": ns}
                    if "get_logs" in tool_names
                    else {"command": f"kubectl -n {ns} get pods"}
                ),
                content="Coletando logs do user-service no modo baseline.",
                prompt_tokens=900,
                completion_tokens=100,
            )

        if self._mock_step == 2:
            if has_objects:
                return self._make_mock_tool_resp(
                    call_id="call_mock_2",
                    name="korrel8r_objects",
                    arguments={
                        "query": f'log:application:{{"namespace":"{ns}","labels":{{"service":"user-service"}}}}'
                    },
                    content="Consultando objetos de log correlacionados do user-service.",
                    prompt_tokens=1420,
                    completion_tokens=95,
                )
            return self._make_mock_tool_resp(
                call_id="call_mock_2",
                name="exec_shell",
                arguments={"command": f"kubectl -n {ns} describe deployment user-service"},
                content="Inspecionando deployment user-service via kubectl.",
                prompt_tokens=1500,
                completion_tokens=95,
            )

        if self._mock_step == 3 and has_exec_shell and not is_analysis:
            return self._make_mock_tool_resp(
                call_id="call_mock_3",
                name="exec_shell",
                arguments={
                    "command": f"kubectl -n {ns} rollout undo deployment/user-service"
                },
                content="Logs confirmam falha injetada. Executando remediação.",
                prompt_tokens=1950,
                completion_tokens=120,
            )

        if is_analysis:
            return self._make_mock_tool_resp(
                call_id="call_mock_4",
                name="submit",
                arguments={
                    "system_level": "Virtualization",
                    "fault_type": "Misconfiguration",
                },
                content="Análise de causa raiz concluída. Submetendo resposta ao AIOpsLab.",
                prompt_tokens=2300,
                completion_tokens=140,
            )

        return self._make_mock_tool_resp(
            call_id="call_mock_4",
            name="submit",
            arguments={"answer": "user-service"},
            content="Causa raiz identificada e mitigação concluída. Submetendo resposta ao AIOpsLab.",
            prompt_tokens=2300,
            completion_tokens=140,
        )
