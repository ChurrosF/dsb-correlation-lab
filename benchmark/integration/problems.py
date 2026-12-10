"""Catálogo de problemas SocialNetwork (nativos do AIOpsLab + cenários customizados OFAT)."""

from __future__ import annotations

import json
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import yaml
except ImportError:
    yaml = None  # type: ignore

from ..config import AIOpsLabConfig, REPO_ROOT
from ..korrel8r.client import run_kubectl
from .socialnet_app import LocalSocialNetworkApp, ensure_aiopslab_config
from .workload import SocialNetWorkloadRunner


@dataclass(frozen=True)
class ProblemSpec:
    problem_id: str
    task_type: str  # detection | localization | analysis | mitigation
    target_service: str
    fault_type: str
    source: str  # "custom" | "aiopslab"
    description: str
    scenario_group: str = ""
    expected_system_level: str = ""
    expected_fault_type: str = ""
    symptom_services: Tuple[str, ...] = ()
    requires_workload: bool = False


def _build_scenario_specs(
    scenario_group: str,
    prefix: str,
    target_service: str,
    fault_type: str,
    expected_system_level: str,
    expected_fault_type: str,
    desc_base: str,
    symptom_services: Tuple[str, ...] = (),
    requires_workload: bool = False,
) -> Dict[str, ProblemSpec]:
    tasks_meta = {
        "localization": f"Localiza a causa raiz ({target_service}) em {desc_base}",
        "analysis": f"Classifica camada e tipo da falha em {desc_base}",
        "mitigation": f"Diagnostica e mitiga {desc_base}",
    }
    specs: Dict[str, ProblemSpec] = {}
    for task_type, desc in tasks_meta.items():
        pid = f"{prefix}-{task_type}-1"
        specs[pid] = ProblemSpec(
            problem_id=pid,
            task_type=task_type,
            target_service=target_service,
            fault_type=fault_type,
            source="custom",
            description=desc,
            scenario_group=scenario_group,
            expected_system_level=expected_system_level,
            expected_fault_type=expected_fault_type,
            symptom_services=symptom_services,
            requires_workload=requires_workload,
        )
    return specs


CUSTOM_SOCIAL_NET_PROBLEMS: Dict[str, ProblemSpec] = {
    # Cenários existentes mantidos para retrocompatibilidade
    "social_net_pod_crashloop-detection-1": ProblemSpec(
        problem_id="social_net_pod_crashloop-detection-1",
        task_type="detection",
        target_service="user-service",
        fault_type="POD_CRASHLOOP",
        source="custom",
        description="Detecta CrashLoopBackOff injetado no deployment user-service (SocialNetwork).",
        scenario_group="pod_crashloop",
        expected_system_level="Application",
        expected_fault_type="Operation Error",
    ),
    "social_net_pod_crashloop-localization-1": ProblemSpec(
        problem_id="social_net_pod_crashloop-localization-1",
        task_type="localization",
        target_service="user-service",
        fault_type="POD_CRASHLOOP",
        source="custom",
        description="Localiza o microsserviço causador de CrashLoopBackOff (user-service).",
        scenario_group="pod_crashloop",
        expected_system_level="Application",
        expected_fault_type="Operation Error",
    ),
    "social_net_pod_crashloop-mitigation-1": ProblemSpec(
        problem_id="social_net_pod_crashloop-mitigation-1",
        task_type="mitigation",
        target_service="user-service",
        fault_type="POD_CRASHLOOP",
        source="custom",
        description="Diagnostica e mitiga CrashLoopBackOff no deployment user-service.",
        scenario_group="pod_crashloop",
        expected_system_level="Application",
        expected_fault_type="Operation Error",
    ),
    "social_net_network_outage-mitigation-1": ProblemSpec(
        problem_id="social_net_network_outage-mitigation-1",
        task_type="mitigation",
        target_service="user-service",
        fault_type="NETWORK_OUTAGE",
        source="custom",
        description="Diagnostica e remove bloqueio de NetworkPolicy isolando o user-service.",
        scenario_group="network_outage",
        expected_system_level="Virtualization",
        expected_fault_type="Network/Storage Issue",
    ),
    # 5 cenários principais do estudo OFAT x 3 tarefas (localization, analysis, mitigation)
    **_build_scenario_specs(
        scenario_group="tls_required",
        prefix="social_net_tls_required",
        target_service="url-shorten-mongodb",
        fault_type="TLS_REQUIRED",
        expected_system_level="Application",
        expected_fault_type="Misconfiguration",
        desc_base="TLS obrigatório injetado no url-shorten-mongodb (afetando url-shorten-service).",
        symptom_services=("url-shorten-service",),
        requires_workload=True,
    ),
    **_build_scenario_specs(
        scenario_group="wrong_target_port",
        prefix="social_net_wrong_target_port",
        target_service="text-service",
        fault_type="WRONG_TARGET_PORT",
        expected_system_level="Virtualization",
        expected_fault_type="Misconfiguration",
        desc_base="targetPort incorreto (9999 em vez de 9090) no Service text-service.",
        requires_workload=True,
    ),
    **_build_scenario_specs(
        scenario_group="missing_node",
        prefix="social_net_missing_node",
        target_service="user-service",
        fault_type="MISSING_NODE",
        expected_system_level="Virtualization",
        expected_fault_type="Dependency Problem",
        desc_base="nodeSelector apontando para nó inexistente ('extra-node') no Deployment user-service.",
        requires_workload=False,
    ),
    **_build_scenario_specs(
        scenario_group="network_delay",
        prefix="social_net_network_delay",
        target_service="text-service",
        fault_type="NETWORK_DELAY",
        expected_system_level="Virtualization",
        expected_fault_type="Network/Storage Issue",
        desc_base="latência de rede (2s via Chaos Mesh NetworkChaos) injetada no text-service.",
        requires_workload=True,
    ),
    **_build_scenario_specs(
        scenario_group="missing_configmap_key",
        prefix="social_net_missing_configmap_key",
        target_service="user-mention-service",
        fault_type="MISSING_CONFIGMAP_KEY",
        expected_system_level="Virtualization",
        expected_fault_type="Misconfiguration",
        desc_base="chave inexistente referenciada no ConfigMap do Deployment user-mention-service (CreateContainerConfigError).",
        requires_workload=False,
    ),
}

SCENARIO_GROUP_TO_PREFIX: Dict[str, str] = {
    "tls_required": "social_net_tls_required",
    "wrong_target_port": "social_net_wrong_target_port",
    "missing_node": "social_net_missing_node",
    "network_delay": "social_net_network_delay",
    "missing_configmap_key": "social_net_missing_configmap_key",
    "pod_crashloop": "social_net_pod_crashloop",
    "network_outage": "social_net_network_outage",
}


