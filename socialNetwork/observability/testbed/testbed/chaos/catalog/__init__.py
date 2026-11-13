"""Catálogo de cenários de falha disponíveis."""

from __future__ import annotations

from typing import Dict, Type

from ..base_scenario import BaseScenario
from .app_outage import ApplicationOutageScenario
from .container_kill import ContainerKillScenario
from .pod_kill import PodKillScenario

SCENARIO_REGISTRY: Dict[str, Type[BaseScenario]] = {
    "pod_kill": PodKillScenario,
    "container_kill": ContainerKillScenario,
    "app_outage": ApplicationOutageScenario,
}


def get_scenario(
    name: str,
    target_service: str = "user-service",
    namespace: str = "default",
    **kwargs,
) -> BaseScenario:
    if name not in SCENARIO_REGISTRY:
        available = ", ".join(sorted(SCENARIO_REGISTRY.keys()))
        raise ValueError(f"Cenário desconhecido: '{name}'. Disponíveis: {available}")
    scenario_cls = SCENARIO_REGISTRY[name]
    return scenario_cls(target_service=target_service, namespace=namespace, **kwargs)

