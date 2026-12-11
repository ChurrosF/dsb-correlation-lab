"""Ponte entre o Orchestrator do Microsoft AIOpsLab, as ações do Korrel8r e a avaliação."""

from __future__ import annotations

import ast
import asyncio
import atexit
import inspect
import json
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..agent.aiopslab_agent import Korrel8rAIOpsLabAgent
from ..agent.budget_manager import BudgetManager
from ..agent.openrouter_client import OpenRouterClient
from ..config import (
    BenchmarkConfig,
    OFAT_BASELINE_DEPTH,
    OFAT_BASELINE_EXPLORATION,
    OFAT_BASELINE_LIMIT,
    OFAT_BASELINE_WINDOW,
    OFAT_DEFAULT_DEPTHS,
    OFAT_DEFAULT_EXPLORATIONS,
    OFAT_DEFAULT_LIMITS,
    OFAT_DEFAULT_MODELS,
    OFAT_DEFAULT_REPETITIONS,
    OFAT_DEFAULT_SCENARIOS,
    OFAT_DEFAULT_TASKS,
    OFAT_DEFAULT_WINDOWS,
)
from ..evaluation.metrics import BenchmarkEvaluator, ExperimentEvaluation
from ..evaluation.reporter import BenchmarkReporter
from ..korrel8r.actions import (
    NATIVE_OBSERVABILITY_ACTIONS,
    Korrel8rActions,
    get_korrel8r_api_docs,
    normalize_exploration_mode,
)
from ..korrel8r.client import Korrel8rClient
from .problems import (
    CUSTOM_SOCIAL_NET_PROBLEMS,
    ProblemSpec,
    build_custom_aiopslab_problem_class,
    get_problem_spec,
    resolve_scenario_problem_ids,
)
from .socialnet_app import configure_aiopslab_social_network, ensure_aiopslab_config


@dataclass(frozen=True)
class OFATParamPoint:
    """Um ponto único de parâmetros Korrel8r no desenho OFAT."""

    window_seconds: int
    object_limit: int
    depth: int
    exploration_mode: str
    factor: str  # "baseline" | "window" | "limit" | "depth" | "exploration_mode"