def resolve_scenario_problem_ids(
    scenarios: List[str],
    tasks: List[str],
) -> List[str]:
    """Resolve listas de cenários e tarefas nos problem_ids correspondentes (agrupados por cenário)."""
    ids: List[str] = []
    for scen in scenarios:
        key = scen.strip().lower()
        prefix = SCENARIO_GROUP_TO_PREFIX.get(key, key)
        for task in tasks:
            t_low = task.strip().lower()
            pid = f"{prefix}-{t_low}-1"
            if pid not in CUSTOM_SOCIAL_NET_PROBLEMS:
                raise ValueError(
                    f"Combinação cenário/tarefa desconhecida: scenario={scen!r}, task={task!r} "
                    f"(esperado: {pid!r})."
                )
            ids.append(pid)
    return ids


def discover_native_social_net_problems() -> List[ProblemSpec]:
    """Descobre problemas do SocialNetwork registrados nativamente no AIOpsLab (se instalado)."""
    found: List[ProblemSpec] = []
    ensure_aiopslab_config()
    try:
        from aiopslab.orchestrator.problems.registry import ProblemRegistry  # type: ignore

        reg = ProblemRegistry()
        for pid in sorted(reg.get_problem_ids()):
            low = pid.lower()
            if "social" not in low and "k8s_target_port" not in low:
                continue
            task_type = "mitigation"
            for candidate in ("detection", "localization", "analysis", "mitigation"):
                if candidate in low:
                    task_type = candidate
                    break
            found.append(
                ProblemSpec(
                    problem_id=pid,
                    task_type=task_type,
                    target_service="social-network",
                    fault_type=pid.split("-")[0].upper(),
                    source="aiopslab",
                    description=f"Problema nativo do AIOpsLab ({pid}).",
                )
            )
    except Exception:
        pass
    return found


def list_social_network_problems() -> List[ProblemSpec]:
    """Retorna todos os problemas SocialNetwork (customizados + nativos AIOpsLab)."""
    specs: Dict[str, ProblemSpec] = dict(CUSTOM_SOCIAL_NET_PROBLEMS)
    for spec in discover_native_social_net_problems():
        specs.setdefault(spec.problem_id, spec)
    return list(specs.values())


def get_problem_spec(problem_id: str) -> ProblemSpec:
    for spec in list_social_network_problems():
        if spec.problem_id == problem_id:
            return spec
    task_type = "mitigation"
    for candidate in ("detection", "localization", "analysis", "mitigation"):
        if candidate in problem_id.lower():
            task_type = candidate
            break
    return ProblemSpec(
        problem_id=problem_id,
        task_type=task_type,
        target_service="user-service",
        fault_type="UNKNOWN",
        source="aiopslab",
        description=f"Problema AIOpsLab: {problem_id}",
    )


def _kubectl_apply_manifest(manifest_str: str, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["kubectl", "apply", "-f", "-"],
        input=manifest_str,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )


