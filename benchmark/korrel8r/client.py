"""Cliente Korrel8r (API REST + fallback kubectl proxy) com enforcement estrito de --limit."""

from __future__ import annotations

import datetime
import json
import subprocess
import tempfile
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from ..config import Korrel8rConfig


@dataclass
class CommandResult:
    command: List[str]
    returncode: int
    stdout: str
    stderr: str


def run_kubectl(
    args: List[str],
    timeout: int = 30,
    dry_run: bool = False,
) -> CommandResult:
    """Executa kubectl com captura de saída e suporte a modo simulado."""
    cmd = ["kubectl", *args]
    if dry_run:
        return CommandResult(
            command=cmd,
            returncode=0,
            stdout=f"[DRY-RUN] {' '.join(cmd)}",
            stderr="",
        )
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    return CommandResult(
        command=cmd,
        returncode=proc.returncode,
        stdout=proc.stdout,
        stderr=proc.stderr,
    )


class Korrel8rClient:
    """
    Executa operações de correlação equivalentes ao `korrel8rcli` (`neighbours`,
    `goals`, `objects`, `list-goals`), aplicando estritamente o limite experimental
    `max_objects_per_query` tanto no constraint da API quanto no pós-processamento.
    """

    def __init__(
        self,
        config: Korrel8rConfig,
        max_objects_per_query: Optional[int] = None,
        window_seconds: Optional[int] = None,
        fixed_depth: Optional[int] = None,
        app_namespace: str = "test-social-network",
        dry_run: bool = False,
    ):
        self.config = config
        self.max_objects_per_query: int = (
            max_objects_per_query
            if max_objects_per_query is not None
            else config.default_object_limit
        )
        self.window_seconds: int = (
            int(window_seconds)
            if window_seconds is not None
            else int(getattr(config, "window_seconds", config.since_minutes * 60))
        )
        self.fixed_depth: Optional[int] = (
            int(fixed_depth) if fixed_depth is not None else None
        )
        self.app_namespace = app_namespace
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
        start = now - datetime.timedelta(seconds=self.window_seconds)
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
            proxy_url = f"{self.config.k8s_proxy_path.rstrip('/')}{path_with_query}"
            res = run_kubectl(
                ["get", "--raw", proxy_url], timeout=self.config.timeout_seconds
            )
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
            "korrel8r_window_seconds": self.window_seconds,
            "nodes_returned": len(trimmed_nodes),
            "total_nodes_found": len(nodes),
            "nodes": trimmed_nodes,
            "edges": trimmed_edges,
        }

    def neighbours(self, query: str, depth: Optional[int] = None) -> Dict[str, Any]:
        """Equivalente a: korrel8rcli neighbours -q '<query>' -d <depth> --limit <N> --since <W>s"""
        effective_depth = (
            self.fixed_depth
            if self.fixed_depth is not None
            else int(depth if depth is not None else self.config.default_depth)
        )
        self._record_domain_from_class(query)
        cli_equiv = (
            f"korrel8rcli neighbours -q '{query}' -d {effective_depth} "
            f"--limit {self.max_objects_per_query} --since {self.window_seconds}s -o json"
        )
        self.executed_commands.append(cli_equiv)

        if self.dry_run:
            ns = self.app_namespace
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
                                "query": f'k8s:Pod.v1:{{"namespace":"{ns}","labels":{{"service":"user-service"}}}}',
                                "count": 1,
                            }
                        ],
                    },
                    {
                        "class": "log:infrastructure",
                        "count": 15,
                        "queries": [
                            {
                                "query": f'log:infrastructure:{{"namespace":"{ns}","labels":{{"service":"user-service"}}}}',
                                "count": 15,
                            }
                        ],
                    },
                    {
                        "class": "alert:alert",
                        "count": 2,
                        "queries": [
                            {
                                "query": f'alert:alert:{{"namespace":"{ns}","pod":"user-service"}}',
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
            res["korrel8r_depth"] = effective_depth
            res["cli_command"] = cli_equiv
            return res

        body = {
            "start": {
                "queries": [query],
                "constraint": self._build_constraint(),
            },
            "depth": int(effective_depth),
        }
        raw_graph = self._http_or_k8s_post(
            "/graphs/neighbors?rules=true&errors=true", body
        )
        res = self._enforce_graph_limits(raw_graph)
        res["korrel8r_depth"] = effective_depth
        res["cli_command"] = cli_equiv
        return res

    def goals(self, query: str, goal_classes: List[str]) -> Dict[str, Any]:
        """Equivalente a: korrel8rcli goals <goals...> -q '<query>' --limit <N> --since <W>s"""
        self._record_domain_from_class(query)
        for g in goal_classes:
            self._record_domain_from_class(g)

        goals_str = " ".join(goal_classes)
        cli_equiv = (
            f"korrel8rcli goals {goals_str} -q '{query}' "
            f"--limit {self.max_objects_per_query} --since {self.window_seconds}s -o json"
        )
        self.executed_commands.append(cli_equiv)

        if self.dry_run:
            ns = self.app_namespace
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
                                "query": f'{g}:{{"namespace":"{ns}","service":"user-service"}}',
                                "count": 10,
                            }
                        ],
                    }
                    for g in goal_classes
                ],
                "edges": [{"start": "k8s:Pod.v1", "goal": g} for g in goal_classes],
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
        """Equivalente a: korrel8rcli objects '<query>' --limit <N> --since <W>s"""
        self._record_domain_from_class(query)
        cli_equiv = (
            f"korrel8rcli objects '{query}' "
            f"--limit {self.max_objects_per_query} --since {self.window_seconds}s -o json"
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
                "korrel8r_window_seconds": self.window_seconds,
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
        capped_objs = obj_list[: self.max_objects_per_query]
        return {
            "cli_command": cli_equiv,
            "korrel8r_object_limit": self.max_objects_per_query,
            "korrel8r_window_seconds": self.window_seconds,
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

    def domains(self) -> Dict[str, Any]:
        """Equivalente a: korrel8rcli domains -o json (GET /api/v1alpha1/domains)."""
        cli_equiv = "korrel8rcli domains -o json"
        self.executed_commands.append(cli_equiv)

        if self.dry_run:
            return {
                "cli_command": cli_equiv,
                "domains": [
                    {"name": "k8s", "description": "Kubernetes resources."},
                    {"name": "alert", "description": "Prometheus/AlertManager alerts."},
                    {"name": "log", "description": "application, infrastructure, and audit logs."},
                    {"name": "metric", "description": "Prometheus metrics."},
                    {"name": "trace", "description": "OpenTelemetry traces."},
                    {"name": "netflow", "description": "network flow data."},
                    {"name": "incident", "description": "cluster health incidents."},
                ],
            }

        raw = self._http_or_k8s_get("/domains")
        items = raw if isinstance(raw, list) else [raw]
        return {
            "cli_command": cli_equiv,
            "domains": items,
        }

    def classes(self, domain: str) -> Dict[str, Any]:
        """Equivalente a: korrel8rcli list <domain> (GET /api/v1alpha1/domain/<domain>/classes)."""
        dom = str(domain or "").strip()
        if not dom:
            raise ValueError("Informe o nome do domínio (ex: 'k8s', 'log', 'metric', 'trace', 'alert', 'netflow').")
        cli_equiv = f"korrel8rcli list {dom}"
        self.executed_commands.append(cli_equiv)

        if self.dry_run:
            mock_classes = {
                "k8s": ["Pod.v1", "Deployment.v1.apps", "Service.v1", "ConfigMap.v1", "Event.v1", "Node.v1", "Endpoints.v1"],
                "log": ["application", "infrastructure", "audit"],
                "metric": ["metric"],
                "trace": ["span"],
                "alert": ["alert"],
                "netflow": ["network"],
                "incident": ["incident"],
            }
            return {
                "cli_command": cli_equiv,
                "domain": dom,
                "classes": mock_classes.get(dom, []),
            }

        encoded = urllib.parse.quote(dom, safe="")
        raw = self._http_or_k8s_get(f"/domain/{encoded}/classes")
        items = raw if isinstance(raw, list) else [raw]
        return {
            "cli_command": cli_equiv,
            "domain": dom,
            "classes": items,
        }

    def help(self, domain: Optional[str] = None) -> Dict[str, Any]:
        """Equivalente a: korrel8rcli describe [domain] (GET /api/v1alpha1/help[/<domain>])."""
        dom = str(domain).strip() if domain else ""
        cli_equiv = f"korrel8rcli describe {dom}".strip()
        self.executed_commands.append(cli_equiv)

        if self.dry_run:
            return {
                "cli_command": cli_equiv,
                "domain": dom or "all",
                "documentation": f"[DRY-RUN] Documentação e sintaxe de queries Korrel8r para '{dom or 'all'}'.",
            }

        path = f"/help/{urllib.parse.quote(dom, safe='')}" if dom else "/help"
        raw = self._http_or_k8s_get(path)
        doc = raw.get("documentation", raw) if isinstance(raw, dict) else raw
        return {
            "cli_command": cli_equiv,
            "domain": dom or "all",
            "documentation": doc,
        }