def _infra_is_reachable(openrouter_base_url: str) -> Tuple[bool, str]:
    """Checa (fora de qualquer rodada) se OpenRouter e API do Kubernetes estão acessíveis."""
    import subprocess
    import urllib.request

    try:
        url = f"{openrouter_base_url.rstrip('/')}/models"
        with urllib.request.urlopen(url, timeout=15) as resp:
            if resp.status >= 500:
                return False, f"OpenRouter HTTP {resp.status}"
    except Exception as exc:  # noqa: BLE001
        return False, f"OpenRouter inacessível: {exc}"
    try:
        res = subprocess.run(
            ["kubectl", "get", "--raw", "/readyz"],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if res.returncode != 0:
            return False, f"Kubernetes indisponível: {res.stderr.strip()[:200]}"
    except Exception as exc:  # noqa: BLE001
        return False, f"Kubernetes indisponível: {exc}"
    return True, "ok"


def wait_for_infra(openrouter_base_url: str, poll_seconds: int = 60) -> None:
    """
    Bloqueia ENTRE rodadas até OpenRouter e cluster responderem. Evita que uma queda de
    internet/API "queime" o restante da bateria gerando dezenas de API_ERROR em sequência.
    Não interfere em nenhuma métrica: só é chamado depois que uma rodada terminou.
    """
    waited = 0
    while True:
        ok, reason = _infra_is_reachable(openrouter_base_url)
        if ok:
            if waited:
                print(f"    [INFRA] Conectividade restabelecida após ~{waited}s. Retomando.")
            return
        print(f"    [INFRA] {reason} — aguardando {poll_seconds}s (total aguardado: {waited}s)...")
        time.sleep(poll_seconds)
        waited += poll_seconds


def generate_ofat_configs(
    windows: Sequence[int] = OFAT_DEFAULT_WINDOWS,
    limits: Sequence[int] = OFAT_DEFAULT_LIMITS,
    depths: Sequence[int] = OFAT_DEFAULT_DEPTHS,
    exploration_modes: Sequence[str] = OFAT_DEFAULT_EXPLORATIONS,
    default_window: int = OFAT_BASELINE_WINDOW,
    default_limit: int = OFAT_BASELINE_LIMIT,
    default_depth: int = OFAT_BASELINE_DEPTH,
    default_exploration: str = OFAT_BASELINE_EXPLORATION,
) -> List[OFATParamPoint]:
    """
    Gera a lista deduplicada de configurações OFAT (One-Factor-At-a-Time):
      1. Ponto base C0 = (default_window, default_limit, default_depth, default_exploration)
      2. Variações de window_seconds (demais fixos no default)
      3. Variações de object_limit (demais fixos no default)
      4. Variações de depth (demais fixos no default)
      5. Variações de exploration_mode (demais fixos no default)
    """
    base_exp = normalize_exploration_mode(default_exploration)
    points: List[OFATParamPoint] = []
    seen: set[Tuple[int, int, int, str]] = set()

    def _add(w: int, lim: int, d: int, exp: str, factor: str) -> None:
        exp_norm = normalize_exploration_mode(exp)
        key = (int(w), int(lim), int(d), exp_norm)
        if key not in seen:
            seen.add(key)
            points.append(
                OFATParamPoint(
                    window_seconds=key[0],
                    object_limit=key[1],
                    depth=key[2],
                    exploration_mode=key[3],
                    factor=factor,
                )
            )

    _add(default_window, default_limit, default_depth, base_exp, "baseline")
    for w in windows:
        _add(int(w), default_limit, default_depth, base_exp, "window")
    for lim in limits:
        _add(default_window, int(lim), default_depth, base_exp, "limit")
    for d in depths:
        _add(default_window, default_limit, int(d), base_exp, "depth")
    for exp in exploration_modes:
        _add(default_window, default_limit, default_depth, exp, "exploration_mode")

    return points


def _parse_action_block(action_text: str) -> Tuple[str, List[Any], Dict[str, Any]]:
    """Extrai (nome, args, kwargs) de um bloco de ação no formato ACI do AIOpsLab."""
    match = re.search(r"```(?:\w+)?\n(.*?)```", action_text or "", flags=re.DOTALL)
    expr_str = (match.group(1) if match else (action_text or "")).strip()
    tree = ast.parse(expr_str, mode="eval")
    if not isinstance(tree.body, ast.Call) or not isinstance(tree.body.func, ast.Name):
        raise ValueError(f"Ação AIOpsLab inválida: {expr_str!r}")
    fn_name = tree.body.func.id
    pos_args = [ast.literal_eval(a) for a in tree.body.args]
    kw_args = {kw.arg: ast.literal_eval(kw.value) for kw in tree.body.keywords if kw.arg}
    return fn_name, pos_args, kw_args


class _DryRunProblem:
    """Simula uma Task do AIOpsLab para execução --dry-run e testes automatizados."""

    def __init__(self, spec: ProblemSpec, app_namespace: str):
        self.spec = spec
        self.namespace = app_namespace
        self.remediated = False
        self.actions = _DryRunActions(self)
        self.results: Dict[str, Any] = {}

    def get_available_actions(self) -> Dict[str, str]:
        apis: Dict[str, str] = {
            "get_logs(namespace: str, service: str)": "Obtém logs simulados do serviço.",
            "get_metrics(namespace: str, duration: int = 5)": "Obtém métricas simuladas do Prometheus.",
            "get_traces(namespace: str, duration: int = 5)": "Obtém traces simulados.",
            "submit(answer: str = '')": "Submete o resultado final da tarefa.",
        }
        if self.spec.task_type == "mitigation":
            apis["exec_shell(command: str)"] = "Executa comando shell/kubectl no cluster."
        return apis

    def perform_action(self, action_name: str, *args: Any, **kwargs: Any) -> Any:
        fn = getattr(self.actions, action_name, None)
        if fn is None or not callable(fn):
            raise ValueError(f"Ação desconhecida: {action_name}")
        return fn(*args, **kwargs)

    def eval(self, soln: Any, duration: float) -> Dict[str, Any]:
        if self.spec.task_type == "detection":
            ok = str(soln or "").strip().lower() in {"yes", "true"}
            self.results = {
                "success": ok,
                "Detection Accuracy": "Correct" if ok else "Incorrect",
                "TTD": duration,
            }
        elif self.spec.task_type == "localization":
            ans_text = (
                " ".join(map(str, soln))
                if isinstance(soln, (list, tuple, set))
                else str(soln or "")
            ).lower()
            ok = self.spec.target_service.lower() in ans_text
            self.results = {
                "success": ok,
                "Localization Accuracy": 100.0 if ok else 0.0,
                "TTL": duration,
            }
            if self.spec.symptom_services:
                self.results["symptom_service_hit"] = any(
                    sym.lower() in ans_text for sym in self.spec.symptom_services
                )
        elif self.spec.task_type == "analysis":
            if isinstance(soln, dict):
                sys_ok = (
                    str(soln.get("system_level", "")).strip().lower()
                    == self.spec.expected_system_level.strip().lower()
                )
                flt_ok = (
                    str(soln.get("fault_type", "")).strip().lower()
                    == self.spec.expected_fault_type.strip().lower()
                )
                ok = sys_ok and flt_ok
            else:
                sys_ok = False
                flt_ok = False
                ok = False
            self.results = {
                "success": ok,
                "system_level_correct": sys_ok,
                "fault_type_correct": flt_ok,
                "TTA": duration,
            }
        else:
            ok = self.remediated
            self.results = {"success": ok, "TTM": duration}
        return self.results


class _DryRunActions:
    def __init__(self, problem: _DryRunProblem):
        self._problem = problem

    def get_logs(self, namespace: Optional[str] = None, service: str = "") -> str:
        ns = namespace or self._problem.namespace
        return (
            f"[DRY-RUN LOGS {ns}/{service}] "
            f"[CRITICAL] {self._problem.spec.target_service} fault-injection crash; exit code 1 (CrashLoopBackOff)"
        )

    def get_metrics(self, namespace: Optional[str] = None, duration: int = 5) -> str:
        ns = namespace or self._problem.namespace
        return f"[DRY-RUN METRICS ns={ns} window={duration}m] kube_pod_status_ready{{pod=~'{self._problem.spec.target_service}.*'}} 0"

    def get_traces(self, namespace: Optional[str] = None, duration: int = 5) -> str:
        ns = namespace or self._problem.namespace
        return f"[DRY-RUN TRACES ns={ns} window={duration}m] span error on {self._problem.spec.target_service}"

    def exec_shell(self, command: str) -> str:
        low = command.lower()
        if any(
            k in low
            for k in ("rollout undo", "rollout restart", "patch", "delete networkpolicy")
        ):
            self._problem.remediated = True
            return f"[DRY-RUN] Executed remediation: {command}\ndeployment.apps/{self._problem.spec.target_service} rolled back"
        return (
            f"[DRY-RUN] {command}\nNAME                          READY   STATUS             RESTARTS\n"
            f"{self._problem.spec.target_service}-abc12   0/1     CrashLoopBackOff   3"
        )

    def submit(self, answer: Any = None) -> Dict[str, Any]:
        return {"submitted": True, "answer": answer}


class _DryRunSession:
    def __init__(self, problem: _DryRunProblem):
        self.problem = problem
        self.results: Dict[str, Any] = {}
        self.history: List[Dict[str, Any]] = []


class DryRunAIOpsLabOrchestrator:
    """Orquestrador compatível com a interface do AIOpsLab para execução --dry-run."""

    def __init__(self, app_namespace: str = "test-social-network"):
        self.app_namespace = app_namespace
        self.agent: Any = None
        self.agent_name: str = ""
        self.session: Optional[_DryRunSession] = None

    def register_agent(self, agent: Any, name: str = "agent") -> None:
        self.agent = agent
        self.agent_name = name

    def init_problem(self, problem_id: str) -> Tuple[str, str, Dict[str, str]]:
        spec = get_problem_spec(problem_id)
        problem = _DryRunProblem(spec=spec, app_namespace=self.app_namespace)
        self.session = _DryRunSession(problem=problem)
        desc = (
            f"DeathStarBench Social Network ({self.app_namespace}) — "
            f"Cenário: {spec.description}"
        )
        instructs = (
            f"Tarefa AIOpsLab ({spec.task_type}): investigue a anomalia no namespace "
            f"`{self.app_namespace}` e finalize chamando `submit(...)`."
        )
        return desc, instructs, problem.get_available_actions()

    async def start_problem(self, max_steps: int = 15) -> Dict[str, Any]:
        assert self.session is not None and self.agent is not None
        problem = self.session.problem
        start_t = time.time()
        observation = (
            f"Incidente ativo na aplicação Social Network (namespace `{self.app_namespace}`). "
            "Investigue e execute as ações necessárias."
        )
        submitted_soln: Any = None
        for step in range(1, max_steps + 1):
            raw_action = await self.agent.get_action(observation)
            try:
                fn_name, pos_args, kw_args = _parse_action_block(raw_action)
            except Exception as exc:
                observation = f"Erro de parsing de ação: {exc}"
                self.session.history.append(
                    {"step": step, "action": raw_action, "observation": observation}
                )
                continue

            if fn_name == "submit":
                submitted_soln = pos_args[0] if pos_args else kw_args.get("answer")
                self.session.history.append(
                    {"step": step, "action": raw_action, "observation": "SUBMITTED"}
                )
                break

            try:
                out = problem.perform_action(fn_name, *pos_args, **kw_args)
                observation = out if isinstance(out, str) else str(out)
            except Exception as exc:
                observation = f"Erro ao executar {fn_name}: {exc}"
            self.session.history.append(
                {"step": step, "action": raw_action, "observation": observation}
            )

        duration = round(time.time() - start_t, 3)
        self.session.results = problem.eval(submitted_soln, duration)
        return {
            "history": self.session.history,
            "final_state": "VALID_SUBMISSION" if submitted_soln is not None else "MAX_STEPS",
            "results": self.session.results,
        }


def attach_korrel8r_actions(
    problem_obj: Any,
    korrel8r_actions: Korrel8rActions,
    disable_exec_shell: bool = False,
) -> None:
    """
    Injeta as ações do Korrel8r dinamicamente na instância `problem.actions`
    do AIOpsLab (sem modificar o código-fonte instalado do pacote `aiopslab`).
    Quando `disable_exec_shell=True`, bloqueia `exec_shell` no runtime da ACI.
    """
    actions_target = getattr(problem_obj, "actions", None)
    if actions_target is None:
        return
    for name, method in korrel8r_actions.as_dict().items():
        setattr(actions_target, name, method)
    if disable_exec_shell:
        allowed_list = sorted(korrel8r_actions.allowed_actions)

        def _blocked_exec_shell(*args: Any, **kwargs: Any) -> str:
            return json.dumps(
                {
                    "error": (
                        "exec_shell está desabilitado no modo korrel8r-only. "
                        "Use exclusivamente as ferramentas do Korrel8r e finalize com submit()."
                    ),
                    "allowed_korrel8r_actions": allowed_list,
                },
                ensure_ascii=False,
            )

        setattr(actions_target, "exec_shell", _blocked_exec_shell)


def _build_live_orchestrator(results_dir: Optional[Path] = None) -> Any:
    """
    Constrói uma subclasse do `Orchestrator` oficial do AIOpsLab adaptada ao
    nosso cluster Kind com stack de observabilidade própria (`observability`):
      - Reutiliza `Session`, `ResponseParser`, `ask_agent`, `ask_env`, `eval()` e `recover_fault()`.
      - Evita instalar/desinstalar OpenEBS e um segundo Prometheus a cada rodada.
      - Protege o cálculo de `framework_overhead` quando `results` não possui chave de tempo.
    """
    ensure_aiopslab_config()
    try:
        from aiopslab.orchestrator.orchestrator import (  # type: ignore
            Orchestrator,
            exit_cleanup_fault,
        )
        from aiopslab.session import Session  # type: ignore
        from aiopslab.utils.critical_section import CriticalSection  # type: ignore
        from aiopslab.utils.status import SubmissionStatus  # type: ignore
    except ImportError as exc:
        missing = getattr(exc, "name", None) or str(exc)
        if missing == "aiopslab":
            raise RuntimeError(
                "O pacote `aiopslab` não está instalado neste ambiente Python. "
                "Execute `bash scripts/setup_env.sh` para instalar o Microsoft AIOpsLab "
                "ou utilize `--dry-run` para validação simulada."
            ) from exc
        raise RuntimeError(
            f"Falha ao importar `aiopslab.orchestrator` (dependência ausente: `{missing}`). "
            "Reexecute `bash scripts/setup_env.sh` para instalar as dependências completas do AIOpsLab."
        ) from exc

    class Korrel8rAIOpsLabOrchestrator(Orchestrator):  # type: ignore[misc, valid-type]
        def init_problem(self, problem_id: str):
            self.execution_start_time = time.time()
            self.session = Session(results_dir=self.results_dir)
            print(f"Session ID: {self.session.session_id}")
            prob = self.probs.get_problem_instance(problem_id)
            self.session.set_problem(prob, pid=problem_id)
            self.session.set_agent(self.agent_name)

            # Reaproveita stack `observability` (Prometheus/Tempo/Loki/Korrel8r) já presente no cluster,
            # evitando instalar OpenEBS e um segundo Prometheus a cada rodada.
            prob.app.deploy()

            with CriticalSection():
                prob.inject_fault()
                atexit.register(exit_cleanup_fault, prob=prob)

            try:
                if inspect.iscoroutinefunction(prob.start_workload):
                    try:
                        loop = asyncio.get_running_loop()
                        loop.create_task(prob.start_workload())
                    except RuntimeError:
                        asyncio.run(prob.start_workload())
                else:
                    prob.start_workload()
            except BaseException:
                with CriticalSection():
                    print("Exceção ao iniciar workload. Revertendo falha injetada...")
                    prob.recover_fault()
                    atexit.unregister(exit_cleanup_fault)
                raise

            task_desc = prob.get_task_description()
            instructions = prob.get_instructions()
            actions = prob.get_available_actions()
            return task_desc, instructions, actions

        async def start_problem(self, max_steps: int):
            assert self.session is not None
            action_instr = "Please take the next action"
            action, env_response, results = "", "", {}
            self.session.start()

            try:
                for _ in range(max_steps):
                    action = await self.ask_agent(action_instr)
                    self.sprint.agent(action)

                    env_response = await self.ask_env(action)
                    self.sprint.service(env_response)

                    if env_response == SubmissionStatus.VALID_SUBMISSION:
                        break
                    elif env_response == SubmissionStatus.INVALID_SUBMISSION:
                        raise ValueError("Invalid submission!")

                    action_instr = f"{env_response}\nPlease take the next action"
            except BaseException as exc:
                with CriticalSection():
                    print("Interrupção/exceção durante a sessão. Revertendo falha injetada...")
                    self.session.problem.recover_fault()
                    atexit.unregister(exit_cleanup_fault)
                raise exc

            self.session.end()

            if env_response != SubmissionStatus.INVALID_SUBMISSION:
                results = self.session.problem.eval(
                    self.session.solution,
                    self.session.history,
                    self.session.get_duration(),
                )
                self.sprint.result(results)

            self.session.set_results(results)
            self.session.to_json()
            if self.use_wandb:
                self.session.to_wandb()

            with CriticalSection():
                self.session.problem.recover_fault()
                atexit.unregister(exit_cleanup_fault)

            self.session.problem.app.cleanup()

            self.execution_end_time = time.time()
            total_execution_time = self.execution_end_time - self.execution_start_time
            time_keys = ["TTD", "TTL", "TTA", "TTM", "TTRC"]
            key = next((k for k in time_keys if k in results), None)
            framework_overhead = (
                total_execution_time - float(results[key])
                if key is not None and results.get(key) is not None
                else total_execution_time
            )
            return {
                "history": self.session.history,
                "final_state": env_response,
                "results": results,
                "framework_overhead": framework_overhead,
            }

    return Korrel8rAIOpsLabOrchestrator(results_dir=results_dir)


class OrchestratorBridge:
    """Coordena execuções individuais e matrizes experimentais via AIOpsLab."""

    def __init__(self, config: Optional[BenchmarkConfig] = None):
        self.config = config or BenchmarkConfig.load()
        self.evaluator = BenchmarkEvaluator(self.config)
        self.reporter = BenchmarkReporter(self.config.results_dir)

    def _create_orchestrator(self, problem_id: str, dry_run: bool) -> Any:
        if dry_run:
            return DryRunAIOpsLabOrchestrator(
                app_namespace=self.config.aiopslab.app_namespace
            )

        configure_aiopslab_social_network(self.config.aiopslab, self.config.repo_root)
        sessions_dir = self.config.results_dir / "aiopslab_sessions"
        orch = _build_live_orchestrator(results_dir=sessions_dir)

        if problem_id in CUSTOM_SOCIAL_NET_PROBLEMS:
            spec = CUSTOM_SOCIAL_NET_PROBLEMS[problem_id]
            cls = build_custom_aiopslab_problem_class(spec, self.config.aiopslab)
            if hasattr(orch, "probs") and hasattr(orch.probs, "PROBLEM_REGISTRY"):
                orch.probs.PROBLEM_REGISTRY[problem_id] = cls
        return orch

    def run_single_experiment(
        self,
        problem_id: Optional[str] = None,
        model: Optional[str] = None,
        korrel8r_limit: Optional[int] = None,
        korrel8r_window_seconds: Optional[int] = None,
        korrel8r_depth: Optional[int] = None,
        korrel8r_exploration_mode: Optional[str] = None,
        agent_mode: Optional[str] = None,
        korrel8r_only: Optional[bool] = None,
        max_steps: Optional[int] = None,
        api_key: Optional[str] = None,
        dry_run: bool = False,
        verbose: bool = True,
        ofat_factor: Optional[str] = None,
        repetition: Optional[int] = None,
        run_key: Optional[str] = None,
    ) -> ExperimentEvaluation:
        chosen_problem = problem_id or self.config.aiopslab.default_problem
        chosen_model = model or self.config.openrouter.default_model
        chosen_mode = (agent_mode or self.config.aiopslab.agent_mode).strip().lower()
        chosen_korrel8r_only = (
            bool(korrel8r_only)
            if korrel8r_only is not None
            else bool(getattr(self.config.aiopslab, "korrel8r_only", False))
        )
        if chosen_mode != "korrel8r":
            chosen_korrel8r_only = False
        chosen_limit = (
            korrel8r_limit
            if korrel8r_limit is not None
            else self.config.korrel8r.default_object_limit
        )
        chosen_window = (
            int(korrel8r_window_seconds)
            if korrel8r_window_seconds is not None
            else int(self.config.korrel8r.window_seconds)
        )
        chosen_depth = (
            int(korrel8r_depth)
            if korrel8r_depth is not None
            else int(self.config.korrel8r.default_depth)
        )
        chosen_exploration = normalize_exploration_mode(
            korrel8r_exploration_mode or self.config.korrel8r.default_exploration_mode
        )
        chosen_max_steps = (
            max_steps if max_steps is not None else self.config.limits.max_steps
        )
        app_ns = self.config.aiopslab.app_namespace
        spec = get_problem_spec(chosen_problem)

        now_t = time.time()
        ts_slug = time.strftime("%Y%m%d_%H%M%S", time.localtime(now_t))
        ms_slug = int((now_t % 1) * 1000)
        safe_model = chosen_model.replace("/", "-").replace(":", "-")
        if chosen_mode == "korrel8r":
            only_tag = "_k8ronly" if chosen_korrel8r_only else ""
            param_tag = f"w{chosen_window}_l{chosen_limit}_d{chosen_depth}_{chosen_exploration}{only_tag}"
        else:
            param_tag = "baseline"
        rep_tag = f"_r{repetition}" if repetition is not None else ""
        experiment_id = f"{chosen_problem}_{safe_model}_{param_tag}{rep_tag}_{ts_slug}_{ms_slug:03d}"

        budget = BudgetManager(
            max_turns=chosen_max_steps,
            max_queries=self.config.limits.max_korrel8r_queries,
            max_remediations=self.config.limits.max_remediation_retries,
            timeout_seconds=self.config.limits.session_timeout_seconds,
        )
        korrel8r_client = Korrel8rClient(
            config=self.config.korrel8r,
            max_objects_per_query=chosen_limit,
            window_seconds=chosen_window,
            fixed_depth=chosen_depth,
            app_namespace=app_ns,
            dry_run=dry_run,
        )
        korrel8r_actions = Korrel8rActions(
            client=korrel8r_client,
            budget=budget,
            exploration_mode=chosen_exploration,
            fixed_depth=chosen_depth,
            include_discovery_tools=chosen_korrel8r_only,
        )
        llm_client = OpenRouterClient(
            config=self.config.openrouter,
            model=chosen_model,
            api_key=api_key,
            dry_run=dry_run,
            app_namespace=app_ns,
        )

        def _print_step(step: Dict[str, Any]) -> None:
            if not verbose:
                return
            print(
                f"  [Passo {step.get('step')}/{chosen_max_steps}] "
                f"Ação: {step.get('action')} "
                f"| Korrel8r: {budget.queries_used}/{budget.max_queries}"
            )

        agent = Korrel8rAIOpsLabAgent(
            llm_client=llm_client,
            budget=budget,
            max_objects_per_query=chosen_limit,
            window_seconds=chosen_window,
            korrel8r_depth=chosen_depth,
            exploration_mode=chosen_exploration,
            app_namespace=app_ns,
            agent_mode=chosen_mode,
            problem_id=chosen_problem,
            on_step_callback=_print_step,
            korrel8r_only=chosen_korrel8r_only,
        )

        orch = self._create_orchestrator(chosen_problem, dry_run=dry_run)
        orch.register_agent(
            agent,
            name=(
                "korrel8r-openrouter-korrel8r-only"
                if chosen_korrel8r_only
                else f"korrel8r-openrouter-{chosen_mode}"
            ),
        )

        if verbose:
            if chosen_korrel8r_only and spec.task_type == "mitigation":
                print(
                    "  [AVISO] --korrel8r-only desabilita exec_shell; tarefas de mitigação "
                    "não conseguem aplicar correções no cluster sem exec_shell."
                )
            print(
                f"\n==> [AIOpsLab] Inicializando problema '{chosen_problem}' "
                f"(ns={app_ns}, modo={chosen_mode}{'-only' if chosen_korrel8r_only else ''}, "
                f"window={chosen_window}s, limit={chosen_limit}, depth={chosen_depth}, "
                f"exp={chosen_exploration})..."
            )
        setup_t0 = time.time()
        problem_desc, instructions, apis = orch.init_problem(chosen_problem)
        setup_seconds = round(time.time() - setup_t0, 2)

        merged_apis = dict(apis or {})
        if chosen_mode == "korrel8r":
            # Remove ações nativas de observabilidade (que dependem do namespace `observe`)
            # e, no modo korrel8r-only, remove também `exec_shell`.
            excluded_native = set(NATIVE_OBSERVABILITY_ACTIONS)
            if chosen_korrel8r_only:
                excluded_native.add("exec_shell")
            merged_apis = {
                sig: desc
                for sig, desc in merged_apis.items()
                if sig.split("(", 1)[0].strip() not in excluded_native
            }
            session_obj = getattr(orch, "session", None)
            problem_obj = getattr(session_obj, "problem", None)
            if problem_obj is not None:
                attach_korrel8r_actions(
                    problem_obj,
                    korrel8r_actions,
                    disable_exec_shell=chosen_korrel8r_only,
                )
            merged_apis.update(
                get_korrel8r_api_docs(
                    max_objects_per_query=chosen_limit,
                    app_namespace=app_ns,
                    window_seconds=chosen_window,
                    fixed_depth=chosen_depth,
                    exploration_mode=chosen_exploration,
                    include_discovery_tools=chosen_korrel8r_only,
                )
            )

        agent.init_context(problem_desc, instructions, merged_apis)

        # O cronômetro do agente e do orçamento começam APÓS init_problem() concluir
        # (evita TTD bimodal e TIMEOUT falso quando o setup/rollout demora)
        session_started_at = time.time()
        budget.started_at = session_started_at
        raw_ret: Dict[str, Any] = {}
        try:
            coro = orch.start_problem(max_steps=chosen_max_steps)
            if asyncio.iscoroutine(coro):
                raw_ret = asyncio.run(coro) or {}
            elif isinstance(coro, dict):
                raw_ret = coro
        finally:
            finished_at = time.time()

        # No AIOpsLab, start_problem() retorna {"history": ..., "results": {...}, ...}
        aiopslab_eval: Dict[str, Any] = {}
        if isinstance(raw_ret, dict):
            if isinstance(raw_ret.get("results"), dict):
                aiopslab_eval = dict(raw_ret["results"])
            else:
                aiopslab_eval = dict(raw_ret)
        if not aiopslab_eval:
            session_obj = getattr(orch, "session", None)
            if session_obj is not None:
                aiopslab_eval = dict(getattr(session_obj, "results", {}) or {})

        evaluation = self.evaluator.evaluate_aiopslab_run(
            experiment_id=experiment_id,
            spec=spec,
            model=chosen_model,
            agent_mode=chosen_mode,
            korrel8r_object_limit=chosen_limit if chosen_mode == "korrel8r" else 0,
            korrel8r_window_seconds=chosen_window if chosen_mode == "korrel8r" else None,
            korrel8r_depth=chosen_depth if chosen_mode == "korrel8r" else None,
            korrel8r_exploration_mode=chosen_exploration if chosen_mode == "korrel8r" else None,
            korrel8r_only=chosen_korrel8r_only,
            max_steps=chosen_max_steps,
            max_queries=budget.max_queries,
            agent=agent,
            domains_traversed=korrel8r_client.domains_traversed,
            aiopslab_eval=aiopslab_eval,
            setup_seconds=setup_seconds,
            session_started_at=session_started_at,
            finished_at=finished_at,
            ofat_factor=ofat_factor,
            repetition=repetition,
            run_key=run_key,
        )
        saved_path = self.reporter.save_evaluation(evaluation)
        if verbose:
            print(BenchmarkReporter.format_single_summary(evaluation))
            print(f"Relatório JSON salvo em: {saved_path}")
        return evaluation

    def run_matrix(
        self,
        problem_id: Optional[str] = None,
        models: Optional[List[str]] = None,
        limits: Optional[List[int]] = None,
        window_seconds: Optional[int] = None,
        depth: Optional[int] = None,
        exploration_mode: Optional[str] = None,
        agent_mode: Optional[str] = None,
        korrel8r_only: Optional[bool] = None,
        repetitions: int = 1,
        max_steps: Optional[int] = None,
        api_key: Optional[str] = None,
        dry_run: bool = False,
        cooldown_seconds: int = 5,
    ) -> List[ExperimentEvaluation]:
        chosen_models = models or [self.config.openrouter.default_model]
        chosen_mode = (agent_mode or self.config.aiopslab.agent_mode).strip().lower()
        chosen_limits = limits if chosen_mode == "korrel8r" else [0]
        if not chosen_limits:
            chosen_limits = [self.config.korrel8r.default_object_limit]

        all_evals: List[ExperimentEvaluation] = []
        total = len(chosen_models) * len(chosen_limits) * repetitions
        idx = 0

        for mdl in chosen_models:
            for lim in chosen_limits:
                for rep in range(1, repetitions + 1):
                    idx += 1
                    print(
                        f"\n{'#' * 78}\n"
                        f"RODADA AIOpsLab [{idx}/{total}] | Modelo: {mdl} | "
                        f"Modo: {chosen_mode} | Limit: {lim} | Rep: {rep}/{repetitions}\n"
                        f"{'#' * 78}"
                    )
                    try:
                        ev = self.run_single_experiment(
                            problem_id=problem_id,
                            model=mdl,
                            korrel8r_limit=lim,
                            korrel8r_window_seconds=window_seconds,
                            korrel8r_depth=depth,
                            korrel8r_exploration_mode=exploration_mode,
                            agent_mode=chosen_mode,
                            korrel8r_only=korrel8r_only,
                            max_steps=max_steps,
                            api_key=api_key,
                            dry_run=dry_run,
                            verbose=True,
                            repetition=rep,
                        )
                        all_evals.append(ev)
                    except KeyboardInterrupt:
                        print("\n[Matriz interrompida pelo usuário]")
                        return all_evals
                    except Exception as exc:
                        print(f"\n[AVISO] Rodada {idx}/{total} falhou: {exc}")
                    if idx < total and not dry_run and cooldown_seconds > 0:
                        time.sleep(cooldown_seconds)

        print("\n" + "=" * 78)
        print("RESUMO CONSOLIDADO DA MATRIZ AIOPSLAB")
        print("=" * 78)
        print(BenchmarkReporter.format_matrix_markdown(all_evals))
        return all_evals

    def run_ofat(
        self,
        models: Optional[List[str]] = None,
        scenarios: Optional[List[str]] = None,
        tasks: Optional[List[str]] = None,
        windows: Sequence[int] = OFAT_DEFAULT_WINDOWS,
        limits: Sequence[int] = OFAT_DEFAULT_LIMITS,
        depths: Sequence[int] = OFAT_DEFAULT_DEPTHS,
        exploration_modes: Sequence[str] = OFAT_DEFAULT_EXPLORATIONS,
        default_window: int = OFAT_BASELINE_WINDOW,
        default_limit: int = OFAT_BASELINE_LIMIT,
        default_depth: int = OFAT_BASELINE_DEPTH,
        default_exploration: str = OFAT_BASELINE_EXPLORATION,
        repetitions: int = OFAT_DEFAULT_REPETITIONS,
        max_steps: Optional[int] = None,
        api_key: Optional[str] = None,
        dry_run: bool = False,
        cooldown_seconds: int = 3,
        resume: bool = True,
        pilot: bool = False,
        shard_index: Optional[int] = None,
        shard_total: Optional[int] = None,
        korrel8r_only: Optional[bool] = None,
        verbose: bool = True,
    ) -> List[ExperimentEvaluation]:
        """
        Executa a varredura OFAT completa com isolamento máximo (injeção e recuperação
        por rodada), agrupamento por cenário, suporte a sharding (`shard_index/shard_total`)
        e checkpoint/resume automático.
        """
        chosen_models = list(models) if models else list(OFAT_DEFAULT_MODELS)
        chosen_scenarios = list(scenarios) if scenarios else list(OFAT_DEFAULT_SCENARIOS)
        chosen_tasks = list(tasks) if tasks else list(OFAT_DEFAULT_TASKS)
        problem_ids = resolve_scenario_problem_ids(chosen_scenarios, chosen_tasks)

        if pilot:
            param_points = [
                OFATParamPoint(
                    window_seconds=int(default_window),
                    object_limit=int(default_limit),
                    depth=int(default_depth),
                    exploration_mode=normalize_exploration_mode(default_exploration),
                    factor="baseline",
                )
            ]
            chosen_reps = 1
        else:
            param_points = generate_ofat_configs(
                windows=windows,
                limits=limits,
                depths=depths,
                exploration_modes=exploration_modes,
                default_window=default_window,
                default_limit=default_limit,
                default_depth=default_depth,
                default_exploration=default_exploration,
            )
            chosen_reps = max(1, int(repetitions))

        completed_keys = (
            self.reporter.load_completed_run_keys(retry_api_errors=True)
            if resume
            else set()
        )

        chosen_korrel8r_only = (
            bool(korrel8r_only)
            if korrel8r_only is not None
            else bool(getattr(self.config.aiopslab, "korrel8r_only", False))
        )

        # Ordem agrupada por cenário -> tarefa -> config OFAT -> modelo -> repetição
        full_schedule: List[Tuple[str, OFATParamPoint, str, int, str]] = []
        for pid in problem_ids:
            for pt in param_points:
                for mdl in chosen_models:
                    for rep in range(1, chosen_reps + 1):
                        only_suffix = "|k8ronly" if chosen_korrel8r_only else ""
                        rk = (
                            f"{pid}|{mdl}|w{pt.window_seconds}|l{pt.object_limit}|"
                            f"d{pt.depth}|e{pt.exploration_mode}|rep{rep}{only_suffix}"
                        )
                        full_schedule.append((pid, pt, mdl, rep, rk))

        # Aplica fatiamento contíguo em sessões (ex: shard 1/2 = 1..540, shard 2/2 = 541..1080)
        if shard_index is not None or shard_total is not None:
            if shard_index is None or shard_total is None:
                raise ValueError("Informe ambos shard_index e shard_total (ex: 1/2).")
            if shard_total < 1 or shard_index < 1 or shard_index > shard_total:
                raise ValueError(
                    f"Shard inválido: {shard_index}/{shard_total} (esperado 1 <= index <= total)."
                )
            n_full = len(full_schedule)
            start_i = (n_full * (shard_index - 1)) // shard_total
            end_i = (n_full * shard_index) // shard_total
            schedule = full_schedule[start_i:end_i]
            manifest_name = f"ofat_manifest_shard{shard_index}of{shard_total}.json"
            shard_tag = f"{shard_index}/{shard_total}"
        else:
            schedule = full_schedule
            manifest_name = "ofat_manifest.json"
            shard_tag = None

        total = len(schedule)
        manifest_path = self.config.results_dir / manifest_name
        manifest = {
            "pilot": pilot,
            "resume": resume,
            "korrel8r_only": chosen_korrel8r_only,
            "shard": shard_tag,
            "total_full_schedule_runs": len(full_schedule),
            "models": chosen_models,
            "scenarios": chosen_scenarios,
            "tasks": chosen_tasks,
            "repetitions": chosen_reps,
            "param_points": [asdict(p) for p in param_points],
            "total_planned_runs": total,
            "already_completed": sum(1 for *_, rk in schedule if rk in completed_keys),
            "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        manifest_path.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
        )

        all_evals: List[ExperimentEvaluation] = []
        skipped = 0
        failed = 0

        for idx, (pid, pt, mdl, rep, rk) in enumerate(schedule, start=1):
            if rk in completed_keys:
                skipped += 1
                if verbose:
                    print(f"[SKIP {idx}/{total}] Já concluída (resume): {rk}")
                continue

            if verbose:
                print(
                    f"\n{'#' * 78}\n"
                    f"OFAT [{idx}/{total}] ({pt.factor}) | Problema: {pid}\n"
                    f"Modelo: {mdl} | window={pt.window_seconds}s | limit={pt.object_limit} "
                    f"| depth={pt.depth} | exp={pt.exploration_mode} | rep={rep}/{chosen_reps}\n"
                    f"{'#' * 78}"
                )
            try:
                ev = self.run_single_experiment(
                    problem_id=pid,
                    model=mdl,
                    korrel8r_limit=pt.object_limit,
                    korrel8r_window_seconds=pt.window_seconds,
                    korrel8r_depth=pt.depth,
                    korrel8r_exploration_mode=pt.exploration_mode,
                    agent_mode="korrel8r",
                    korrel8r_only=chosen_korrel8r_only,
                    max_steps=max_steps,
                    api_key=api_key,
                    dry_run=dry_run,
                    verbose=verbose,
                    ofat_factor=pt.factor,
                    repetition=rep,
                    run_key=rk,
                )
                all_evals.append(ev)
                if ev.outcome.status != "API_ERROR":
                    completed_keys.add(rk)
                elif not dry_run:
                    # Rodada será refeita no próximo resume; espera a infra voltar antes de seguir
                    wait_for_infra(self.config.openrouter.base_url)
            except KeyboardInterrupt:
                print(
                    f"\n[OFAT interrompido pelo usuário após {len(all_evals)} novas execuções "
                    f"(puladas: {skipped}). Execute novamente para retomar automaticamente.]"
                )
                break
            except Exception as exc:
                failed += 1
                print(f"\n[AVISO] OFAT {idx}/{total} ({rk}) falhou: {exc}")
                if not dry_run:
                    wait_for_infra(self.config.openrouter.base_url)

            if idx < total and not dry_run and cooldown_seconds > 0:
                time.sleep(cooldown_seconds)

        manifest["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        manifest["new_runs_executed"] = len(all_evals)
        manifest["runs_skipped_resume"] = skipped
        manifest["runs_failed_exception"] = failed
        manifest_path.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
        )

        if verbose:
            print("\n" + "=" * 78)
            print(
                f"RESUMO CONSOLIDADO OFAT (novas: {len(all_evals)} | "
                f"puladas: {skipped} | exceções: {failed} | planejadas: {total})"
            )
            print("=" * 78)
            if all_evals:
                print(BenchmarkReporter.format_matrix_markdown(all_evals))
        return all_evals
