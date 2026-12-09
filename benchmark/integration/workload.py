"""Gerador leve de carga HTTP em background para o DeathStarBench Social Network."""

from __future__ import annotations

import random
import socket
import string
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from typing import Optional

from ..korrel8r.client import run_kubectl


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _random_alnum(length: int) -> str:
    chars = string.ascii_letters + string.digits
    return "".join(random.choice(chars) for _ in range(length))


class SocialNetWorkloadRunner:
    """
    Envia requisições contínuas `POST /wrk2-api/post/compose` com texto,
    menções (`@username_X`) e URLs (`http://...`) para exercitar simultaneamente
    `text-service`, `user-mention-service`, `url-shorten-service` (+ MongoDB) e
    `user-service`, mantendo logs, traces, métricas e netflow ativos durante a sessão.
    """

    def __init__(
        self,
        namespace: str = "test-social-network",
        frontend_service: str = "nginx-thrift",
        frontend_port: int = 8080,
        interval_seconds: float = 0.5,
        request_timeout: float = 4.0,
    ):
        self.namespace = namespace
        self.frontend_service = frontend_service
        self.frontend_port = frontend_port
        self.interval_seconds = max(0.1, float(interval_seconds))
        self.request_timeout = float(request_timeout)

        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._pf_proc: Optional[subprocess.Popen[str]] = None
        self._base_url: Optional[str] = None
        self.requests_sent: int = 0
        self.requests_failed: int = 0

    def _resolve_endpoint(self) -> Optional[str]:
        # 1. Tenta ClusterIP direto (funciona quando executando dentro da rede do cluster)
        res = run_kubectl(
            [
                "-n",
                self.namespace,
                "get",
                "svc",
                self.frontend_service,
                "-o",
                "jsonpath={.spec.clusterIP}",
            ],
            timeout=10,
        )
        cluster_ip = res.stdout.strip() if res.returncode == 0 else ""
        if cluster_ip and cluster_ip != "None":
            try:
                with socket.create_connection((cluster_ip, self.frontend_port), timeout=1.0):
                    return f"http://{cluster_ip}:{self.frontend_port}"
            except OSError:
                pass

        # 2. Fallback para port-forward local (padrão no Kind no host)
        local_port = _find_free_port()
        cmd = [
            "kubectl",
            "-n",
            self.namespace,
            "port-forward",
            f"svc/{self.frontend_service}",
            f"{local_port}:{self.frontend_port}",
        ]
        try:
            self._pf_proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
            )
        except Exception:
            self._pf_proc = None
            return None

        deadline = time.time() + 8.0
        while time.time() < deadline:
            if self._pf_proc.poll() is not None:
                return None
            try:
                with socket.create_connection(("127.0.0.1", local_port), timeout=0.5):
                    return f"http://127.0.0.1:{local_port}"
            except OSError:
                time.sleep(0.2)
        return None

    def _send_compose_post(self, base_url: str) -> None:
        user_idx = random.randint(0, 961)
        mention_idx = (user_idx + random.randint(1, 50)) % 962
        text = (
            f"Benchmark post {_random_alnum(24)} "
            f"@username_{mention_idx} "
            f"http://example.com/{_random_alnum(16)}"
        )
        payload = urllib.parse.urlencode(
            {
                "username": f"username_{user_idx}",
                "user_id": str(user_idx),
                "text": text,
                "media_ids": "[]",
                "media_types": "[]",
                "post_type": "0",
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{base_url}/wrk2-api/post/compose",
            data=payload,
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        self.requests_sent += 1
        try:
            with urllib.request.urlopen(req, timeout=self.request_timeout) as resp:
                resp.read()
        except Exception:
            self.requests_failed += 1

    def _worker_loop(self) -> None:
        if not self._base_url:
            return
        while not self._stop_event.is_set():
            self._send_compose_post(self._base_url)
            self._stop_event.wait(self.interval_seconds)

    def start(self, warmup_requests: int = 3) -> bool:
        """Inicia envio contínuo em background e dispara um pequeno aquecimento inicial."""
        if self._thread is not None and self._thread.is_alive():
            return True
        self._stop_event.clear()
        self._base_url = self._resolve_endpoint()
        if not self._base_url:
            return False
        for _ in range(max(0, warmup_requests)):
            if self._stop_event.is_set():
                break
            self._send_compose_post(self._base_url)
        self._thread = threading.Thread(
            target=self._worker_loop,
            name=f"socialnet-workload-{self.namespace}",
            daemon=True,
        )
        self._thread.start()
        return True

    def stop(self) -> None:
        """Encerra thread e eventual `kubectl port-forward` sem deixar processos órfãos."""
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None
        if self._pf_proc is not None:
            try:
                self._pf_proc.terminate()
                self._pf_proc.wait(timeout=3.0)
            except Exception:
                try:
                    self._pf_proc.kill()
                except Exception:
                    pass
            self._pf_proc = None
