"""Executor e monitor de comandos do krknctl e utilitários Kubernetes."""

from __future__ import annotations

import shutil
import subprocess
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class KrknExecutionResult:
    command: List[str]
    started_at: float
    pid: Optional[int] = None
    returncode: Optional[int] = None
    stdout: str = ""
    stderr: str = ""
    dry_run: bool = False
    extra_metadata: Dict[str, object] = field(default_factory=dict)


class KrknRunner:
    """Wrapper para execução controlada de cenários via krknctl."""

    def __init__(self, binary_path: str = "krknctl"):
        self.binary_path = shutil.which(binary_path) or "/usr/local/bin/krknctl"
        self._active_processes: List[subprocess.Popen] = []

    def is_available(self) -> bool:
        return shutil.which(self.binary_path) is not None

    def build_command(
        self, scenario_type: str, flags: Dict[str, str]
    ) -> List[str]:
        cmd = [self.binary_path, "run", scenario_type]
        for key, value in flags.items():
            flag_name = key if key.startswith("--") else f"--{key}"
            cmd.extend([flag_name, str(value)])
        return cmd

    def run_scenario(
        self,
        scenario_type: str,
        flags: Dict[str, str],
        background: bool = True,
        timeout: int = 120,
        dry_run: bool = False,
    ) -> KrknExecutionResult:
        cmd = self.build_command(scenario_type, flags)
        started_at = time.time()

        if dry_run:
            return KrknExecutionResult(
                command=cmd,
                started_at=started_at,
                returncode=0,
                stdout=f"[DRY-RUN] {' '.join(cmd)}",
                dry_run=True,
            )

        if background:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            self._active_processes.append(proc)
            return KrknExecutionResult(
                command=cmd,
                started_at=started_at,
                pid=proc.pid,
            )

        try:
            completed = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            return KrknExecutionResult(
                command=cmd,
                started_at=started_at,
                returncode=completed.returncode,
                stdout=completed.stdout,
                stderr=completed.stderr,
            )
        except subprocess.TimeoutExpired as exc:
            return KrknExecutionResult(
                command=cmd,
                started_at=started_at,
                returncode=-1,
                stdout=exc.stdout or "",
                stderr=f"Timeout expired ({timeout}s): {exc.stderr or ''}",
            )

    def stop_active_processes(self) -> None:
        for proc in self._active_processes:
            if proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=5)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
        self._active_processes.clear()


def run_kubectl(
    args: List[str], timeout: int = 60, dry_run: bool = False
) -> subprocess.CompletedProcess:
    cmd = ["kubectl"] + args
    if dry_run:
        return subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout=f"[DRY-RUN] {' '.join(cmd)}", stderr=""
        )
    return subprocess.run(
        cmd, capture_output=True, text=True, timeout=timeout, check=False
    )
