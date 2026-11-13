"""Controle de execução do wrk2 no pod loadgen."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional

from ..chaos.krkn_runner import run_kubectl
from ..config import KubernetesConfig, WorkloadConfig


class WrkManager:
    """Inicia, monitora e encerra o wrk2 dentro do pod loadgen."""

    PID_FILE = "/tmp/testbed-wrk-load.pid"
    LOG_FILE = "/tmp/testbed-wrk-load.log"

    def __init__(self, wl_config: WorkloadConfig, k8s_config: KubernetesConfig):
        self.wl_config = wl_config
        self.k8s_config = k8s_config
        self.active: bool = False

    def ensure_scripts_copied(self, dry_run: bool = False) -> bool:
        if dry_run:
            return True
        ns = self.k8s_config.loadgen_namespace
        pod = self.k8s_config.loadgen_pod

        check = run_kubectl(
            ["-n", ns, "exec", pod, "--", "test", "-f", self.wl_config.lua_script_pod_path]
        )
        if check.returncode == 0:
            return True

        local_dir = (
            Path(__file__).resolve().parent.parent.parent
            / self.wl_config.lua_script_local_dir
        ).resolve()
        if not local_dir.exists():
            # Fallback para estrutura padrão DeathStarBench/socialNetwork/wrk2/scripts/social-network
            local_dir = (
                Path(__file__).resolve().parents[3]
                / "wrk2"
                / "scripts"
                / "social-network"
            )
        if local_dir.exists():
            cp_res = run_kubectl(
                ["-n", ns, "cp", f"{local_dir}/.", f"{pod}:/tmp/social-network/"]
            )
            return cp_res.returncode == 0
        return False

    def start(
        self,
        rate: Optional[int] = None,
        duration: Optional[int] = None,
        dry_run: bool = False,
    ) -> Dict[str, object]:
        r = rate if rate is not None else self.wl_config.rate
        d = duration if duration is not None else self.wl_config.duration_seconds
        t = self.wl_config.threads
        c = self.wl_config.connections
        url = self.wl_config.target_url
        script = self.wl_config.lua_script_pod_path
        ns = self.k8s_config.loadgen_namespace
        pod = self.k8s_config.loadgen_pod

        if dry_run:
            self.active = True
            return {
                "started": True,
                "dry_run": True,
                "rate": r,
                "duration": d,
                "command": f"wrk -t{t} -c{c} -d{d}s -R{r} -s {script} {url}",
            }

        self.ensure_scripts_copied(dry_run=False)
        self.stop(dry_run=False)

        shell_cmd = (
            f"rm -f {self.PID_FILE}; "
            f"nohup wrk -t{t} -c{c} -d{d}s -R{r} -s {script} {url} "
            f">{self.LOG_FILE} 2>&1 & "
            f"echo $! >{self.PID_FILE}"
        )
        res = run_kubectl(["-n", ns, "exec", pod, "--", "sh", "-c", shell_cmd])
        self.active = res.returncode == 0
        return {
            "started": self.active,
            "rate": r,
            "duration": d,
            "returncode": res.returncode,
            "stderr": res.stderr.strip(),
        }

    def get_recent_logs(self, lines: int = 10, dry_run: bool = False) -> str:
        if dry_run:
            return "[DRY-RUN] Running 10m test @ http://nginx-thrift.default.svc.cluster.local:8080"
        ns = self.k8s_config.loadgen_namespace
        pod = self.k8s_config.loadgen_pod
        res = run_kubectl(
            ["-n", ns, "exec", pod, "--", "sh", "-c", f"tail -n {lines} {self.LOG_FILE} 2>/dev/null || true"]
        )
        return res.stdout.strip()

    def stop(self, dry_run: bool = False) -> None:
        if dry_run:
            self.active = False
            return
        ns = self.k8s_config.loadgen_namespace
        pod = self.k8s_config.loadgen_pod
        cleanup_cmd = (
            f"if [ -f {self.PID_FILE} ]; then "
            f'kill "$(cat {self.PID_FILE})" 2>/dev/null || true; '
            f"rm -f {self.PID_FILE}; "
            f"fi; "
            f'pkill -f "[w]rk.*mixed-workload" 2>/dev/null || true'
        )
        run_kubectl(["-n", ns, "exec", pod, "--", "sh", "-c", cleanup_cmd])
        self.active = False
