"""Cenário: Injeção de falha de Container via krknctl (container-scenarios)."""

from __future__ import annotations

import time
from typing import Dict

from ..base_scenario import BaseScenario, GroundTruth
from ..krkn_runner import KrknRunner, run_kubectl


class ContainerKillScenario(BaseScenario):
    """
    Injeta falha em container usando krknctl `container-scenarios` (SINAL KILL/9).
    """

    name = "container_kill"
    description = (
        "Morte de processo de container (SIGKILL) via krknctl container-scenarios"
    )

    def __init__(
        self,
        target_service: str = "user-service",
        namespace: str = "default",
        container_name: str = "user-service",
        expected_recovery_time: int = 120,
    ):
        super().__init__(target_service=target_service, namespace=namespace)
        self.container_name = container_name
        self.expected_recovery_time = expected_recovery_time
        self.runner = KrknRunner()

    def get_ground_truth(self) -> GroundTruth:
        return GroundTruth(
            scenario_name=self.name,
            target_service=self.target_service,
            namespace=self.namespace,
            fault_category="CONTAINER_KILL",
            fault_keywords=[
                self.target_service,
                self.container_name,
                "sigkill",
                "killed",
                "exit code 137",
                "restarts",
                "container",
            ],
            expected_remediation_actions=[
                "rollout_restart",
                "pod_wait",
                "rollout_undo",
            ],
            expected_evidence_domains=["k8s", "log", "metric", "trace"],
            description=(
                f"Container {self.container_name} do serviço {self.target_service} "
                "foi finalizado abruptamente via sinal 9 (krknctl container-scenarios)."
            ),
        )

    def pre_check(self, dry_run: bool = False) -> bool:
        res = run_kubectl(
            [
                "-n",
                self.namespace,
                "rollout",
                "status",
                f"deployment/{self.target_service}",
                "--timeout=60s",
            ],
            dry_run=dry_run,
        )
        return res.returncode == 0

    def inject(self, dry_run: bool = False) -> Dict[str, object]:
        self.injected_at = time.time()
        self.active = True

        krkn_flags = {
            "--namespace": self.namespace,
            "--label-selector": f"service={self.target_service}",
            "--container-name": self.container_name,
            "--disruption-count": "1",
            "--action": "9",
            "--expected-recovery-time": str(self.expected_recovery_time),
        }
        krkn_res = self.runner.run_scenario(
            "container-scenarios",
            krkn_flags,
            background=True,
            dry_run=dry_run,
        )
        return {
            "scenario": self.name,
            "target_service": self.target_service,
            "krkn_command": " ".join(krkn_res.command),
            "krkn_pid": krkn_res.pid,
            "injected_at": self.injected_at,
        }

    def verify_recovery(self, dry_run: bool = False) -> bool:
        if dry_run:
            return True
        res = run_kubectl(
            [
                "-n",
                self.namespace,
                "rollout",
                "status",
                f"deployment/{self.target_service}",
                "--timeout=45s",
            ]
        )
        return res.returncode == 0

    def teardown(self, dry_run: bool = False) -> None:
        self.runner.stop_active_processes()
        self.active = False