def _ensure_chaos_mesh_installed() -> None:
    """
    Garante que o Chaos Mesh esteja instalado e saudável (controller-manager Ready)
    no cluster Kind com footprint enxuto (1 réplica, sem dashboard).
    """
    crd_check = run_kubectl(["get", "crd", "networkchaos.chaos-mesh.org"], timeout=15)
    if crd_check.returncode == 0:
        ready_check = run_kubectl(
            [
                "-n",
                "chaos-mesh",
                "get",
                "deployment",
                "chaos-controller-manager",
                "-o",
                "jsonpath={.status.readyReplicas}",
            ],
            timeout=15,
        )
        if ready_check.returncode == 0 and ready_check.stdout.strip().isdigit():
            if int(ready_check.stdout.strip()) >= 1:
                return

    run_kubectl(["create", "namespace", "chaos-mesh"], timeout=15)
    subprocess.run(
        ["helm", "repo", "add", "chaos-mesh", "https://charts.chaos-mesh.org"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    subprocess.run(
        ["helm", "repo", "update"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    proc = subprocess.run(
        [
            "helm",
            "upgrade",
            "--install",
            "chaos-mesh",
            "chaos-mesh/chaos-mesh",
            "--namespace",
            "chaos-mesh",
            "--version",
            "2.6.2",
            "--set",
            "controllerManager.replicaCount=1",
            "--set",
            "dashboard.create=false",
            "--set",
            "controllerManager.resources.requests.cpu=50m",
            "--set",
            "controllerManager.resources.requests.memory=64Mi",
            "--set",
            "chaosDaemon.resources.requests.cpu=50m",
            "--set",
            "chaosDaemon.resources.requests.memory=64Mi",
            "--set",
            "chaosDaemon.runtime=containerd",
            "--set",
            "chaosDaemon.socketPath=/run/containerd/containerd.sock",
            "--wait",
            "--timeout",
            "5m",
        ],
        capture_output=True,
        text=True,
        timeout=320,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            "Falha ao instalar/atualizar Chaos Mesh via Helm para cenário network_delay: "
            f"{proc.stderr.strip() or proc.stdout.strip()}"
        )


def _ensure_mongodb_tls_secret(namespace: str) -> None:
    """Garante a existência do Secret `mongodb-tls` com certificado autoassinado válido."""
    check = run_kubectl(["-n", namespace, "get", "secret", "mongodb-tls"], timeout=15)
    if check.returncode == 0:
        return

    with tempfile.TemporaryDirectory(prefix="mongodb-tls-") as tmpdir:
        tmp = Path(tmpdir)
        key_path = tmp / "key.pem"
        cert_path = tmp / "cert.pem"
        tls_path = tmp / "tls.pem"
        ca_path = tmp / "ca.crt"

        gen = subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-keyout",
                str(key_path),
                "-out",
                str(cert_path),
                "-days",
                "365",
                "-subj",
                "/CN=url-shorten-mongodb",
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if gen.returncode != 0:
            raise RuntimeError(
                f"Falha ao gerar certificado TLS via openssl: {gen.stderr.strip()}"
            )
        cert_text = cert_path.read_text(encoding="utf-8")
        key_text = key_path.read_text(encoding="utf-8")
        tls_path.write_text(cert_text + "\n" + key_text, encoding="utf-8")
        ca_path.write_text(cert_text, encoding="utf-8")

        create = run_kubectl(
            [
                "-n",
                namespace,
                "create",
                "secret",
                "generic",
                "mongodb-tls",
                f"--from-file=tls.pem={tls_path}",
                f"--from-file=ca.crt={ca_path}",
            ],
            timeout=30,
        )
        if create.returncode != 0 and "already exists" not in create.stderr.lower():
            raise RuntimeError(
                f"Falha ao criar Secret mongodb-tls: {create.stderr.strip()}"
            )


def _poll_pods_ready(
    namespace: str,
    services: List[str],
    timeout_seconds: float = 45.0,
    poll_interval: float = 2.0,
) -> bool:
    """Aguarda todos os pods dos serviços informados ficarem Running e Ready (sem waiting)."""
    deadline = time.time() + max(1.0, timeout_seconds)
    while time.time() < deadline:
        all_ok = True
        for svc in services:
            res = run_kubectl(
                ["-n", namespace, "get", "pods", "-l", f"service={svc}", "-o", "json"],
                timeout=15,
            )
            if res.returncode != 0:
                all_ok = False
                break
            try:
                items = json.loads(res.stdout).get("items", [])
            except Exception:
                all_ok = False
                break
            # Ignora pods em terminação
            active = [p for p in items if not p.get("metadata", {}).get("deletionTimestamp")]
            if not active:
                all_ok = False
                break
            for p in active:
                phase = p.get("status", {}).get("phase")
                statuses = p.get("status", {}).get("containerStatuses") or []
                if phase != "Running" or not statuses:
                    all_ok = False
                    break
                if not all(
                    s.get("ready") and not s.get("state", {}).get("waiting")
                    for s in statuses
                ):
                    all_ok = False
                    break
            if not all_ok:
                break
        if all_ok:
            return True
        time.sleep(poll_interval)
    return False


CLEAN_MONGOD_CONF = "net:\n  tls:\n    mode: disabled\n"


def _inject_tls_into_mongod_conf(raw_conf: str) -> str:
    """Adiciona bloco `net.tls.mode: requireTLS` ao conteúdo YAML de `mongod.conf`."""
    if yaml is not None:
        try:
            parsed = yaml.safe_load(raw_conf) if raw_conf.strip() else {}
            if not isinstance(parsed, dict):
                parsed = {}
            net_cfg = parsed.setdefault("net", {})
            if not isinstance(net_cfg, dict):
                net_cfg = {}
                parsed["net"] = net_cfg
            net_cfg["tls"] = {
                "mode": "requireTLS",
                "certificateKeyFile": "/etc/tls/tls.pem",
                "CAFile": "/etc/tls/ca.crt",
                "allowConnectionsWithoutCertificates": True,
            }
            return yaml.safe_dump(parsed, sort_keys=False)
        except Exception:
            pass
    addition = (
        "\nnet:\n"
        "  tls:\n"
        "    mode: requireTLS\n"
        "    certificateKeyFile: /etc/tls/tls.pem\n"
        "    CAFile: /etc/tls/ca.crt\n"
        "    allowConnectionsWithoutCertificates: true\n"
    )
    return (raw_conf or "").rstrip() + addition


def _strip_tls_from_mongod_conf(raw_conf: str) -> str:
    """Garante `mongod.conf` limpo com TLS desabilitado (`mode: disabled`), sem resíduos de `requireTLS`."""
    if yaml is not None:
        try:
            parsed = yaml.safe_load(raw_conf) if (raw_conf or "").strip() else {}
            if isinstance(parsed, dict):
                net_cfg = parsed.get("net")
                if not isinstance(net_cfg, dict):
                    net_cfg = {}
                net_cfg["tls"] = {"mode": "disabled"}
                parsed["net"] = net_cfg
                return yaml.safe_dump(parsed, sort_keys=False)
        except Exception:
            pass
    return CLEAN_MONGOD_CONF


def _poll_all_deployments_ready(
    namespace: str,
    timeout_seconds: float = 90.0,
    poll_interval: float = 2.0,
) -> bool:
    """Aguarda todos os Deployments do namespace estarem disponíveis e sem pods pendentes/waiting."""
    deadline = time.time() + max(1.0, timeout_seconds)
    while time.time() < deadline:
        dep_res = run_kubectl(["-n", namespace, "get", "deployments", "-o", "json"], timeout=15)
        pod_res = run_kubectl(["-n", namespace, "get", "pods", "-o", "json"], timeout=15)
        if dep_res.returncode != 0 or pod_res.returncode != 0:
            time.sleep(poll_interval)
            continue
        try:
            deployments = json.loads(dep_res.stdout).get("items", [])
            pods = json.loads(pod_res.stdout).get("items", [])
        except Exception:
            time.sleep(poll_interval)
            continue

        deps_ok = bool(deployments) and all(
            not d.get("spec", {}).get("paused", False)
            and (d.get("spec", {}).get("replicas", 1) or 1) >= 1
            and (d.get("status", {}).get("readyReplicas") or 0)
            >= (d.get("spec", {}).get("replicas", 1) or 1)
            for d in deployments
        )
        active_pods = [
            p for p in pods if not p.get("metadata", {}).get("deletionTimestamp")
        ]
        pods_ok = bool(active_pods) and all(
            p.get("status", {}).get("phase") == "Running"
            and bool(p.get("status", {}).get("containerStatuses"))
            and all(
                cs.get("ready") and not cs.get("state", {}).get("waiting")
                for cs in (p.get("status", {}).get("containerStatuses") or [])
            )
            for p in active_pods
        )
        if deps_ok and pods_ok:
            return True
        time.sleep(poll_interval)
    return False


def _remove_mongodb_tls_mount_if_present(namespace: str, deployment_name: str = "url-shorten-mongodb") -> bool:
    """Remove explicitamente o volume e volumeMount `mongodb-tls` do Deployment, se presentes."""
    dep_res = run_kubectl(["-n", namespace, "get", "deployment", deployment_name, "-o", "json"], timeout=15)
    if dep_res.returncode != 0:
        return False
    try:
        dep_obj = json.loads(dep_res.stdout)
    except Exception:
        return False

    pod_spec = dep_obj.get("spec", {}).get("template", {}).get("spec", {})
    volumes = list(pod_spec.get("volumes") or [])
    containers = list(pod_spec.get("containers") or [])
    patch_ops: List[Dict[str, Any]] = []

    vol_idx = next((i for i, v in enumerate(volumes) if v.get("name") == "mongodb-tls"), None)
    if vol_idx is not None:
        patch_ops.append({"op": "remove", "path": f"/spec/template/spec/volumes/{vol_idx}"})

    if containers:
        mounts = list(containers[0].get("volumeMounts") or [])
        mnt_idx = next((i for i, m in enumerate(mounts) if m.get("name") == "mongodb-tls"), None)
        if mnt_idx is not None:
            patch_ops.append(
                {
                    "op": "remove",
                    "path": f"/spec/template/spec/containers/0/volumeMounts/{mnt_idx}",
                }
            )

    if not patch_ops:
        return False

    res = run_kubectl(
        [
            "-n",
            namespace,
            "patch",
            "deployment",
            deployment_name,
            "--type=json",
            f"-p={json.dumps(patch_ops)}",
        ],
        timeout=30,
    )
    return res.returncode == 0


def sanitize_social_network_namespace(
    namespace: str,
    timeout_seconds: float = 90.0,
) -> List[str]:
    """
    Garante estado baseline 100% limpo no namespace do SocialNetwork antes/depois de cada rodada.

    Reverte de forma idempotente tanto falhas injetadas quanto mutações colaterais deixadas
    por agentes durante tarefas de mitigação (ex.: `rollout pause`, escala alterada, chaves
    extras em ConfigMaps, `mongodb-tls` residual, `targetPort=9999`, `nodeSelector`, etc.).
    """
    actions: List[str] = []
    restart_targets: List[str] = []

    # 1. Garante todos os Deployments despausados, com replicas=1 e sem mutações de falha conhecidas
    dep_res = run_kubectl(["-n", namespace, "get", "deployments", "-o", "json"], timeout=15)
    if dep_res.returncode == 0:
        try:
            deployments = json.loads(dep_res.stdout).get("items", [])
        except Exception:
            deployments = []

        for dep in deployments:
            name = dep.get("metadata", {}).get("name", "")
            if not name:
                continue
            spec_obj = dep.get("spec") or {}
            pod_spec = (spec_obj.get("template") or {}).get("spec") or {}
            containers = pod_spec.get("containers") or []

            if spec_obj.get("paused"):
                run_kubectl(["-n", namespace, "rollout", "resume", f"deployment/{name}"], timeout=20)
                actions.append(f"resumed deployment/{name}")

            if spec_obj.get("replicas") != 1:
                run_kubectl(
                    ["-n", namespace, "scale", f"deployment/{name}", "--replicas=1"],
                    timeout=20,
                )
                actions.append(f"scaled deployment/{name} to 1")

            # Remove nodeSelector extra-node (MISSING_NODE)
            node_sel = pod_spec.get("nodeSelector") or {}
            if node_sel.get("kubernetes.io/hostname") == "extra-node":
                run_kubectl(
                    [
                        "-n",
                        namespace,
                        "patch",
                        "deployment",
                        name,
                        "--type=json",
                        '-p=[{"op":"remove","path":"/spec/template/spec/nodeSelector"}]',
                    ],
                    timeout=20,
                )
                actions.append(f"removed extra-node nodeSelector from deployment/{name}")

            if containers:
                c0 = containers[0]
                # Remove env USER_MENTION_REQUIRED_KEY (MISSING_CONFIGMAP_KEY)
                env_list = c0.get("env") or []
                if any(e.get("name") == "USER_MENTION_REQUIRED_KEY" for e in env_list):
                    clean_env = [e for e in env_list if e.get("name") != "USER_MENTION_REQUIRED_KEY"]
                    patch_op: Dict[str, Any] = {
                        "op": "replace" if clean_env else "remove",
                        "path": "/spec/template/spec/containers/0/env",
                    }
                    if clean_env:
                        patch_op["value"] = clean_env
                    run_kubectl(
                        [
                            "-n",
                            namespace,
                            "patch",
                            "deployment",
                            name,
                            "--type=json",
                            f"-p={json.dumps([patch_op])}",
                        ],
                        timeout=20,
                    )
                    actions.append(f"removed USER_MENTION_REQUIRED_KEY from deployment/{name}")

                # Reverte comando de crash injetado (POD_CRASHLOOP)
                cmd = c0.get("command") or []
                if any("fault-injection crash" in str(part) for part in cmd) and name == "user-service":
                    fallback_patch = json.dumps(
                        [
                            {
                                "op": "replace",
                                "path": "/spec/template/spec/containers/0/command",
                                "value": ["UserService"],
                            }
                        ]
                    )
                    run_kubectl(
                        [
                            "-n",
                            namespace,
                            "patch",
                            "deployment",
                            name,
                            "--type=json",
                            f"-p={fallback_patch}",
                        ],
                        timeout=20,
                    )
                    actions.append(f"restored UserService command on deployment/{name}")

    # 2. Higieniza TLS_REQUIRED em url-shorten-mongodb (ConfigMap, Deployment mount, Secret)
    tls_dirty = False
    cm_res = run_kubectl(["-n", namespace, "get", "configmap", "url-shorten-mongodb", "-o", "json"], timeout=15)
    if cm_res.returncode == 0:
        try:
            cur_conf = (json.loads(cm_res.stdout).get("data") or {}).get("mongod.conf", "")
        except Exception:
            cur_conf = ""
        low_conf = cur_conf.lower()
        if (
            "requiretls" in low_conf
            or "prefertls" in low_conf
            or "certificatekeyfile" in low_conf
            or "mode: disabled" not in low_conf
        ):
            clean_conf = _strip_tls_from_mongod_conf(cur_conf)
            cm_patch = json.dumps({"data": {"mongod.conf": clean_conf}})
            run_kubectl(
                [
                    "-n",
                    namespace,
                    "patch",
                    "configmap",
                    "url-shorten-mongodb",
                    "--type=merge",
                    f"-p={cm_patch}",
                ],
                timeout=20,
            )
            tls_dirty = True
            actions.append("restored configmap/url-shorten-mongodb to TLS disabled")

    if _remove_mongodb_tls_mount_if_present(namespace, "url-shorten-mongodb"):
        tls_dirty = True
        actions.append("removed mongodb-tls volume/mount from deployment/url-shorten-mongodb")

    sec_check = run_kubectl(["-n", namespace, "get", "secret", "mongodb-tls"], timeout=15)
    if sec_check.returncode == 0:
        run_kubectl(["-n", namespace, "delete", "secret", "mongodb-tls", "--ignore-not-found=true"], timeout=20)
        actions.append("deleted secret/mongodb-tls")

    if tls_dirty:
        restart_targets.extend(["url-shorten-mongodb", "url-shorten-service"])

    # 3. Higieniza WRONG_TARGET_PORT em service/text-service (targetPort baseline = 9090)
    svc_res = run_kubectl(["-n", namespace, "get", "service", "text-service", "-o", "json"], timeout=15)
    if svc_res.returncode == 0:
        try:
            ports = json.loads(svc_res.stdout).get("spec", {}).get("ports") or []
            if ports and ports[0].get("targetPort") != 9090:
                run_kubectl(
                    [
                        "-n",
                        namespace,
                        "patch",
                        "service",
                        "text-service",
                        "--type=json",
                        '-p=[{"op":"replace","path":"/spec/ports/0/targetPort","value":9090}]',
                    ],
                    timeout=20,
                )
                actions.append(f"restored service/text-service targetPort={ports[0].get('targetPort')}->9090")
        except Exception:
            pass

    # 4. Remove chave extra `required-feature-config` de configmap/user-mention-service
    um_cm_res = run_kubectl(["-n", namespace, "get", "configmap", "user-mention-service", "-o", "json"], timeout=15)
    if um_cm_res.returncode == 0:
        try:
            um_data = json.loads(um_cm_res.stdout).get("data") or {}
            if "required-feature-config" in um_data:
                run_kubectl(
                    [
                        "-n",
                        namespace,
                        "patch",
                        "configmap",
                        "user-mention-service",
                        "--type=json",
                        '-p=[{"op":"remove","path":"/data/required-feature-config"}]',
                    ],
                    timeout=20,
                )
                actions.append("removed required-feature-config from configmap/user-mention-service")
        except Exception:
            pass

    # 5. Remove NetworkPolicies residuais (`aiopslab-deny-*`)
    np_res = run_kubectl(["-n", namespace, "get", "networkpolicy", "-o", "json"], timeout=15)
    if np_res.returncode == 0:
        try:
            for item in json.loads(np_res.stdout).get("items", []):
                np_name = item.get("metadata", {}).get("name", "")
                if np_name.startswith("aiopslab-deny-"):
                    run_kubectl(
                        ["-n", namespace, "delete", "networkpolicy", np_name, "--ignore-not-found=true"],
                        timeout=20,
                    )
                    actions.append(f"deleted networkpolicy/{np_name}")
        except Exception:
            pass

    # 6. Remove NetworkChaos residuais (`aiopslab-delay-*`), se CRD existir
    nc_res = run_kubectl(["-n", namespace, "get", "networkchaos", "-o", "json"], timeout=15)
    if nc_res.returncode == 0:
        try:
            for item in json.loads(nc_res.stdout).get("items", []):
                nc_name = item.get("metadata", {}).get("name", "")
                if nc_name.startswith("aiopslab-delay-"):
                    run_kubectl(
                        ["-n", namespace, "delete", "networkchaos", nc_name, "--ignore-not-found=true"],
                        timeout=20,
                    )
                    actions.append(f"deleted networkchaos/{nc_name}")
        except Exception:
            pass

    # 7. Reinicia url-shorten-mongodb -> url-shorten-service se houve limpeza de TLS
    if "url-shorten-mongodb" in restart_targets:
        run_kubectl(["-n", namespace, "rollout", "restart", "deployment/url-shorten-mongodb"], timeout=20)
        _poll_pods_ready(namespace, ["url-shorten-mongodb"], timeout_seconds=timeout_seconds)
    if "url-shorten-service" in restart_targets:
        run_kubectl(["-n", namespace, "rollout", "restart", "deployment/url-shorten-service"], timeout=20)
        _poll_pods_ready(namespace, ["url-shorten-service"], timeout_seconds=timeout_seconds)

    # 8. Verificação global de saúde de todos os pods/deployments do namespace
    if not _poll_all_deployments_ready(namespace, timeout_seconds=timeout_seconds):
        raise RuntimeError(
            f"Namespace '{namespace}' não atingiu estado limpo/saudável após sanitização "
            f"(ações aplicadas: {actions})."
        )

    if actions:
        print(f"  [CLEANUP/{namespace}] Estado sanitizado: {', '.join(actions)}")
    return actions


def build_custom_aiopslab_problem_class(
    spec: ProblemSpec,
    aiopslab_cfg: AIOpsLabConfig,
) -> Any:
    """
    Constrói dinamicamente uma subclasse compatível com `DetectionTask` /
    `LocalizationTask` / `AnalysisTask` / `MitigationTask` do AIOpsLab para registro
    no `ProblemRegistry` sem alterar o código-fonte do pacote `aiopslab`.
    """
    ensure_aiopslab_config()
    from aiopslab.orchestrator.tasks import (  # type: ignore
        AnalysisTask,
        DetectionTask,
        LocalizationTask,
        MitigationTask,
    )

    base_map = {
        "detection": DetectionTask,
        "localization": LocalizationTask,
        "analysis": AnalysisTask,
        "mitigation": MitigationTask,
    }
    base_cls = base_map.get(spec.task_type, MitigationTask)
    ns = aiopslab_cfg.app_namespace
    target = spec.target_service
    stab_secs = aiopslab_cfg.stabilization_seconds

    class CustomSocialNetProblem(base_cls):  # type: ignore[misc, valid-type]
        def __init__(self) -> None:
            self.app = LocalSocialNetworkApp(aiopslab_cfg, REPO_ROOT)
            self.namespace = ns
            self.target_service = target
            self.faulty_service = target
            self.spec = spec
            self.revision_before: Optional[str] = None
            self.original_mongod_conf: Optional[str] = None
            self.original_target_port: int = 9090
            self.original_cm_data: Optional[Dict[str, str]] = None
            self.workload_runner: Optional[SocialNetWorkloadRunner] = None
            super().__init__(self.app)

        def _get_deployment_revision(self, deployment: str) -> Optional[str]:
            rev = run_kubectl(
                [
                    "-n",
                    self.namespace,
                    "get",
                    "deployment",
                    deployment,
                    "-o",
                    "jsonpath={.metadata.annotations.deployment\\.kubernetes\\.io/revision}",
                ]
            )
            return rev.stdout.strip() if rev.returncode == 0 and rev.stdout.strip() else None

        def start_workload(self) -> None:
            if spec.requires_workload:
                self.workload_runner = SocialNetWorkloadRunner(
                    namespace=self.namespace,
                    frontend_service=self.app.frontend_service,
                    frontend_port=self.app.frontend_port,
                    interval_seconds=0.5,
                )
                self.workload_runner.start(warmup_requests=4)

        def _stop_workload(self) -> None:
            if self.workload_runner is not None:
                self.workload_runner.stop()
                self.workload_runner = None

        def inject_fault(self) -> None:
            self.app.ensure_ready(target_service=self.target_service, dry_run=False)
            # Garante baseline 100% limpo ANTES de capturar snapshots ou injetar a nova falha
            sanitize_social_network_namespace(self.namespace, timeout_seconds=90.0)
            self.revision_before = self._get_deployment_revision(self.target_service)

            if spec.fault_type == "POD_CRASHLOOP":
                patch = json.dumps(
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
                run_kubectl(
                    [
                        "-n",
                        self.namespace,
                        "patch",
                        "deployment",
                        self.target_service,
                        "--type=json",
                        f"-p={patch}",
                    ]
                )

            elif spec.fault_type == "NETWORK_OUTAGE":
                np_manifest = json.dumps(
                    {
                        "apiVersion": "networking.k8s.io/v1",
                        "kind": "NetworkPolicy",
                        "metadata": {
                            "name": f"aiopslab-deny-{self.target_service}",
                            "namespace": self.namespace,
                        },
                        "spec": {
                            "podSelector": {"matchLabels": {"service": self.target_service}},
                            "policyTypes": ["Ingress", "Egress"],
                        },
                    }
                )
                _kubectl_apply_manifest(np_manifest)

            elif spec.fault_type == "TLS_REQUIRED":
                _ensure_mongodb_tls_secret(self.namespace)
                # Salva snapshot sanitizado do ConfigMap original (nunca preserva requireTLS)
                cm_res = run_kubectl(
                    ["-n", self.namespace, "get", "configmap", self.target_service, "-o", "json"]
                )
                orig_conf = ""
                if cm_res.returncode == 0:
                    cm_obj = json.loads(cm_res.stdout)
                    orig_conf = (cm_obj.get("data") or {}).get("mongod.conf", "")
                clean_orig = _strip_tls_from_mongod_conf(orig_conf)
                self.original_mongod_conf = clean_orig
                tls_conf = _inject_tls_into_mongod_conf(clean_orig)
                cm_patch = json.dumps({"data": {"mongod.conf": tls_conf}})
                run_kubectl(
                    [
                        "-n",
                        self.namespace,
                        "patch",
                        "configmap",
                        self.target_service,
                        "--type=merge",
                        f"-p={cm_patch}",
                    ]
                )

                # Monta o Secret mongodb-tls em /etc/tls no Deployment url-shorten-mongodb
                dep_res = run_kubectl(
                    ["-n", self.namespace, "get", "deployment", self.target_service, "-o", "json"]
                )
                if dep_res.returncode == 0:
                    dep_obj = json.loads(dep_res.stdout)
                    pod_spec = dep_obj["spec"]["template"]["spec"]
                    volumes = list(pod_spec.get("volumes") or [])
                    if not any(v.get("name") == "mongodb-tls" for v in volumes):
                        volumes.append(
                            {"name": "mongodb-tls", "secret": {"secretName": "mongodb-tls"}}
                        )
                    containers = pod_spec.get("containers") or []
                    if containers:
                        mounts = list(containers[0].get("volumeMounts") or [])
                        if not any(m.get("name") == "mongodb-tls" for m in mounts):
                            mounts.append(
                                {
                                    "name": "mongodb-tls",
                                    "mountPath": "/etc/tls",
                                    "readOnly": True,
                                }
                            )
                        dep_patch = json.dumps(
                            {
                                "spec": {
                                    "template": {
                                        "spec": {
                                            "volumes": volumes,
                                            "containers": [
                                                {
                                                    "name": containers[0]["name"],
                                                    "volumeMounts": mounts,
                                                }
                                            ],
                                        }
                                    }
                                }
                            }
                        )
                        run_kubectl(
                            [
                                "-n",
                                self.namespace,
                                "patch",
                                "deployment",
                                self.target_service,
                                "--type=strategic",
                                f"-p={dep_patch}",
                            ]
                        )

                run_kubectl(
                    ["-n", self.namespace, "rollout", "restart", f"deployment/{self.target_service}"]
                )
                _poll_pods_ready(self.namespace, [self.target_service], timeout_seconds=60.0)
                run_kubectl(
                    ["-n", self.namespace, "rollout", "restart", "deployment/url-shorten-service"]
                )

            elif spec.fault_type == "WRONG_TARGET_PORT":
                svc_res = run_kubectl(
                    ["-n", self.namespace, "get", "service", self.target_service, "-o", "json"]
                )
                if svc_res.returncode == 0:
                    svc_obj = json.loads(svc_res.stdout)
                    ports = svc_obj.get("spec", {}).get("ports") or []
                    if ports and isinstance(ports[0].get("targetPort"), int):
                        cur_port = int(ports[0]["targetPort"])
                        self.original_target_port = 9090 if cur_port == 9999 else cur_port
                port_patch = json.dumps(
                    [{"op": "replace", "path": "/spec/ports/0/targetPort", "value": 9999}]
                )
                run_kubectl(
                    [
                        "-n",
                        self.namespace,
                        "patch",
                        "service",
                        self.target_service,
                        "--type=json",
                        f"-p={port_patch}",
                    ]
                )

            elif spec.fault_type == "MISSING_NODE":
                node_patch = json.dumps(
                    {
                        "spec": {
                            "template": {
                                "spec": {
                                    "nodeSelector": {
                                        "kubernetes.io/hostname": "extra-node"
                                    }
                                }
                            }
                        }
                    }
                )
                run_kubectl(
                    [
                        "-n",
                        self.namespace,
                        "patch",
                        "deployment",
                        self.target_service,
                        "--type=strategic",
                        f"-p={node_patch}",
                    ]
                )

            elif spec.fault_type == "NETWORK_DELAY":
                _ensure_chaos_mesh_installed()
                chaos_manifest = json.dumps(
                    {
                        "apiVersion": "chaos-mesh.org/v1alpha1",
                        "kind": "NetworkChaos",
                        "metadata": {
                            "name": f"aiopslab-delay-{self.target_service}",
                            "namespace": self.namespace,
                        },
                        "spec": {
                            "action": "delay",
                            "mode": "all",
                            "duration": "300s",
                            "selector": {
                                "namespaces": [self.namespace],
                                "labelSelectors": {"service": self.target_service},
                            },
                            "delay": {
                                "latency": "2000ms",
                                "correlation": "100",
                                "jitter": "0ms",
                            },
                        },
                    }
                )
                res = _kubectl_apply_manifest(chaos_manifest)
                if res.returncode != 0:
                    raise RuntimeError(
                        f"Falha ao aplicar NetworkChaos para {self.target_service}: {res.stderr.strip()}"
                    )

            elif spec.fault_type == "MISSING_CONFIGMAP_KEY":
                cm_res = run_kubectl(
                    ["-n", self.namespace, "get", "configmap", self.target_service, "-o", "json"]
                )
                if cm_res.returncode == 0:
                    cm_data = dict(json.loads(cm_res.stdout).get("data") or {})
                    cm_data.pop("required-feature-config", None)
                    self.original_cm_data = cm_data

                dep_res = run_kubectl(
                    ["-n", self.namespace, "get", "deployment", self.target_service, "-o", "json"]
                )
                if dep_res.returncode == 0:
                    dep_obj = json.loads(dep_res.stdout)
                    containers = dep_obj["spec"]["template"]["spec"].get("containers") or []
                    if containers:
                        env_list = [
                            e
                            for e in (containers[0].get("env") or [])
                            if e.get("name") != "USER_MENTION_REQUIRED_KEY"
                        ]
                        env_list.append(
                            {
                                "name": "USER_MENTION_REQUIRED_KEY",
                                "valueFrom": {
                                    "configMapKeyRef": {
                                        "name": self.target_service,
                                        "key": "required-feature-config",
                                        "optional": False,
                                    }
                                },
                            }
                        )
                        env_patch = json.dumps(
                            {
                                "spec": {
                                    "template": {
                                        "spec": {
                                            "containers": [
                                                {
                                                    "name": containers[0]["name"],
                                                    "env": env_list,
                                                }
                                            ]
                                        }
                                    }
                                }
                            }
                        )
                        run_kubectl(
                            [
                                "-n",
                                self.namespace,
                                "patch",
                                "deployment",
                                self.target_service,
                                "--type=strategic",
                                f"-p={env_patch}",
                            ]
                        )

            if stab_secs > 0:
                time.sleep(stab_secs)

        def recover_fault(self) -> None:
            self._stop_workload()

            if spec.fault_type == "POD_CRASHLOOP":
                args = [
                    "-n",
                    self.namespace,
                    "rollout",
                    "undo",
                    f"deployment/{self.target_service}",
                ]
                if self.revision_before:
                    args.append(f"--to-revision={self.revision_before}")
                run_kubectl(args, timeout=60)
                if not _poll_pods_ready(self.namespace, [self.target_service], timeout_seconds=90.0):
                    if self.target_service == "user-service":
                        fallback_patch = json.dumps(
                            [
                                {
                                    "op": "replace",
                                    "path": "/spec/template/spec/containers/0/command",
                                    "value": ["UserService"],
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
                                f"-p={fallback_patch}",
                            ]
                        )
                        _poll_pods_ready(self.namespace, [self.target_service], timeout_seconds=90.0)

            elif spec.fault_type == "NETWORK_OUTAGE":
                run_kubectl(
                    [
                        "-n",
                        self.namespace,
                        "delete",
                        "networkpolicy",
                        f"aiopslab-deny-{self.target_service}",
                        "--ignore-not-found=true",
                    ]
                )

            elif spec.fault_type == "TLS_REQUIRED":
                # Restaura ConfigMap limpo (sempre com TLS desabilitado, nunca requireTLS)
                restored_conf = _strip_tls_from_mongod_conf(self.original_mongod_conf or "")
                cm_patch = json.dumps({"data": {"mongod.conf": restored_conf}})
                run_kubectl(
                    [
                        "-n",
                        self.namespace,
                        "patch",
                        "configmap",
                        self.target_service,
                        "--type=merge",
                        f"-p={cm_patch}",
                    ]
                )
                # Remove explicitamente o volume/mount `mongodb-tls` e o Secret
                run_kubectl(
                    ["-n", self.namespace, "rollout", "resume", f"deployment/{self.target_service}"],
                    timeout=20,
                )
                run_kubectl(
                    ["-n", self.namespace, "rollout", "resume", "deployment/url-shorten-service"],
                    timeout=20,
                )
                _remove_mongodb_tls_mount_if_present(self.namespace, self.target_service)
                run_kubectl(
                    [
                        "-n",
                        self.namespace,
                        "delete",
                        "secret",
                        "mongodb-tls",
                        "--ignore-not-found=true",
                    ],
                    timeout=20,
                )
                run_kubectl(
                    ["-n", self.namespace, "rollout", "restart", f"deployment/{self.target_service}"]
                )
                _poll_pods_ready(self.namespace, [self.target_service], timeout_seconds=90.0)
                run_kubectl(
                    ["-n", self.namespace, "rollout", "restart", "deployment/url-shorten-service"]
                )
                _poll_pods_ready(self.namespace, ["url-shorten-service"], timeout_seconds=90.0)

            elif spec.fault_type == "WRONG_TARGET_PORT":
                port_patch = json.dumps(
                    [
                        {
                            "op": "replace",
                            "path": "/spec/ports/0/targetPort",
                            "value": self.original_target_port,
                        }
                    ]
                )
                run_kubectl(
                    [
                        "-n",
                        self.namespace,
                        "patch",
                        "service",
                        self.target_service,
                        "--type=json",
                        f"-p={port_patch}",
                    ]
                )

            elif spec.fault_type == "MISSING_NODE":
                remove_patch = json.dumps(
                    [{"op": "remove", "path": "/spec/template/spec/nodeSelector"}]
                )
                res = run_kubectl(
                    [
                        "-n",
                        self.namespace,
                        "patch",
                        "deployment",
                        self.target_service,
                        "--type=json",
                        f"-p={remove_patch}",
                    ]
                )
                if res.returncode != 0 and self.revision_before:
                    run_kubectl(
                        [
                            "-n",
                            self.namespace,
                            "rollout",
                            "undo",
                            f"deployment/{self.target_service}",
                            f"--to-revision={self.revision_before}",
                        ],
                        timeout=60,
                    )
                _poll_pods_ready(self.namespace, [self.target_service], timeout_seconds=90.0)

            elif spec.fault_type == "NETWORK_DELAY":
                run_kubectl(
                    [
                        "-n",
                        self.namespace,
                        "delete",
                        "networkchaos",
                        f"aiopslab-delay-{self.target_service}",
                        "--ignore-not-found=true",
                    ]
                )

            elif spec.fault_type == "MISSING_CONFIGMAP_KEY":
                if self.original_cm_data is not None:
                    # Restaura ConfigMap original caso o agente tenha adicionado chave durante mitigação
                    cm_obj = {
                        "apiVersion": "v1",
                        "kind": "ConfigMap",
                        "metadata": {
                            "name": self.target_service,
                            "namespace": self.namespace,
                        },
                        "data": self.original_cm_data,
                    }
                    _kubectl_apply_manifest(json.dumps(cm_obj))

                # Remove variável de ambiente injetada do Deployment
                dep_res = run_kubectl(
                    ["-n", self.namespace, "get", "deployment", self.target_service, "-o", "json"]
                )
                if dep_res.returncode == 0:
                    dep_obj = json.loads(dep_res.stdout)
                    containers = dep_obj["spec"]["template"]["spec"].get("containers") or []
                    if containers:
                        clean_env = [
                            e
                            for e in (containers[0].get("env") or [])
                            if e.get("name") != "USER_MENTION_REQUIRED_KEY"
                        ]
                        patch_ops = [
                            {
                                "op": "replace" if clean_env else "remove",
                                "path": "/spec/template/spec/containers/0/env",
                                **({"value": clean_env} if clean_env else {}),
                            }
                        ]
                        if containers[0].get("env") is not None:
                            run_kubectl(
                                [
                                    "-n",
                                    self.namespace,
                                    "patch",
                                    "deployment",
                                    self.target_service,
                                    "--type=json",
                                    f"-p={json.dumps(patch_ops)}",
                                ]
                            )
                _poll_pods_ready(self.namespace, [self.target_service], timeout_seconds=90.0)

            # Sanitização global pós-rodada: reverte qualquer mutação colateral do agente
            # (ex.: rollout pause, escala alterada, falhas residuais) e valida todos os pods Ready.
            sanitize_social_network_namespace(self.namespace, timeout_seconds=90.0)

        def _is_service_healthy(self) -> bool:
            if spec.fault_type == "NETWORK_OUTAGE":
                res = run_kubectl(
                    [
                        "-n",
                        self.namespace,
                        "get",
                        "networkpolicy",
                        f"aiopslab-deny-{self.target_service}",
                    ]
                )
                return res.returncode != 0

            if spec.fault_type == "WRONG_TARGET_PORT":
                res = run_kubectl(
                    ["-n", self.namespace, "get", "service", self.target_service, "-o", "json"]
                )
                if res.returncode != 0:
                    return False
                try:
                    ports = json.loads(res.stdout).get("spec", {}).get("ports") or []
                    if not ports or ports[0].get("targetPort") != self.original_target_port:
                        return False
                except Exception:
                    return False
                return _poll_pods_ready(self.namespace, [self.target_service], timeout_seconds=30.0)

            if spec.fault_type == "MISSING_NODE":
                res = run_kubectl(
                    ["-n", self.namespace, "get", "deployment", self.target_service, "-o", "json"]
                )
                if res.returncode == 0:
                    try:
                        ns_sel = (
                            json.loads(res.stdout)
                            .get("spec", {})
                            .get("template", {})
                            .get("spec", {})
                            .get("nodeSelector")
                            or {}
                        )
                        if ns_sel.get("kubernetes.io/hostname") == "extra-node":
                            return False
                    except Exception:
                        pass
                return _poll_pods_ready(self.namespace, [self.target_service], timeout_seconds=45.0)

            if spec.fault_type == "NETWORK_DELAY":
                res = run_kubectl(
                    [
                        "-n",
                        self.namespace,
                        "get",
                        "networkchaos",
                        f"aiopslab-delay-{self.target_service}",
                    ]
                )
                if res.returncode == 0:
                    return False
                return _poll_pods_ready(self.namespace, [self.target_service], timeout_seconds=30.0)

            if spec.fault_type == "TLS_REQUIRED":
                cm_res = run_kubectl(
                    ["-n", self.namespace, "get", "configmap", self.target_service, "-o", "json"]
                )
                if cm_res.returncode == 0:
                    try:
                        conf_text = (json.loads(cm_res.stdout).get("data") or {}).get(
                            "mongod.conf", ""
                        )
                        if "requiretls" in conf_text.lower():
                            return False
                    except Exception:
                        pass
                return _poll_pods_ready(
                    self.namespace,
                    [self.target_service, "url-shorten-service"],
                    timeout_seconds=45.0,
                )

            # POD_CRASHLOOP / MISSING_CONFIGMAP_KEY e fallback genérico
            return _poll_pods_ready(self.namespace, [self.target_service], timeout_seconds=45.0)

        def eval(self, soln: Any, trace: Any, duration: float) -> Dict[str, Any]:
            if spec.task_type == "detection":
                ans = str(soln or "").strip().lower()
                ok = ans in {"yes", "true", "sim"}
                self.add_result("Detection Accuracy", "Correct" if ok else "Incorrect")
                self.add_result("success", ok)
                super().eval(soln, trace, duration)
                return self.results

            if spec.task_type == "localization":
                if isinstance(soln, (list, tuple, set)):
                    submitted_list = [str(x).strip().lower() for x in soln if str(x).strip()]
                elif soln is not None and str(soln).strip():
                    submitted_list = [str(soln).strip().lower()]
                else:
                    submitted_list = []

                target_low = self.target_service.lower()
                is_exact = submitted_list == [target_low]
                is_sub = target_low in submitted_list or any(
                    target_low in item for item in submitted_list
                )
                if is_exact:
                    accuracy = 100.0
                elif is_sub and submitted_list:
                    accuracy = round((1.0 / len(submitted_list)) * 100.0, 2)
                else:
                    accuracy = 0.0

                ok = is_exact or (is_sub and len(submitted_list) == 1)
                self.add_result("Localization Accuracy", accuracy)
                self.add_result("is_subset", is_sub)
                self.add_result("success", ok)

                if spec.symptom_services:
                    sym_hit = any(
                        sym.lower() in item
                        for sym in spec.symptom_services
                        for item in submitted_list
                    )
                    self.add_result("symptom_service_hit", sym_hit)

                super().eval(soln, trace, duration)  # Registra "TTL" + common_eval
                return self.results

            if spec.task_type == "analysis":
                if isinstance(soln, dict):
                    prov_sys = str(soln.get("system_level", "")).strip().lower()
                    prov_flt = str(soln.get("fault_type", "")).strip().lower()
                    sys_ok = prov_sys == spec.expected_system_level.strip().lower()
                    flt_ok = prov_flt == spec.expected_fault_type.strip().lower()
                    self.add_result("system_level_correct", sys_ok)
                    self.add_result("fault_type_correct", flt_ok)
                    self.add_result("success", sys_ok and flt_ok)
                else:
                    self.add_result("system_level_correct", False)
                    self.add_result("fault_type_correct", False)
                    self.add_result("success", False)
                super().eval(soln, trace, duration)  # Registra "TTA" + common_eval
                return self.results

            ok = self._is_service_healthy()
            self.add_result("success", ok)
            super().eval(soln, trace, duration)  # Registra "TTM" + common_eval
            return self.results

    CustomSocialNetProblem.__name__ = f"Custom_{spec.problem_id.replace('-', '_')}"
    return CustomSocialNetProblem
