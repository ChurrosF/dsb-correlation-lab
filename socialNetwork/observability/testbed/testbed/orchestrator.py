"""Orquestrador do ciclo completo de teste: Carga -> Caos (krknctl) -> Agente -> Avaliação -> Teardown."""

from __future__ import annotations

import json
import time
import urllib.request
from typing import Any, Callable, Dict, List, Optional

from .agent.agent_loop import AutonomousSREAgent
from .agent.budget_manager import BudgetManager
from .agent.openrouter_client import OpenRouterClient
from .chaos.catalog import get_scenario
from .chaos.krkn_runner import run_kubectl
from .config import TestbedConfig
from .evaluation.metrics import BenchmarkEvaluator, ExperimentEvaluation
from .evaluation.reporter import BenchmarkReporter
from .korrel8r.cli_wrapper import Korrel8rCLIWrapper
from .workload.wrk_manager import WrkManager


class TestOrchestrator:
    """Coordena a execução fim-a-fim de um experimento ou matriz de testes."""

    def __init__(self, config: Optional[TestbedConfig] = None):
        self.config = config or TestbedConfig.load()
        self.evaluator = BenchmarkEvaluator(self.config)
        self.reporter = BenchmarkReporter(self.config.results_dir)

    def fetch_firing_alerts(self, dry_run: bool = False) -> List[Dict[str, str]]:
        if dry_run:
            return [
                {
                    "alertname": "PodCrashLooping",
                    "pod": "user-service-7b9d4f8-x2k9p",
                    "namespace": "default",
                    "severity": "warning",
                },
                {
                    "alertname": "PodNotReady",
                    "pod": "user-service-7b9d4f8-x2k9p",
                    "namespace": "default",
                    "severity": "critical",
                },
            ]

        raw_data: Dict[str, Any] = {}
        prom_url = f"{self.config.prometheus.endpoint.rstrip('/')}/api/v1/alerts"
        try:
            with urllib.request.urlopen(prom_url, timeout=10) as resp:
                raw_data = json.loads(resp.read().decode("utf-8"))
        except Exception:
            proxy_path = f"{self.config.prometheus.k8s_proxy_path.rstrip('/')}/api/v1/alerts"
            res = run_kubectl(["get", "--raw", proxy_path], timeout=15)
            if res.returncode == 0 and res.stdout.strip():
                try:
                    raw_data = json.loads(res.stdout)
                except Exception:
                    raw_data = {}

        firing: List[Dict[str, str]] = []
        for alert in raw_data.get("data", {}).get("alerts", []):
            labels = alert.get("labels", {})
            if (
                alert.get("state") == "firing"
                and labels.get("namespace") == self.config.kubernetes.app_namespace
            ):
                firing.append(
                    {
                        "alertname": labels.get("alertname", "UnknownAlert"),
                        "pod": labels.get("pod", ""),
                        "container": labels.get("container", ""),
                        "namespace": labels.get("namespace", "default"),
                        "severity": labels.get("severity", "warning"),
                    }
                )
        return firing

    def wait_for_alerts(
        self, max_wait_seconds: int = 90, dry_run: bool = False
    ) -> List[Dict[str, str]]:
        if dry_run:
            return self.fetch_firing_alerts(dry_run=True)

        deadline = time.time() + max_wait_seconds
        while time.time() < deadline:
            alerts = self.fetch_firing_alerts(dry_run=False)
            if alerts:
                return alerts
            time.sleep(5)
        return []

    def run_single_experiment(
        self,
        scenario_name: str = "pod_kill",
        target_service: str = "user-service",
        model: Optional[str] = None,
        korrel8r_limit: Optional[int] = None,
        api_key: Optional[str] = None,
        enable_workload: Optional[bool] = None,
        alert_wait_seconds: Optional[int] = None,
        dry_run: bool = False,
        verbose: bool = True,
    ) -> ExperimentEvaluation:
        chosen_model = model or self.config.openrouter.default_model
        chosen_limit = (
            korrel8r_limit
            if korrel8r_limit is not None
            else self.config.korrel8r.default_object_limit
        )
        use_workload = (
            enable_workload
            if enable_workload is not None
            else self.config.workload.enabled
        )
        wait_secs = (
            alert_wait_seconds
            if alert_wait_seconds is not None
            else self.config.prometheus.alert_wait_seconds
        )

        safe_model_slug = chosen_model.replace("/", "-").replace(":", "-")
        now_t = time.time()
        ts_slug = time.strftime("%Y%m%d_%H%M%S", time.localtime(now_t))
        ms_slug = int((now_t % 1) * 1000)
        experiment_id = f"{scenario_name}_{safe_model_slug}_limit{chosen_limit}_{ts_slug}_{ms_slug:03d}"

        scenario = get_scenario(
            scenario_name,
            target_service=target_service,
            namespace=self.config.kubernetes.app_namespace,
        )
        wrk = WrkManager(self.config.workload, self.config.kubernetes)
        korrel8r = Korrel8rCLIWrapper(
            self.config.korrel8r,
            max_objects_per_query=chosen_limit,
            dry_run=dry_run,
        )
        budget = BudgetManager(
            max_turns=self.config.sota_limits.max_turns,
            max_queries=self.config.sota_limits.max_korrel8r_queries,
            max_remediations=self.config.sota_limits.max_remediation_retries,
            timeout_seconds=self.config.sota_limits.session_timeout_seconds,
        )
        llm_client = OpenRouterClient(
            config=self.config.openrouter,
            model=chosen_model,
            api_key=api_key,
            dry_run=dry_run,
        )

        def _print_step(step: Dict[str, Any]) -> None:
            if not verbose:
                return
            turn = step.get("turn")
            act = step.get("action")
            st = step.get("status", "")
            rem_q = step.get("remaining_queries")
            rem_r = step.get("remaining_remediations")
            print(
                f"  [Turno {turn}/{budget.max_turns}] Ferramenta: {act} ({st}) "
                f"| Saldo: {rem_q} queries, {rem_r} remediações"
            )

        try:
            if verbose:
                print(f"\n==> [1/5] Pre-check do cenário '{scenario_name}' ({target_service})...")
            scenario.pre_check(dry_run=dry_run)

            if use_workload:
                if verbose:
                    print(
                        f"==> [2/5] Iniciando carga wrk2 ({self.config.workload.rate} req/s)..."
                    )
                wrk.start(dry_run=dry_run)

            if verbose:
                print(f"==> [3/5] Injetando falha via krknctl ({scenario_name})...")
            inj_meta = scenario.inject(dry_run=dry_run)
            injected_at = float(inj_meta.get("injected_at", time.time()))
            if verbose:
                print(f"    Comando Krkn: {inj_meta.get('krkn_command')}")

            if verbose:
                print(
                    f"==> [4/5] Aguardando alertas do Prometheus (até {wait_secs}s)..."
                )
            alerts = self.wait_for_alerts(
                max_wait_seconds=wait_secs, dry_run=dry_run
            )
            if verbose:
                print(f"    Alertas capturados: {len(alerts)}")

            if verbose:
                print(
                    f"==> [5/5] Acionando Agente Autônomo ({chosen_model} | --limit {chosen_limit})..."
                )
            agent = AutonomousSREAgent(
                llm_client=llm_client,
                korrel8r_wrapper=korrel8r,
                budget=budget,
                verify_recovery_fn=lambda: scenario.verify_recovery(dry_run=dry_run),
                on_step_callback=_print_step,
            )

            agent_result = agent.run(
                alerts=alerts,
                initial_hint=(
                    f"Degradação detectada nos microsserviços do namespace '{self.config.kubernetes.app_namespace}'. "
                    "Use o Korrel8r para correlacionar os recursos do cluster, logs, alertas e traces."
                ),
            )

            evaluation = self.evaluator.evaluate_run(
                experiment_id=experiment_id,
                model=chosen_model,
                korrel8r_object_limit=chosen_limit,
                ground_truth=scenario.get_ground_truth(),
                injected_at=injected_at,
                agent_result=agent_result,
                domains_traversed=korrel8r.domains_traversed,
            )
            saved_path = self.reporter.save_evaluation(evaluation)
            if verbose:
                print(BenchmarkReporter.format_single_summary(evaluation))
                print(f"Relatório JSON salvo em: {saved_path}")
            return evaluation

        finally:
            if verbose:
                print("==> [Teardown] Restaurando estado limpo do cluster e parando carga...")
            scenario.teardown(dry_run=dry_run)
            if use_workload:
                wrk.stop(dry_run=dry_run)

    def run_matrix(
        self,
        scenario_name: str,
        target_service: str,
        models: List[str],
        limits: List[int],
        repetitions: int = 1,
        api_key: Optional[str] = None,
        enable_workload: Optional[bool] = None,
        dry_run: bool = False,
        cooldown_seconds: int = 10,
    ) -> List[ExperimentEvaluation]:
        all_evals: List[ExperimentEvaluation] = []
        total_runs = len(models) * len(limits) * repetitions
        current_idx = 0

        for model in models:
            for limit in limits:
                for rep in range(1, repetitions + 1):
                    current_idx += 1
                    print(
                        f"\n{'#' * 78}\n"
                        f"RODADA MATRIZ [{current_idx}/{total_runs}] | "
                        f"Modelo: {model} | Korrel8r Limit: {limit} | Rep: {rep}/{repetitions}\n"
                        f"{'#' * 78}"
                    )
                    ev = self.run_single_experiment(
                        scenario_name=scenario_name,
                        target_service=target_service,
                        model=model,
                        korrel8r_limit=limit,
                        api_key=api_key,
                        enable_workload=enable_workload,
                        dry_run=dry_run,
                        verbose=True,
                    )
                    all_evals.append(ev)
                    if current_idx < total_runs and not dry_run and cooldown_seconds > 0:
                        time.sleep(cooldown_seconds)

        print("\n" + "=" * 78)
        print("RESUMO CONSOLIDADO DA MATRIZ EXPERIMENTAL")
        print("=" * 78)
        print(BenchmarkReporter.format_matrix_markdown(all_evals))
        return all_evals