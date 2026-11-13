"""Contrato base para cenários de caos e injeção de falhas."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class GroundTruth:
    """Gabarito (Ground Truth) do cenário de falha para cálculo de acurácia."""

    scenario_name: str
    target_service: str
    namespace: str
    fault_category: str  # ex: POD_CRASHLOOP, POD_TERMINATION, CONTAINER_KILL, NETWORK_OUTAGE
    fault_keywords: List[str] = field(default_factory=list)
    expected_remediation_actions: List[str] = field(default_factory=list)
    expected_evidence_domains: List[str] = field(
        default_factory=lambda: ["k8s", "log", "alert"]
    )
    description: str = ""


class BaseScenario(ABC):
    """Classe base para todos os cenários de falha no Testbed."""

    name: str = "base"
    description: str = "Cenário base"

    def __init__(self, target_service: str = "user-service", namespace: str = "default"):
        self.target_service = target_service
        self.namespace = namespace
        self.injected_at: Optional[float] = None
        self.active: bool = False

    @abstractmethod
    def get_ground_truth(self) -> GroundTruth:
        """Retorna o GroundTruth associado a este cenário."""

    @abstractmethod
    def pre_check(self, dry_run: bool = False) -> bool:
        """Verifica se o ambiente está saudável antes da injeção."""

    @abstractmethod
    def inject(self, dry_run: bool = False) -> Dict[str, object]:
        """Injeta a falha no cluster (via krknctl e/ou kubectl)."""

    @abstractmethod
    def verify_recovery(self, dry_run: bool = False) -> bool:
        """Verifica se o serviço alvo voltou ao estado saudável (Running/Ready)."""

    @abstractmethod
    def teardown(self, dry_run: bool = False) -> None:
        """Reverte qualquer alteração residual para deixar o cluster limpo."""

