"""Wrapper que executa comandos equivalentes ao korrel8rcli com enforcement de max_objects."""

from __future__ import annotations

import datetime
import json
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from ..chaos.krkn_runner import run_kubectl
from ..config import Korrel8rConfig


class Korrel8rCLIWrapper:
    """
    Executa operações de correlação equivalentes ao `korrel8rcli` (`neighbours`,
    `goals`, `objects`, `list-goals`), aplicando estritamente o limite experimental
    `max_objects_per_query` tanto no constraint da API quanto no pós-processamento.
    """

    def __init__(
        self,
        config: Korrel8rConfig,
        max_objects_per_query: Optional[int] = None,
        dry_run: bool = False,
    ):
        self.config = config
        self.max_objects_per_query: int = (
            max_objects_per_query
            if max_objects_per_query is not None
            else config.default_object_limit
        )
        self.dry_run = dry_run
        self.domains_traversed: Set[str] = set()
        self.executed_commands: List[str] = []

    def _record_domain_from_class(self, class_or_query: str) -> None:
        if not class_or_query:
            return
        domain = class_or_query.split(":")[0].strip()
        if domain in {"k8s", "trace", "log", "metric", "alert", "netflow", "incident"}:
            self.domains_traversed.add(domain)

    def _build_constraint(self) -> Dict[str, Any]:
        now = datetime.datetime.now(datetime.timezone.utc)
        start = now - datetime.timedelta(minutes=self.config.since_minutes)
        return {
            "start": start.isoformat().replace("+00:00", "Z"),
            "end": now.isoformat().replace("+00:00", "Z"),
            "limit": self.max_objects_per_query,
        }

    def _http_or_k8s_get(self, path_with_query: str) -> Any:
        url = f"{self.config.endpoint.rstrip('/')}/api/v1alpha1{path_with_query}"
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.config.timeout_seconds) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else []
        except Exception:
            # Fallback para kubectl get --raw via K8s Service Proxy
            proxy_url = f"{self.config.k8s_proxy_path.rstrip('/')}{path_with_query}"
            res = run_kubectl(["get", "--raw", proxy_url], timeout=self.config.timeout_seconds)
            if res.returncode == 0 and res.stdout.strip():
                try:
                    return json.loads(res.stdout)
                except Exception:
                    return {"raw": res.stdout}
            raise RuntimeError(
                f"Falha ao consultar Korrel8r GET {path_with_query}: {res.stderr.strip()}"
            )

    def _http_or_k8s_post(self, path_with_query: str, body: Dict[str, Any]) -> Any:
        url = f"{self.config.endpoint.rstrip('/')}/api/v1alpha1{path_with_query}"
        payload = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self.config.timeout_seconds) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else {}
        except Exception:
            # Fallback para kubectl create --raw via K8s Service Proxy
            proxy_url = f"{self.config.k8s_proxy_path.rstrip('/')}{path_with_query}"
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".json", delete=False, encoding="utf-8"
            ) as tmp:
                json.dump(body, tmp)
                tmp_path = tmp.name
            try:
                res = run_kubectl(
                    ["create", "--raw", proxy_url, "-f", tmp_path],
                    timeout=self.config.timeout_seconds,
                )
                if res.returncode == 0 and res.stdout.strip():
                    return json.loads(res.stdout)
                raise RuntimeError(
                    f"Falha ao consultar Korrel8r POST {path_with_query}: {res.stderr.strip()}"
                )
            finally:
                Path(tmp_path).unlink(missing_ok=True)

    def _enforce_graph_limits(self, graph: Dict[str, Any]) -> Dict[str, Any]:
        """Aplica o teto `max_objects_per_query` aos nós e queries do grafo e registra domínios."""
        if not isinstance(graph, dict):
            return {"nodes": [], "edges": []}

        nodes = graph.get("nodes") or []
        edges = graph.get("edges") or []

        trimmed_nodes = []
        for node in nodes[: self.max_objects_per_query]:
            cls_name = node.get("class", "")
            self._record_domain_from_class(cls_name)
            queries = node.get("queries") or []
            capped_queries = []
            for q in queries[: self.max_objects_per_query]:
                q_str = q.get("query", "")
                self._record_domain_from_class(q_str)
                q_count = q.get("count", 0)
                capped_queries.append(
                    {
                        "query": q_str,
                        "count": min(q_count, self.max_objects_per_query)
                        if isinstance(q_count, int)
                        else q_count,
                        "original_count": q_count,
                    }
                )
            trimmed_nodes.append(
                {
                    "class": cls_name,
                    "count": min(node.get("count", 0), self.max_objects_per_query)
                    if isinstance(node.get("count"), int)
                    else node.get("count", 0),
                    "queries": capped_queries,
                }
            )

        trimmed_edges = []
        for edge in edges[: self.max_objects_per_query * 2]:
            self._record_domain_from_class(edge.get("start", ""))
            self._record_domain_from_class(edge.get("goal", ""))
            trimmed_edges.append(
                {
                    "start": edge.get("start"),
                    "goal": edge.get("goal"),
                    "rules": edge.get("rules", [])[:5],
                }
            )

        return {
            "korrel8r_object_limit": self.max_objects_per_query,
            "nodes_returned": len(trimmed_nodes),
            "total_nodes_found": len(nodes),
            "nodes": trimmed_nodes,
            "edges": trimmed_edges,
        }

    def neighbours(self, query: str, depth: int = 2) -> Dict[str, Any]:
        """Equivalente a: korrel8rcli neighbours -q '<query>' -d <depth> --limit <N>"""
        self._record_domain_from_class(query)
        cli_equiv = (
            f"korrel8rcli neighbours -q '{query}' -d {depth} "
            f"--limit {self.max_objects_per_query} -o json"
        )
        self.executed_commands.append(cli_equiv)

        if self.dry_run:
            mock_graph = {
                "nodes": [
                    {
                        "class": "k8s:Deployment.v1.apps",
                        "count": 1,
                        "queries": [{"query": query, "count": 1}],
                    },
                    {
                        "class": "k8s:Pod.v1",
                        "count": 1,
                        "queries": [
                            {
                                "query": 'k8s:Pod.v1:{"namespace":"default","labels":{"service":"user-service"}}',
                                "count": 1,
                            }
                        ],
                    },
                    {
                        "class": "log:infrastructure",
                        "count": 15,
                        "queries": [
                            {
                                "query": 'log:infrastructure:{"namespace":"default","labels":{"service":"user-service"}}',
                                "count": 15,
                            }
                        ],
                    },
                    {
                        "class": "alert:alert",
                        "count": 2,
                        "queries": [
                            {
                                "query": 'alert:alert:{"namespace":"default","pod":"user-service"}',
                                "count": 2,
                            }
                        ],
                    },
                ],
                "edges": [
                    {"start": "k8s:Deployment.v1.apps", "goal": "k8s:Pod.v1"},
                    {"start": "k8s:Pod.v1", "goal": "log:infrastructure"},
                    {"start": "k8s:Pod.v1", "goal": "alert:alert"},
                ],
            }
            res = self._enforce_graph_limits(mock_graph)
            res["cli_command"] = cli_equiv
            return res

        body = {
            "start": {
                "queries": [query],
                "constraint": self._build_constraint(),
            },
            "depth": int(depth),
        }
        raw_graph = self._http_or_k8s_post(
            "/graphs/neighbors?rules=true&errors=true", body
        )
        res = self._enforce_graph_limits(raw_graph)
        res["cli_command"] = cli_equiv
        return res

    def goals(self, query: str, goal_classes: List[str]) -> Dict[str, Any]:
        """Equivalente a: korrel8rcli goals <goals...> -q '<query>' --limit <N>"""
        self._record_domain_from_class(query)
        for g in goal_classes:
            self._record_domain_from_class(g)

        goals_str = " ".join(goal_classes)
        cli_equiv = (
            f"korrel8rcli goals {goals_str} -q '{query}' "
            f"--limit {self.max_objects_per_query} -o json"
        )
        self.executed_commands.append(cli_equiv)

        if self.dry_run:
            mock_graph = {
                "nodes": [
                    {
                        "class": query.split(":")[0] + ":" + query.split(":")[1]
                        if ":" in query
                        else "k8s:Deployment.v1.apps",
                        "count": 1,
                        "queries": [{"query": query, "count": 1}],
                    }
                ]
                + [
                    {
                        "class": g,
                        "count": 10,
                        "queries": [
                            {
                                "query": f'{g}:{{"namespace":"default","service":"user-service"}}',
                                "count": 10,
                            }
                        ],
                    }
                    for g in goal_classes
                ],
                "edges": [
                    {"start": "k8s:Pod.v1", "goal": g} for g in goal_classes
                ],
            }
            res = self._enforce_graph_limits(mock_graph)
            res["cli_command"] = cli_equiv
            return res

        body = {
            "start": {
                "queries": [query],
                "constraint": self._build_constraint(),
            },
            "goals": goal_classes,
        }
        raw_graph = self._http_or_k8s_post(
            "/graphs/goals?rules=true&errors=true", body
        )
        res = self._enforce_graph_limits(raw_graph)
        res["cli_command"] = cli_equiv
        return res

    def objects(self, query: str) -> Dict[str, Any]:
        """Equivalente a: korrel8rcli objects '<query>' --limit <N>"""
        self._record_domain_from_class(query)
        cli_equiv = (
            f"korrel8rcli objects '{query}' "
            f"--limit {self.max_objects_per_query} -o json"
        )
        self.executed_commands.append(cli_equiv)

        if self.dry_run:
            simulated_items = [
                {
                    "index": i + 1,
                    "query": query,
                    "message": (
                        "[CRITICAL] user-service fault-injection crash; container exited with code 1 (CrashLoopBackOff)"
                        if i == 0
                        else f"Sample correlated object #{i + 1} for {query}"
                    ),
                }
                for i in range(50)
            ]
            capped = simulated_items[: self.max_objects_per_query]
            return {
                "cli_command": cli_equiv,
                "korrel8r_object_limit": self.max_objects_per_query,
                "objects_returned": len(capped),
                "objects": capped,
            }

        constraint = self._build_constraint()
        params = urllib.parse.urlencode(
            {
                "query": query,
                "constraint.start": constraint["start"],
                "constraint.end": constraint["end"],
                "constraint.limit": str(self.max_objects_per_query),
            }
        )
        raw_objs = self._http_or_k8s_get(f"/objects?{params}")
        obj_list = raw_objs if isinstance(raw_objs, list) else [raw_objs]
        # Enforcement estrito do limite de objetos:
        capped_objs = obj_list[: self.max_objects_per_query]
        return {
            "cli_command": cli_equiv,
            "korrel8r_object_limit": self.max_objects_per_query,
            "objects_returned": len(capped_objs),
            "objects": capped_objs,
        }

    def list_goals(self, query: str, goal_classes: List[str]) -> Dict[str, Any]:
        """Equivalente a: korrel8rcli list-goals <goals...> -q '<query>'"""
        self._record_domain_from_class(query)
        for g in goal_classes:
            self._record_domain_from_class(g)

        goals_str = " ".join(goal_classes)
        cli_equiv = f"korrel8rcli list-goals {goals_str} -q '{query}'"
        self.executed_commands.append(cli_equiv)

        if self.dry_run:
            return {
                "cli_command": cli_equiv,
                "reachable_goals": goal_classes[: self.max_objects_per_query],
            }

        body = {
            "start": {
                "queries": [query],
                "constraint": self._build_constraint(),
            },
            "goals": goal_classes,
        }
        raw_list = self._http_or_k8s_post("/lists/goals", body)
        items = raw_list if isinstance(raw_list, list) else [raw_list]
        return {
            "cli_command": cli_equiv,
            "reachable_goals": items[: self.max_objects_per_query],
        }

    def k8s_describe(
        self, kind: str, name: str, namespace: str = "default"
    ) -> Dict[str, Any]:
        """Inspeciona detalhes e eventos de um recurso Kubernetes."""
        self.domains_traversed.add("k8s")
        cmd_str = f"kubectl -n {namespace} describe {kind} {name}"
        self.executed_commands.append(cmd_str)

        if self.dry_run:
            return {
                "command": cmd_str,
                "output": (
                    f"Name: {name}\nNamespace: {namespace}\n"
                    "State: Waiting (Reason: CrashLoopBackOff)\n"
                    "Last State: Terminated (Reason: Error, Exit Code: 1)\n"
                    "Command: sh -c \"echo '[CRITICAL] user-service fault-injection crash'; sleep 5; exit 1\""
                ),
            }

        res = run_kubectl(["-n", namespace, "describe", kind, name], timeout=30)
        # Trunca saída extensa para preservar janela de contexto
        output = res.stdout if res.returncode == 0 else res.stderr
        lines = output.splitlines()
        if len(lines) > 80:
            output = "\n".join(lines[:40] + ["... [truncated] ..."] + lines[-40:])
        return {
            "command": cmd_str,
            "returncode": res.returncode,
            "output": output,
        }

    def k8s_remediate(
        self,
        action: str,
        target_resource: str,
        namespace: str = "default",
        parameters: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Executa uma ação de remediação sancionada no cluster Kubernetes.
        Ações suportadas:
          - rollout_undo: Reverte deployment para revisão anterior saudável
          - rollout_restart: Reinicia pods de um deployment
          - patch_deployment: Aplica patch JSON no deployment
          - delete_networkpolicy: Remove NetworkPolicy bloqueando tráfego
        """
        params = parameters or {}
        if self.dry_run:
            cmd_str = f"[DRY-RUN] k8s_remediate({action}, target={target_resource}, ns={namespace})"
            self.executed_commands.append(cmd_str)
            return {
                "action": action,
                "target_resource": target_resource,
                "namespace": namespace,
                "success": True,
                "output": f"Remediation '{action}' applied successfully to {target_resource}.",
            }

        target_clean = target_resource.replace("deployment/", "").replace("deploy/", "")

        if action == "rollout_undo":
            args = ["-n", namespace, "rollout", "undo", f"deployment/{target_clean}"]
            if "to_revision" in params:
                args.append(f"--to-revision={params['to_revision']}")
        elif action == "rollout_restart":
            args = ["-n", namespace, "rollout", "restart", f"deployment/{target_clean}"]
        elif action == "patch_deployment":
            patch_json = params.get("patch_json")
            if isinstance(patch_json, (dict, list)):
                patch_str = json.dumps(patch_json)
            else:
                patch_str = str(patch_json or '[{"op":"replace","path":"/spec/template/spec/containers/0/command","value":["UserService"]}]')
            args = [
                "-n",
                namespace,
                "patch",
                "deployment",
                target_clean,
                "--type=json",
                f"-p={patch_str}",
            ]
        elif action == "delete_networkpolicy":
            args = ["-n", namespace, "delete", "networkpolicy", target_clean]
        else:
            return {
                "action": action,
                "target_resource": target_resource,
                "success": False,
                "error": (
                    f"Ação '{action}' desconhecida. Use: rollout_undo, "
                    "rollout_restart, patch_deployment ou delete_networkpolicy."
                ),
            }

        self.executed_commands.append("kubectl " + " ".join(args))
        res = run_kubectl(args, timeout=60)
        return {
            "action": action,
            "target_resource": target_resource,
            "namespace": namespace,
            "success": res.returncode == 0,
            "returncode": res.returncode,
            "output": res.stdout.strip() or res.stderr.strip(),
        }

