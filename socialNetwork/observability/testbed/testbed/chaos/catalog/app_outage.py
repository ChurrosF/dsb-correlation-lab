"""Cenário: Bloqueio de tráfego de aplicação via krknctl (application-outages)."""

from __future__ import annotations

import time
from typing import Dict

from ..base_scenario import BaseScenario, GroundTruth
from ..krkn_runner import KrknRunner, run_kubectl


class ApplicationOutageScenario(BaseScenario):
    """
    Injeta indisponibilidade de rede (Ingress/Egress block) usando krknctl `application-outages`.
    """

    name = "app_outage"
    description = (
        "Bloqueio de tráfego Ingress/Egress via krknctl application-outages"
    )

    def __init__(
        self,
        target_service: str = "user-service",
        namespace: str = "default",
        duration: int = 180,
    ):
        super().__init__(target_service=target_service, namespace=namespace)
        self.duration = duration
        self.runner = KrknRunner()

    def get_ground_truth(self) -> GroundTruth:
        return GroundTruth(
            scenario_name=self.name,
            target_service=self.target_service,
            namespace=self.namespace,
            fault_category="NETWORK_OUTAGE",
            fault_keywords=[
                self.target_service,
                "networkpolicy",
                "timeout",
                "connection",
                "outage",
                "ingress",
                "egress",
                "netflow",
            ],
            expected_remediation_actions=[
                "delete_networkpolicy",
                "rollout_restart",
            ],
            expected_evidence_domains=["k8s", "trace", "netflow", "log"],
            description=(
                f"Bloqueio de tráfego de rede no serviço {self.target_service} "
                f"no namespace {self.namespace} via krknctl application-outages."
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
            "--pod-selector": f"{{service: {self.target_service}}}",
            "--duration": str(self.duration),
            "--block": "[Ingress, Egress]",
        }
        krkn_res = self.runner.run_scenario(
            "application-outages",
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
        np_res = run_kubectl(
            ["-n", self.namespace, "get", "networkpolicy", "-o", "name"]
        )
        if np_res.returncode == 0 and "krkn" in np_res.stdout.lower():
            return False
        return True

    def teardown(self, dry_run: bool = False) -> None:
        self.runner.stop_active_processes()
        if not self.active:
            return
        # Remove qualquer NetworkPolicy residual criada pelo krkn
        np_res = run_kubectl(
            ["-n", self.namespace, "get", "networkpolicy", "-o", "name"],
            dry_run=dry_run,
        )
        if np_res.returncode == 0 and not dry_run:
            for line in np_res.stdout.splitlines():
                line = line.strip()
                if line and "krkn" in line.lower():
                    run_kubectl(["-n", self.namespace, "delete", line])
        self.active = False

