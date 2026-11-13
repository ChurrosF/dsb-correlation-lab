"""Gerenciador de orçamento de turnos, queries Korrel8r, remediações e timeout (SOTA RCA)."""

from __future__ import annotations

import time
from dataclasses import dataclass, field


class BudgetExhaustedError(Exception):
    """Exceção disparada quando um limite operacional do agente é esgotado."""

    def __init__(self, resource: str, message: str):
        super().__init__(message)
        self.resource = resource


@dataclass
class BudgetManager:
    """
    Controla estritamente os tetos operacionais adotados na literatura de RCA:
    - max_turns: 10 iterações de raciocínio ReAct
    - max_queries: 10 consultas ao Korrel8r CLI
    - max_remediations: 2 tentativas de remediação no cluster (1 principal + 1 retry)
    - timeout_seconds: 240s de relógio
    """

    max_turns: int = 10
    max_queries: int = 10
    max_remediations: int = 2
    timeout_seconds: int = 240

    turns_used: int = 0
    queries_used: int = 0
    remediations_used: int = 0
    started_at: float = field(default_factory=time.time)
    exhausted_reason: str = ""

    @property
    def remaining_turns(self) -> int:
        return max(0, self.max_turns - self.turns_used)

    @property
    def remaining_queries(self) -> int:
        return max(0, self.max_queries - self.queries_used)

    @property
    def remaining_remediations(self) -> int:
        return max(0, self.max_remediations - self.remediations_used)

    @property
    def elapsed_seconds(self) -> float:
        return round(time.time() - self.started_at, 2)

    def is_timed_out(self) -> bool:
        return (time.time() - self.started_at) >= self.timeout_seconds

    def can_take_turn(self) -> bool:
        return self.turns_used < self.max_turns and not self.is_timed_out()

    def can_query_korrel8r(self) -> bool:
        return self.queries_used < self.max_queries

    def can_remediate(self) -> bool:
        return self.remediations_used < self.max_remediations

    def consume_turn(self) -> None:
        if self.is_timed_out():
            self.exhausted_reason = f"TIMEOUT ({self.timeout_seconds}s excedidos)"
            raise BudgetExhaustedError("timeout", self.exhausted_reason)
        if self.turns_used >= self.max_turns:
            self.exhausted_reason = f"MAX_TURNS ({self.max_turns} turnos atingidos)"
            raise BudgetExhaustedError("turns", self.exhausted_reason)
        self.turns_used += 1

    def consume_korrel8r_query(self) -> None:
        if self.queries_used >= self.max_queries:
            self.exhausted_reason = (
                f"MAX_KORREL8R_QUERIES ({self.max_queries} consultas atingidas)"
            )
            raise BudgetExhaustedError("queries", self.exhausted_reason)
        self.queries_used += 1

    def consume_remediation(self) -> None:
        if self.remediations_used >= self.max_remediations:
            self.exhausted_reason = (
                f"MAX_REMEDIATIONS ({self.max_remediations} tentativas atingidas)"
            )
            raise BudgetExhaustedError("remediations", self.exhausted_reason)
        self.remediations_used += 1

    def get_status_banner(self) -> str:
        return (
            f"[ORÇAMENTO SRE RESTANTE: "
            f"{self.remaining_turns}/{self.max_turns} turnos | "
            f"{self.remaining_queries}/{self.max_queries} queries Korrel8r | "
            f"{self.remaining_remediations}/{self.max_remediations} tentativas de remediação | "
            f"Tempo: {self.elapsed_seconds}s/{self.timeout_seconds}s]"
        )

