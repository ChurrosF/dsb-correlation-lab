"""Configuração central do benchmark SocialNetwork + Korrel8r + AIOpsLab."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional, Tuple

try:
    import yaml
except ImportError:
    yaml = None  # type: ignore

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv_if_present() -> None:
    """Carrega variáveis de arquivos .env locais sem sobrescrever variáveis já definidas."""
    candidates = [
        REPO_ROOT / ".env",
        Path.cwd() / ".env",
    ]
    seen: set[Path] = set()
    for env_path in candidates:
        resolved = env_path.resolve()
        if resolved in seen or not resolved.is_file():
            continue
        seen.add(resolved)
        for line in resolved.read_text(encoding="utf-8").splitlines():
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
    "deepseek/deepseek-v4.1-flash": (0.195, 0.66),
    "meta-llama/llama-3.3-70b-instruct": (0.12, 0.30),
    "openai/gpt-4o-mini": (0.15, 0.60),
    "nvidia/llama-3.3-nemotron-super-49b-v1": (0.13, 0.40),
    "nvidia/nemotron-3.5-lightning": (0.10, 0.30),
    "nvidia/nemotron-3.5-lightning:free": (0.00, 0.00),
    "nvidia/nemotron-3.5-super-vl": (0.15, 0.50),
}

VALID_EXPLORATION_MODES: Tuple[str, ...] = ("neighbours", "goals", "both")

OFAT_DEFAULT_MODELS: Tuple[str, ...] = (
    "nvidia/nemotron-3.5-super-vl",
    "deepseek/deepseek-v4.1-flash",
)
OFAT_DEFAULT_SCENARIOS: Tuple[str, ...] = (
    "tls_required",
    "wrong_target_port",
    "missing_node",
    "network_delay",
    "missing_configmap_key",
)
OFAT_DEFAULT_TASKS: Tuple[str, ...] = ("localization", "analysis", "mitigation")
OFAT_DEFAULT_WINDOWS: Tuple[int, ...] = (60, 300, 900, 1800)
OFAT_DEFAULT_LIMITS: Tuple[int, ...] = (5, 10, 25, 50, 100)
OFAT_DEFAULT_DEPTHS: Tuple[int, ...] = (1, 3, 5)
OFAT_DEFAULT_EXPLORATIONS: Tuple[str, ...] = ("neighbours", "goals", "both")
OFAT_BASELINE_WINDOW: int = 300
OFAT_BASELINE_LIMIT: int = 25
OFAT_BASELINE_DEPTH: int = 3
OFAT_BASELINE_EXPLORATION: str = "both"
OFAT_DEFAULT_REPETITIONS: int = 3


@dataclass
class OpenRouterConfig:
    base_url: str = "https://openrouter.ai/api/v1"
    default_model: str = "nvidia/nemotron-3.5-lightning"
    site_url: str = "https://github.com/delimitrou/DeathStarBench"
    app_name: str = "Korrel8r-AIOpsLab-Benchmark"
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
class LimitsConfig:
    max_steps: int = 15
    max_korrel8r_queries: int = 10
    max_remediation_retries: int = 2
    session_timeout_seconds: int = 240


@dataclass
class Korrel8rConfig:
    endpoint: str = "http://localhost:9080"
    k8s_proxy_path: str = (
        "/api/v1/namespaces/observability/services/http:korrel8r:8080/proxy/api/v1alpha1"
    )
    default_object_limit: int = 25
    window_seconds: int = 300
    since_minutes: int = 5
    default_depth: int = 3
    default_exploration_mode: str = "both"  # "neighbours" | "goals" | "both"
    timeout_seconds: int = 30


@dataclass
class AIOpsLabConfig:
    context: str = "kind-social-network"
    app_namespace: str = "test-social-network"
    release_name: str = "social-network"
    helm_chart_path: str = "socialNetwork/helm-chart/socialnetwork"
    observability_namespace: str = "observability"
    agent_mode: str = "korrel8r"  # "korrel8r" | "baseline"
    korrel8r_only: bool = False  # True => desabilita exec_shell e expõe todas as ações do Korrel8r
    default_problem: str = "social_net_pod_crashloop-mitigation-1"
    stabilization_seconds: int = 10

    def resolved_chart_path(self, repo_root: Path = REPO_ROOT) -> Path:
        p = Path(self.helm_chart_path)
        return p if p.is_absolute() else (repo_root / p).resolve()


@dataclass
class BenchmarkConfig:
    openrouter: OpenRouterConfig = field(default_factory=OpenRouterConfig)
    limits: LimitsConfig = field(default_factory=LimitsConfig)
    korrel8r: Korrel8rConfig = field(default_factory=Korrel8rConfig)
    aiopslab: AIOpsLabConfig = field(default_factory=AIOpsLabConfig)
    results_dir: Path = field(default_factory=lambda: REPO_ROOT / "results")
    repo_root: Path = field(default_factory=lambda: REPO_ROOT)

    @classmethod
    def load(cls, config_path: Optional[Path] = None) -> "BenchmarkConfig":
        if config_path is None:
            config_path = REPO_ROOT / "config.yaml"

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

            if "limits" in raw:
                lm = raw["limits"]
                cfg.limits = LimitsConfig(
                    max_steps=int(lm.get("max_steps", cfg.limits.max_steps)),
                    max_korrel8r_queries=int(
                        lm.get(
                            "max_korrel8r_queries",
                            cfg.limits.max_korrel8r_queries,
                        )
                    ),
                    max_remediation_retries=int(
                        lm.get(
                            "max_remediation_retries",
                            cfg.limits.max_remediation_retries,
                        )
                    ),
                    session_timeout_seconds=int(
                        lm.get(
                            "session_timeout_seconds",
                            cfg.limits.session_timeout_seconds,
                        )
                    ),
                )

            if "korrel8r" in raw:
                kr = raw["korrel8r"]
                since_min = int(kr.get("since_minutes", cfg.korrel8r.since_minutes))
                win_sec = (
                    int(kr["window_seconds"])
                    if "window_seconds" in kr and kr["window_seconds"] is not None
                    else since_min * 60
                )
                exp_mode = str(
                    kr.get("default_exploration_mode", cfg.korrel8r.default_exploration_mode)
                ).strip().lower()
                if exp_mode not in VALID_EXPLORATION_MODES:
                    exp_mode = cfg.korrel8r.default_exploration_mode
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
                    window_seconds=win_sec,
                    since_minutes=since_min,
                    default_depth=int(
                        kr.get("default_depth", cfg.korrel8r.default_depth)
                    ),
                    default_exploration_mode=exp_mode,
                    timeout_seconds=int(
                        kr.get("timeout_seconds", cfg.korrel8r.timeout_seconds)
                    ),
                )

            if "aiopslab" in raw:
                al = raw["aiopslab"]
                cfg.aiopslab = AIOpsLabConfig(
                    context=al.get("context", cfg.aiopslab.context),
                    app_namespace=al.get(
                        "app_namespace", cfg.aiopslab.app_namespace
                    ),
                    release_name=al.get("release_name", cfg.aiopslab.release_name),
                    helm_chart_path=al.get(
                        "helm_chart_path", cfg.aiopslab.helm_chart_path
                    ),
                    observability_namespace=al.get(
                        "observability_namespace",
                        cfg.aiopslab.observability_namespace,
                    ),
                    agent_mode=al.get("agent_mode", cfg.aiopslab.agent_mode),
                    korrel8r_only=bool(
                        al.get("korrel8r_only", cfg.aiopslab.korrel8r_only)
                    ),
                    default_problem=al.get(
                        "default_problem", cfg.aiopslab.default_problem
                    ),
                    stabilization_seconds=int(
                        al.get(
                            "stabilization_seconds",
                            cfg.aiopslab.stabilization_seconds,
                        )
                    ),
                )

            if "results_dir" in raw:
                rd = Path(raw["results_dir"])
                cfg.results_dir = rd if rd.is_absolute() else (REPO_ROOT / rd).resolve()

        return cfg
