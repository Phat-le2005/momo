"""Hierarchical atomic budget enforcement and monotonic deadline/cancellation control.

Hierarchy (Prompt 17.1 Section 15):
    SessionBudget -> IncidentBudget -> AgentBudget -> Provider Invocation

Hard Invariants:
1. Thread-safe atomic reservations across concurrent Agent runs sharing an Incident/Session budget.
2. Checks budget BEFORE every provider API request (including retries and fallbacks).
3. Separates `deterministic_planner_rounds` from `llm_api_requests`, `retry_requests`, and
   `fallback_requests`.
4. Never fabricates `$0.0` for `UNKNOWN`/`PARTIAL` usage; holds a conservative reserve so
   unreconciled requests cannot cause silent budget overruns.
5. Monotonic `time.perf_counter_ns()` deadline propagation with request-timeout clamping.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Literal

from app.ai_core.telemetry import BudgetExhaustedError, JobCancelledError


@dataclass(frozen=True)
class BudgetLimits:
    max_llm_requests: int = 20
    max_input_tokens: int = 100_000
    max_output_tokens: int = 25_000
    max_total_tokens: int = 125_000
    max_cost_usd: float = 0.50
    max_tool_calls: int = 40
    max_replans: int = 6
    max_wall_time_seconds: float = 60.0

    def validate_child(self, child: BudgetLimits, *, child_name: str = "agent") -> None:
        if child.max_llm_requests > self.max_llm_requests:
            raise ValueError(
                f"{child_name}.max_llm_requests ({child.max_llm_requests}) exceeds parent "
                f"limit ({self.max_llm_requests})"
            )
        if child.max_total_tokens > self.max_total_tokens:
            raise ValueError(
                f"{child_name}.max_total_tokens ({child.max_total_tokens}) exceeds parent "
                f"limit ({self.max_total_tokens})"
            )
        if child.max_cost_usd > self.max_cost_usd + 1e-9:
            raise ValueError(
                f"{child_name}.max_cost_usd ({child.max_cost_usd}) exceeds parent "
                f"limit ({self.max_cost_usd})"
            )
        if child.max_tool_calls > self.max_tool_calls:
            raise ValueError(
                f"{child_name}.max_tool_calls ({child.max_tool_calls}) exceeds parent "
                f"limit ({self.max_tool_calls})"
            )


@dataclass
class BudgetConsumption:
    deterministic_planner_rounds: int = 0
    llm_api_requests: int = 0
    retry_requests: int = 0
    fallback_requests: int = 0
    tool_calls: int = 0
    replans: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    thinking_tokens: int = 0
    total_tokens: int = 0
    exact_cost_usd: float = 0.0
    reserved_unknown_tokens: int = 0
    reserved_unknown_cost_usd: float = 0.0
    has_unknown_usage: bool = False
    has_partial_usage: bool = False
    in_flight_requests: int = 0
    in_flight_tokens: int = 0
    in_flight_cost_usd: float = 0.0

    @property
    def effective_tokens(self) -> int:
        return self.total_tokens + self.reserved_unknown_tokens + self.in_flight_tokens

    @property
    def effective_cost_usd(self) -> float:
        return self.exact_cost_usd + self.reserved_unknown_cost_usd + self.in_flight_cost_usd

    @property
    def effective_llm_requests(self) -> int:
        return self.llm_api_requests + self.in_flight_requests

    @property
    def usage_completeness(self) -> Literal["EXACT", "PARTIAL", "UNKNOWN", "NONE"]:
        if self.llm_api_requests == 0:
            return "NONE"
        if self.has_unknown_usage:
            return "UNKNOWN"
        if self.has_partial_usage:
            return "PARTIAL"
        return "EXACT"

    @property
    def reported_cost_usd(self) -> float | None:
        if self.llm_api_requests == 0 or self.has_unknown_usage or self.has_partial_usage:
            return None
        return round(self.exact_cost_usd, 8)


@dataclass
class BudgetReservation:
    reservation_id: str
    estimated_tokens: int
    estimated_cost_usd: float
    is_retry: bool = False
    is_fallback: bool = False
    settled: bool = False


class BudgetNode:
    """Thread-safe budget scope supporting parent->child hierarchy with atomic reservation."""

    def __init__(
        self,
        *,
        scope_name: str,
        limits: BudgetLimits,
        parent: BudgetNode | None = None,
        shared_lock: threading.Lock | None = None,
    ) -> None:
        self.scope_name = scope_name
        self.limits = limits
        self.parent = parent
        self._lock: threading.Lock
        if parent is not None:
            parent.limits.validate_child(limits, child_name=scope_name)
            self._lock = parent._lock
        else:
            self._lock = shared_lock or threading.Lock()
        self.consumption = BudgetConsumption()
        self._seq = 0

    def _lineage(self) -> list[BudgetNode]:
        nodes: list[BudgetNode] = []
        cur: BudgetNode | None = self
        while cur is not None:
            nodes.append(cur)
            cur = cur.parent
        return nodes

    def record_deterministic_round(self) -> None:
        """Record a deterministic planner round (does NOT consume LLM API request budget)."""
        with self._lock:
            for node in self._lineage():
                node.consumption.deterministic_planner_rounds += 1

    def consume_tool_call(self, count: int = 1) -> None:
        """Atomically check and consume tool call budget across the entire hierarchy."""
        with self._lock:
            lineage = self._lineage()
            for node in lineage:
                if node.consumption.tool_calls + count > node.limits.max_tool_calls:
                    raise BudgetExhaustedError(
                        f"TOOL_CALL_BUDGET_EXHAUSTED at scope '{node.scope_name}': "
                        f"{node.consumption.tool_calls}+{count} > {node.limits.max_tool_calls}"
                    )
            for node in lineage:
                node.consumption.tool_calls += count

    def consume_replan(self) -> None:
        """Atomically check and consume replan budget across the entire hierarchy."""
        with self._lock:
            lineage = self._lineage()
            for node in lineage:
                if node.consumption.replans + 1 > node.limits.max_replans:
                    raise BudgetExhaustedError(
                        f"REPLAN_BUDGET_EXHAUSTED at scope '{node.scope_name}': "
                        f"{node.consumption.replans}+1 > {node.limits.max_replans}"
                    )
            for node in lineage:
                node.consumption.replans += 1

    def reserve_provider_invocation(
        self,
        *,
        estimated_tokens: int = 2500,
        estimated_cost_usd: float = 0.002,
        is_retry: bool = False,
        is_fallback: bool = False,
    ) -> BudgetReservation:
        """Atomically reserve 1 provider request + conservative token/cost envelope."""
        with self._lock:
            lineage = self._lineage()
            for node in lineage:
                c = node.consumption
                lim = node.limits
                if c.effective_llm_requests + 1 > lim.max_llm_requests:
                    raise BudgetExhaustedError(
                        f"LLM_REQUEST_BUDGET_EXHAUSTED at scope '{node.scope_name}': "
                        f"{c.effective_llm_requests}+1 > {lim.max_llm_requests}"
                    )
                if c.effective_tokens + estimated_tokens > lim.max_total_tokens:
                    raise BudgetExhaustedError(
                        f"TOKEN_BUDGET_EXHAUSTED at scope '{node.scope_name}': "
                        f"{c.effective_tokens}+{estimated_tokens} > {lim.max_total_tokens}"
                    )
                if c.effective_cost_usd + estimated_cost_usd > lim.max_cost_usd + 1e-9:
                    raise BudgetExhaustedError(
                        f"COST_BUDGET_EXHAUSTED at scope '{node.scope_name}': "
                        f"{c.effective_cost_usd:.6f}+{estimated_cost_usd:.6f} > "
                        f"{lim.max_cost_usd:.6f}"
                    )
            for node in lineage:
                node.consumption.in_flight_requests += 1
                node.consumption.in_flight_tokens += estimated_tokens
                node.consumption.in_flight_cost_usd += estimated_cost_usd
            self._seq += 1
            return BudgetReservation(
                reservation_id=f"{self.scope_name}-RES-{self._seq}",
                estimated_tokens=estimated_tokens,
                estimated_cost_usd=estimated_cost_usd,
                is_retry=is_retry,
                is_fallback=is_fallback,
            )

    def settle_provider_invocation(
        self,
        reservation: BudgetReservation,
        *,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        thinking_tokens: int | None = None,
        total_tokens: int | None = None,
        estimated_cost_usd: float | None = None,
        usage_completeness: Literal["EXACT", "PARTIAL", "UNKNOWN"] = "EXACT",
    ) -> None:
        """Settle a prior provider reservation with actual usage or conservative reserve."""
        with self._lock:
            if reservation.settled:
                return
            reservation.settled = True
            for node in self._lineage():
                c = node.consumption
                c.in_flight_requests = max(0, c.in_flight_requests - 1)
                c.in_flight_tokens = max(0, c.in_flight_tokens - reservation.estimated_tokens)
                c.in_flight_cost_usd = max(
                    0.0, c.in_flight_cost_usd - reservation.estimated_cost_usd
                )
                c.llm_api_requests += 1
                if reservation.is_retry:
                    c.retry_requests += 1
                if reservation.is_fallback:
                    c.fallback_requests += 1

                if usage_completeness == "EXACT" and estimated_cost_usd is not None:
                    p_tok = int(prompt_tokens or 0)
                    o_tok = int(completion_tokens or 0)
                    t_tok = int(thinking_tokens or 0)
                    tot_tok = int(
                        total_tokens if total_tokens is not None else p_tok + o_tok + t_tok
                    )
                    c.prompt_tokens += p_tok
                    c.completion_tokens += o_tok
                    c.thinking_tokens += t_tok
                    c.total_tokens += tot_tok
                    c.exact_cost_usd += float(estimated_cost_usd)
                else:
                    if usage_completeness == "UNKNOWN":
                        c.has_unknown_usage = True
                    else:
                        c.has_partial_usage = True
                    # Hold conservative reserve so unreconciled calls cannot bypass budget!
                    c.reserved_unknown_tokens += reservation.estimated_tokens
                    c.reserved_unknown_cost_usd += reservation.estimated_cost_usd

    def snapshot_remaining(self) -> dict[str, int | float]:
        with self._lock:
            c = self.consumption
            lim = self.limits
            return {
                "remaining_llm_requests": max(0, lim.max_llm_requests - c.effective_llm_requests),
                "remaining_total_tokens": max(0, lim.max_total_tokens - c.effective_tokens),
                "remaining_cost_usd": round(max(0.0, lim.max_cost_usd - c.effective_cost_usd), 6),
                "remaining_tool_calls": max(0, lim.max_tool_calls - c.tool_calls),
                "remaining_replans": max(0, lim.max_replans - c.replans),
            }


@dataclass
class DeadlineController:
    """Monotonic deadline & cancellation controller propagated across Incident -> Agent -> Calls."""

    max_wall_time_seconds: float
    started_at_ns: int = field(default_factory=time.perf_counter_ns)
    parent: DeadlineController | None = None
    _cancelled: bool = field(default=False, init=False)
    _cancel_reason: str | None = field(default=None, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)

    @property
    def deadline_ns(self) -> int:
        own = self.started_at_ns + int(self.max_wall_time_seconds * 1_000_000_000)
        if self.parent is not None:
            return min(own, self.parent.deadline_ns)
        return own

    def elapsed_ms(self) -> float:
        return round((time.perf_counter_ns() - self.started_at_ns) / 1_000_000.0, 3)

    def remaining_seconds(self) -> float:
        rem_ns = self.deadline_ns - time.perf_counter_ns()
        return max(0.0, rem_ns / 1_000_000_000.0)

    def is_expired(self) -> bool:
        return time.perf_counter_ns() >= self.deadline_ns

    def cancel(self, reason: str = "CANCELLED_BY_CALLER") -> None:
        with self._lock:
            self._cancelled = True
            self._cancel_reason = reason

    def is_cancelled(self) -> bool:
        with self._lock:
            if self._cancelled:
                return True
        if self.parent is not None:
            return self.parent.is_cancelled()
        return False

    @property
    def cancel_reason(self) -> str | None:
        with self._lock:
            if self._cancel_reason:
                return self._cancel_reason
        if self.parent is not None:
            return self.parent.cancel_reason
        return None

    def effective_request_timeout(
        self, requested_timeout_seconds: float, *, safety_margin_seconds: float = 0.05
    ) -> float:
        """Clamp a request timeout strictly to remaining wall-clock time."""
        rem = self.remaining_seconds() - safety_margin_seconds
        if rem <= 0.0:
            return 0.0
        return min(requested_timeout_seconds, rem)

    def assert_can_continue(self) -> None:
        if self.is_cancelled():
            raise JobCancelledError(f"Agent run cancelled: {self.cancel_reason or 'CANCELLED'}")
        if self.is_expired():
            raise TimeoutError("DEADLINE_EXCEEDED: agent run wall-time budget expired")
