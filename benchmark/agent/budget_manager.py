"""Gerenciador de orçamento de passos, queries Korrel8r, remediações e timeout."""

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
    Controla tetos operacionais adotados em benchmarks de AIOps/RCA:
    - max_turns (max_steps): iterações de raciocínio/ação
    - max_queries: consultas ao Korrel8r
    - max_remediations: tentativas de ação corretiva
    - timeout_seconds: limite de relógio da sessão
    """

    max_turns: int = 15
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

    @property
    def remaining_seconds(self) -> float:
        return max(0.0, self.timeout_seconds - (time.time() - self.started_at))

    @property
    def deadline_epoch(self) -> float:
        return self.started_at + self.timeout_seconds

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
            f"[ORÇAMENTO RESTANTE: "
            f"{self.remaining_turns}/{self.max_turns} passos | "
            f"{self.remaining_queries}/{self.max_queries} queries Korrel8r | "
            f"Tempo: {self.elapsed_seconds}s/{self.timeout_seconds}s]"
        )
