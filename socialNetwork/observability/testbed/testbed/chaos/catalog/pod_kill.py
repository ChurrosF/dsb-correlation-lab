"""Cenário: Injeção de falha de Pod via krknctl (pod-scenarios) e CrashLoop."""

from __future__ import annotations

import json
import time
from typing import Dict, Optional

from ..base_scenario import BaseScenario, GroundTruth
from ..krkn_runner import KrknRunner, run_kubectl


class PodKillScenario(BaseScenario):
    """
    Injeta falha de Pod usando krknctl `pod-scenarios`.
    Quando `persistent_crash=True` (padrão para testes de remediação ativa),
    combina o disparo do krknctl com um patch de falha no comando do Deployment
    para que o pod fique em CrashLoopBackOff até que o agente execute a remediação
    (ex: rollout_undo ou patch_deployment).
    """

    name = "pod_kill"
    description = (
        "Disrupção de Pod via krknctl (pod-scenarios) + CrashLoop para diagnóstico e remediação"
    )

    def __init__(
        self,
        target_service: str = "user-service",
        namespace: str = "default",
        persistent_crash: bool = True,
        kill_timeout: int = 60,
        expected_recovery_time: int = 120,
    ):
        super().__init__(target_service=target_service, namespace=namespace)
        self.persistent_crash = persistent_crash
        self.kill_timeout = kill_timeout
        self.expected_recovery_time = expected_recovery_time
        self.runner = KrknRunner()
        self.revision_before: Optional[str] = None

    def get_ground_truth(self) -> GroundTruth:
        return GroundTruth(
            scenario_name=self.name,
            target_service=self.target_service,
            namespace=self.namespace,
            fault_category="POD_CRASHLOOP" if self.persistent_crash else "POD_TERMINATION",
            fault_keywords=[
                self.target_service,
                "crashloop",
                "crashloopbackoff",
                "exit 1",
                "fault-injection",
                "podnotready",
                "podcrashlooping",
                "terminated",
                "killed",
            ],
            expected_remediation_actions=[
                "rollout_undo",
                "patch_deployment",
                "rollout_restart",
            ],
            expected_evidence_domains=["k8s", "log", "alert"],
            description=(
                f"Pod do serviço {self.target_service} no namespace {self.namespace} "
                "sofreu disrupção via krknctl pod-scenarios e entrou em falha (CrashLoopBackOff)."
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
        rev = run_kubectl(
            [
                "-n",
                self.namespace,
                "get",
                "deployment",
                self.target_service,
                "-o",
                "jsonpath={.metadata.annotations.deployment\\.kubernetes\\.io/revision}",
            ],
            dry_run=dry_run,
        )
        if rev.returncode == 0 and rev.stdout.strip() and not dry_run:
            self.revision_before = rev.stdout.strip()
        return res.returncode == 0

    def inject(self, dry_run: bool = False) -> Dict[str, object]:
        self.injected_at = time.time()
        self.active = True

        krkn_flags = {
            "--namespace": self.namespace,
            "--pod-label": f"service={self.target_service}",
            "--disruption-count": "1",
            "--execution": "serial",
            "--kill-timeout": str(self.kill_timeout),
            "--expected-recovery-time": str(self.expected_recovery_time),
        }
        krkn_res = self.runner.run_scenario(
            "pod-scenarios",
            krkn_flags,
            background=True,
            dry_run=dry_run,
        )

        patch_applied = False
        if self.persistent_crash:
            patch_payload = json.dumps(
                [
                    {
                        "op": "replace",
                        "path": "/spec/template/spec/containers/0/command",
                        "value": [
                            "sh",
                            "-c",
                            f"echo '[CRITICAL] {self.target_service} fault-injection crash'; sleep 5; exit 1",
                        ],
                    }
                ]
            )
            patch_res = run_kubectl(
                [
                    "-n",
                    self.namespace,
                    "patch",
                    "deployment",
                    self.target_service,
                    "--type=json",
                    f"-p={patch_payload}",
                ],
                dry_run=dry_run,
            )
            patch_applied = patch_res.returncode == 0

        return {
            "scenario": self.name,
            "target_service": self.target_service,
            "krkn_command": " ".join(krkn_res.command),
            "krkn_pid": krkn_res.pid,
            "persistent_crash_patched": patch_applied,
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
            ],
            timeout=50,
            dry_run=False,
        )
        if res.returncode != 0:
            return False

        # Verifica se os pods estão de fato Ready e sem container em waiting/CrashLoopBackOff
        pods_res = run_kubectl(
            [
                "-n",
                self.namespace,
                "get",
                "pods",
                "-l",
                f"service={self.target_service}",
                "-o",
                "json",
            ]
        )
        if pods_res.returncode != 0:
            return False
        try:
            data = json.loads(pods_res.stdout)
            items = data.get("items", [])
            if not items:
                return False
            for pod in items:
                statuses = pod.get("status", {}).get("containerStatuses", [])
                if not statuses or not all(s.get("ready") for s in statuses):
                    return False
            return True
        except Exception:
            return False

    def teardown(self, dry_run: bool = False) -> None:
        self.runner.stop_active_processes()
        if not self.active:
            return

        if self.persistent_crash:
            if self.revision_before:
                run_kubectl(
                    [
                        "-n",
                        self.namespace,
                        "rollout",
                        "undo",
                        f"deployment/{self.target_service}",
                        f"--to-revision={self.revision_before}",
                    ],
                    dry_run=dry_run,
                )
            else:
                run_kubectl(
                    [
                        "-n",
                        self.namespace,
                        "rollout",
                        "undo",
                        f"deployment/{self.target_service}",
                    ],
                    dry_run=dry_run,
                )

            if not dry_run and not self.verify_recovery():
                # Fallback: restaura o binário padrão caso user-service
                default_bin = (
                    "UserService"
                    if self.target_service == "user-service"
                    else self.target_service
                )
                patch_payload = json.dumps(
                    [
                        {
                            "op": "replace",
                            "path": "/spec/template/spec/containers/0/command",
                            "value": [default_bin],
                        }
                    ]
                )
                run_kubectl(
                    [
                        "-n",
                        self.namespace,
                        "patch",
                        "deployment",
                        self.target_service,
                        "--type=json",
                        f"-p={patch_payload}",
                    ]
                )
                run_kubectl(
                    [
                        "-n",
                        self.namespace,
                        "rollout",
                        "status",
                        f"deployment/{self.target_service}",
                        "--timeout=120s",
                    ],
                    timeout=130,
                )
        self.active = False

