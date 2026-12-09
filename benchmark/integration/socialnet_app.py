"""Adapter do aplicativo SocialNetwork apontando para o Helm chart customizado local."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional

from ..config import AIOpsLabConfig, REPO_ROOT
from ..korrel8r.client import run_kubectl

DEFAULT_AIOPSLAB_CONFIG_YML = """# Gerado automaticamente pelo benchmark SocialNetwork + Korrel8r
# `localhost` usa o contexto ativo do kubeconfig (ex: kind-social-network) e executa kubectl localmente.
k8s_host: localhost
k8s_user: local
ssh_key_path: ~/.ssh/id_rsa
data_dir: data
qualitative_eval: false
print_session: false
"""


def ensure_aiopslab_config() -> Optional[Path]:
    """
    Garante que `<site-packages>/aiopslab/config.yml` exista ANTES de importar
    `aiopslab.paths` / `aiopslab.orchestrator`, evitando `FileNotFoundError`.
    """
    try:
        import importlib.util

        spec = importlib.util.find_spec("aiopslab")
        if spec is None or not spec.origin:
            return None
        pkg_root = Path(spec.origin).resolve().parent
        cfg_path = pkg_root / "config.yml"
        if not cfg_path.exists():
            cfg_path.write_text(DEFAULT_AIOPSLAB_CONFIG_YML, encoding="utf-8")
        return cfg_path
    except Exception:
        return None


class LocalSocialNetworkApp:
    """
    Representa o deployment do DeathStarBench Social Network gerenciado via Helm
    no namespace padrão do AIOpsLab (`test-social-network`), usando o chart local
    customizado (`setHostname: false`, `samplerType: const`, traces -> OTel Collector).
    Implementa os métodos esperados pelas Tasks e Orchestrator do AIOpsLab
    (`get_app_json`, `get_app_summary`, `deploy`, `delete`, `cleanup`).
    """

    def __init__(self, config: AIOpsLabConfig, repo_root: Path = REPO_ROOT):
        self.config = config
        self.repo_root = repo_root
        self.name = "Social Network"
        self.namespace = config.app_namespace
        self.release_name = config.release_name
        self.chart_path = str(config.resolved_chart_path(repo_root))
        self.frontend_service = "nginx-thrift"
        self.frontend_port = 8080
        self.helm_deploy = True
        self.helm_configs: Dict[str, Any] = {
            "release_name": self.release_name,
            "chart_path": self.chart_path,
            "namespace": self.namespace,
        }
        self.description = (
            "DeathStarBench Social Network deployed in Kubernetes "
            f"(namespace '{self.namespace}') with full-sampling OTel/Tempo, "
            "Loki/Alloy logs, Prometheus metrics, Netflow and Korrel8r correlation."
        )
        self.supported_operations = [
            "Create text post",
            "Read post and user/home timelines",
            "Register/Login users and manage follow graph",
        ]

    def get_app_json(self) -> Dict[str, Any]:
        return {
            "Name": self.name,
            "Namespace": self.namespace,
            "Desc": self.description,
            "Supported Operations": list(self.supported_operations),
            "Helm Config": dict(self.helm_configs),
        }

    def get_app_summary(self) -> str:
        """Retorna resumo textual exigido por DetectionTask / LocalizationTask / MitigationTask."""
        ops = "\n".join(f"  - {op}" for op in self.supported_operations)
        return (
            f"Service Name: {self.name}\n"
            f"Namespace: {self.namespace}\n"
            f"Description: {self.description}\n"
            f"Supported Operations:\n{ops}"
        )

    def is_deployed(self, dry_run: bool = False) -> bool:
        if dry_run:
            return True
        res = run_kubectl(
            ["-n", self.namespace, "get", "deployment", "user-service", "-o", "name"]
        )
        return res.returncode == 0 and "user-service" in res.stdout

    def deploy(self, dry_run: bool = False, force_reinstall: bool = False) -> bool:
        """
        Garante o SocialNetwork instalado via Helm no namespace configurado.
        Se já estiver rodando (e `force_reinstall=False`), reaproveita o deployment
        para evitar reinstalar todos os ~25 pods a cada rodada da matriz.
        """
        if dry_run:
            return True
        if not force_reinstall and self.is_deployed(dry_run=False):
            return True

        cmd = [
            "helm",
            "upgrade",
            "--install",
            self.release_name,
            self.chart_path,
            "--namespace",
            self.namespace,
            "--create-namespace",
            "--wait",
            "--timeout",
            "5m",
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(
                f"Falha ao instalar SocialNetwork via Helm ({' '.join(cmd)}): "
                f"{proc.stderr.strip() or proc.stdout.strip()}"
            )
        return True

    def ensure_ready(
        self, target_service: str = "user-service", dry_run: bool = False
    ) -> bool:
        if dry_run:
            return True
        if not self.is_deployed(dry_run=False):
            self.deploy(dry_run=False)
        res = run_kubectl(
            [
                "-n",
                self.namespace,
                "rollout",
                "status",
                f"deployment/{target_service}",
                "--timeout=180s",
            ],
            timeout=190,
        )
        return res.returncode == 0

    def delete(self) -> None:
        """No-op intencional: evita derrubar todos os pods antes de cada rodada da matriz."""
        return None

    def cleanup(self) -> None:
        """No-op intencional: a falha é revertida em `recover_fault()`, preservando o deploy."""
        return None

    def cleanup_helm(self, dry_run: bool = False) -> None:
        """Desinstala explicitamente o release Helm do SocialNetwork."""
        if dry_run:
            return
        subprocess.run(
            ["helm", "uninstall", self.release_name, "--namespace", self.namespace],
            capture_output=True,
            text=True,
            check=False,
        )


def configure_aiopslab_social_network(
    config: AIOpsLabConfig,
    repo_root: Path = REPO_ROOT,
) -> Optional[Path]:
    """
    Garante `aiopslab/config.yml` e atualiza `service/metadata/social-network.json`
    do pacote `aiopslab` para apontar ao chart local customizado.
    """
    ensure_aiopslab_config()
    chart_path = config.resolved_chart_path(repo_root)
    try:
        import importlib.util

        spec = importlib.util.find_spec("aiopslab")
        if spec is None or not spec.origin:
            return chart_path
        pkg_root = Path(spec.origin).resolve().parent
        # Cria symlink <site-packages>/aiopslab-applications/socialNetwork -> <repo>/socialNetwork
        # para que problemas nativos do AIOpsLab encontrem helm-chart, wrk2/scripts/*.lua e datasets.
        apps_dir = pkg_root.parent / "aiopslab-applications"
        apps_dir.mkdir(parents=True, exist_ok=True)
        sn_link = apps_dir / "socialNetwork"
        sn_target = (repo_root / "socialNetwork").resolve()
        if sn_target.is_dir() and not sn_link.exists():
            if sn_link.is_symlink():
                sn_link.unlink()
            sn_link.symlink_to(sn_target)

        meta_path = pkg_root / "service" / "metadata" / "social-network.json"
        if meta_path.is_file():
            data = json.loads(meta_path.read_text(encoding="utf-8"))
            data["Namespace"] = config.app_namespace
            helm_cfg = data.setdefault("Helm Config", {})
            helm_cfg["release_name"] = config.release_name
            helm_cfg["chart_path"] = str(chart_path)
            helm_cfg["namespace"] = config.app_namespace
            helm_cfg["remote_chart"] = True  # Evita prefixar TARGET_MICROSERVICES sobre o caminho absoluto
            meta_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
            return meta_path
    except Exception:
        pass
    return chart_path
