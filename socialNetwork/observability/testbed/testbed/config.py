"""Configuração central do ambiente de testes e benchmark."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    import yaml
except ImportError:
    yaml = None  # type: ignore


def _load_dotenv_if_present() -> None:
    """Carrega variáveis de arquivos .env locais se existirem."""
    candidates = [
        Path(__file__).resolve().parent.parent / ".env",
        Path(__file__).resolve().parents[2] / ".env",
        Path.cwd() / ".env",
    ]
    for env_path in candidates:
        if env_path.is_file():
            for line in env_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip().removeprefix("export ").strip()
                v = v.strip().strip("'").strip('"')
                if k and k not in os.environ:
                    os.environ[k] = v


_load_dotenv_if_present()


DEFAULT_PRICING: Dict[str, Tuple[float, float]] = {
    "google/gemini-2.5-flash": (0.15, 0.60),
    "google/gemini-2.5-pro": (1.25, 10.00),
    "anthropic/claude-3.5-sonnet": (3.00, 15.00),
    "deepseek/deepseek-chat": (0.27, 1.10),
    "meta-llama/llama-3.3-70b-instruct": (0.12, 0.30),
    "openai/gpt-4o-mini": (0.15, 0.60),
    "nvidia/llama-3.3-nemotron-super-49b-v1": (0.13, 0.40),
    "nvidia/nemotron-3.5-lightning": (0.10, 0.30),
}


@dataclass
class OpenRouterConfig:
    base_url: str = "https://openrouter.ai/api/v1"
    default_model: str = "google/gemini-2.5-flash"
    site_url: str = "https://github.com/delimitrou/DeathStarBench"
    app_name: str = "Korrel8r-Autonomous-SRE-Benchmark"
    api_key: Optional[str] = field(
        default_factory=lambda: os.environ.get("OPENROUTER_API_KEY")
    )
    pricing_per_million: Dict[str, Tuple[float, float]] = field(
        default_factory=lambda: dict(DEFAULT_PRICING)
    )

    def estimate_cost(
        self, model: str, prompt_tokens: int, completion_tokens: int
    ) -> float:
        p_rate, c_rate = self.pricing_per_million.get(model, (0.50, 1.50))
        return round(
            (prompt_tokens / 1_000_000.0) * p_rate
            + (completion_tokens / 1_000_000.0) * c_rate,
            6,
        )


@dataclass
class SOTALimitsConfig:
    max_turns: int = 10
    max_korrel8r_queries: int = 10
    max_remediation_retries: int = 2
    session_timeout_seconds: int = 240


@dataclass
class Korrel8rConfig:
    endpoint: str = "http://localhost:9080"
    k8s_proxy_path: str = (
        "/api/v1/namespaces/observability/services/http:korrel8r:8080/proxy/api/v1alpha1"
    )
    default_object_limit: int = 20
    since_minutes: int = 15
    timeout_seconds: int = 30


@dataclass
class PrometheusConfig:
    endpoint: str = "http://localhost:9090"
    k8s_proxy_path: str = (
        "/api/v1/namespaces/observability/services/http:prometheus:9090/proxy"
    )
    alert_wait_seconds: int = 120


@dataclass
class WorkloadConfig:
    enabled: bool = True
    rate: int = 20
    connections: int = 10
    threads: int = 2
    duration_seconds: int = 600
    target_url: str = "http://nginx-thrift.default.svc.cluster.local:8080"
    lua_script_local_dir: str = "../../wrk2/scripts/social-network"
    lua_script_pod_path: str = "/tmp/social-network/mixed-workload.lua"


@dataclass
class KubernetesConfig:
    context: str = "kind-social-network"
    app_namespace: str = "default"
    observability_namespace: str = "observability"
    loadgen_namespace: str = "loadgen"
    loadgen_pod: str = "loadgen"


@dataclass
class TestbedConfig:
    openrouter: OpenRouterConfig = field(default_factory=OpenRouterConfig)
    sota_limits: SOTALimitsConfig = field(default_factory=SOTALimitsConfig)
    korrel8r: Korrel8rConfig = field(default_factory=Korrel8rConfig)
    prometheus: PrometheusConfig = field(default_factory=PrometheusConfig)
    workload: WorkloadConfig = field(default_factory=WorkloadConfig)
    kubernetes: KubernetesConfig = field(default_factory=KubernetesConfig)
    results_dir: Path = field(
        default_factory=lambda: Path(__file__).resolve().parent.parent / "results"
    )

    @classmethod
    def load(cls, config_path: Optional[Path] = None) -> "TestbedConfig":
        if config_path is None:
            config_path = Path(__file__).resolve().parent.parent / "config.yaml"

        cfg = cls()
        if config_path.exists() and yaml is not None:
            with open(config_path, "r", encoding="utf-8") as f:
                raw = yaml.safe_load(f) or {}

            if "openrouter" in raw:
                or_raw = raw["openrouter"]
                pricing = dict(DEFAULT_PRICING)
                for k, v in or_raw.get("pricing_per_million", {}).items():
                    if isinstance(v, (list, tuple)) and len(v) == 2:
                        pricing[k] = (float(v[0]), float(v[1]))
                cfg.openrouter = OpenRouterConfig(
                    base_url=or_raw.get("base_url", cfg.openrouter.base_url),
                    default_model=or_raw.get(
                        "default_model", cfg.openrouter.default_model
                    ),
                    site_url=or_raw.get("site_url", cfg.openrouter.site_url),
                    app_name=or_raw.get("app_name", cfg.openrouter.app_name),
                    api_key=os.environ.get("OPENROUTER_API_KEY")
                    or or_raw.get("api_key"),
                    pricing_per_million=pricing,
                )

            if "sota_limits" in raw:
                sl = raw["sota_limits"]
                cfg.sota_limits = SOTALimitsConfig(
                    max_turns=int(sl.get("max_turns", cfg.sota_limits.max_turns)),
                    max_korrel8r_queries=int(
                        sl.get(
                            "max_korrel8r_queries",
                            cfg.sota_limits.max_korrel8r_queries,
                        )
                    ),
                    max_remediation_retries=int(
                        sl.get(
                            "max_remediation_retries",
                            cfg.sota_limits.max_remediation_retries,
                        )
                    ),
                    session_timeout_seconds=int(
                        sl.get(
                            "session_timeout_seconds",
                            cfg.sota_limits.session_timeout_seconds,
                        )
                    ),
                )

            if "korrel8r" in raw:
                kr = raw["korrel8r"]
                cfg.korrel8r = Korrel8rConfig(
                    endpoint=os.environ.get("KORREL8R_URL")
                    or kr.get("endpoint", cfg.korrel8r.endpoint),
                    k8s_proxy_path=kr.get(
                        "k8s_proxy_path", cfg.korrel8r.k8s_proxy_path
                    ),
                    default_object_limit=int(
                        kr.get(
                            "default_object_limit", cfg.korrel8r.default_object_limit
                        )
                    ),
                    since_minutes=int(
                        kr.get("since_minutes", cfg.korrel8r.since_minutes)
                    ),
                    timeout_seconds=int(
                        kr.get("timeout_seconds", cfg.korrel8r.timeout_seconds)
                    ),
                )

            if "prometheus" in raw:
                pr = raw["prometheus"]
                cfg.prometheus = PrometheusConfig(
                    endpoint=pr.get("endpoint", cfg.prometheus.endpoint),
                    k8s_proxy_path=pr.get(
                        "k8s_proxy_path", cfg.prometheus.k8s_proxy_path
                    ),
                    alert_wait_seconds=int(
                        pr.get("alert_wait_seconds", cfg.prometheus.alert_wait_seconds)
                    ),
                )

            if "workload" in raw:
                wl = raw["workload"]
                cfg.workload = WorkloadConfig(
                    enabled=bool(wl.get("enabled", cfg.workload.enabled)),
                    rate=int(wl.get("rate", cfg.workload.rate)),
                    connections=int(wl.get("connections", cfg.workload.connections)),
                    threads=int(wl.get("threads", cfg.workload.threads)),
                    duration_seconds=int(
                        wl.get("duration_seconds", cfg.workload.duration_seconds)
                    ),
                    target_url=wl.get("target_url", cfg.workload.target_url),
                    lua_script_local_dir=wl.get(
                        "lua_script_local_dir", cfg.workload.lua_script_local_dir
                    ),
                    lua_script_pod_path=wl.get(
                        "lua_script_pod_path", cfg.workload.lua_script_pod_path
                    ),
                )

            if "kubernetes" in raw:
                k8 = raw["kubernetes"]
                cfg.kubernetes = KubernetesConfig(
                    context=k8.get("context", cfg.kubernetes.context),
                    app_namespace=k8.get("app_namespace", cfg.kubernetes.app_namespace),
                    observability_namespace=k8.get(
                        "observability_namespace",
                        cfg.kubernetes.observability_namespace,
                    ),
                    loadgen_namespace=k8.get(
                        "loadgen_namespace", cfg.kubernetes.loadgen_namespace
                    ),
                    loadgen_pod=k8.get("loadgen_pod", cfg.kubernetes.loadgen_pod),
                )

        return cfg
