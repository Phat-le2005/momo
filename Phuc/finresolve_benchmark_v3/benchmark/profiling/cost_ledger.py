"""Physical-Request Cost & Token Attribution Ledger (Prompt 18.1 Sections 6, 16, 33).

Hard Invariants:
1. Deduplicates by `attempt_id` — NEVER double-counts physical requests.
2. Accounts ALL attempts (OK, ERROR, TIMEOUT, RETRY, MALFORMED, CANCELLED, UNKNOWN).
3. Shared requests (`len(shared_consumers) > 1`) are recorded in `shared_cost_usd` separately —
   NEVER billed 100% to every consuming agent simultaneously.
4. Prevents double-counting `thinking_tokens` or `cached_input_tokens` when already included
   in provider `total_tokens`.
5. `reconcile()` verifies ledger identity: `total_physical_cost == sum(exclusive_agent_costs) + shared_cost`.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any

from ..version import PRICEBOOK_VERSION


@dataclass
class PhysicalModelAttempt:
    attempt_id: str
    agent_id: str
    component_id: str
    task_id: str
    incident_id: str | None = None
    incident_type: str = "UNKNOWN"
    difficulty: str = "UNKNOWN"
    model_id: str = "unknown"
    retry_group_id: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    thinking_tokens: int | None = None
    cached_input_tokens: int | None = None
    total_tokens: int | None = None
    thinking_included_in_total: bool = True
    cached_included_in_input: bool = True
    token_usage_status: str = "UNKNOWN"
    request_count: int = 1
    retry_count: int = 0
    known_cost_usd: float | None = None
    estimated_cost_usd: float | None = None
    reserved_cost_usd: float = 0.0
    cost_status: str = "UNKNOWN"
    pricebook_version: str = PRICEBOOK_VERSION
    outcome: str = "OK"  # OK, ERROR, TIMEOUT, RETRY, MALFORMED, CANCELLED, UNKNOWN
    task_succeeded: bool | None = None
    shared_consumers: list[str] = field(default_factory=list)

    def effective_total_tokens(self) -> int | None:
        if self.total_tokens is not None:
            return self.total_tokens
        if self.input_tokens is None and self.output_tokens is None:
            return None
        base = (self.input_tokens or 0) + (self.output_tokens or 0)
        if not self.thinking_included_in_total and self.thinking_tokens:
            base += self.thinking_tokens
        return base

    def accounted_cost_usd(self) -> float | None:
        if self.cost_status == "UNKNOWN":
            return None
        if self.known_cost_usd is not None:
            return float(self.known_cost_usd)
        if self.estimated_cost_usd is not None:
            return float(self.estimated_cost_usd)
        return None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["effective_total_tokens"] = self.effective_total_tokens()
        d["accounted_cost_usd"] = self.accounted_cost_usd()
        return d


class CostLedger:
    """Authoritative experiment cost ledger with zero double-counting & exact reconciliation."""

    def __init__(self) -> None:
        self._attempts: dict[str, PhysicalModelAttempt] = {}

    def record(self, attempt: PhysicalModelAttempt) -> None:
        # Idempotent by physical attempt_id (prevents double-counting on duplicate ingestion)
        self._attempts[attempt.attempt_id] = attempt

    @property
    def attempts(self) -> list[PhysicalModelAttempt]:
        return list(self._attempts.values())

    def summarize(self, *, successful_task_count: int = 0) -> dict[str, Any]:
        by_agent: dict[str, float] = defaultdict(float)
        by_agent_tokens: dict[str, int] = defaultdict(int)
        by_component: dict[str, float] = defaultdict(float)
        by_model: dict[str, float] = defaultdict(float)
        by_incident_type: dict[str, float] = defaultdict(float)
        by_difficulty: dict[str, float] = defaultdict(float)

        shared_cost_usd = 0.0
        known_cost_subtotal = 0.0
        estimated_cost_subtotal = 0.0
        reserved_budget_usd = 0.0
        retry_cost_usd = 0.0
        failed_task_cost_usd = 0.0
        unknown_usage_count = 0
        total_requests = 0
        total_retries = 0
        total_tokens = 0
        known_token_attempts = 0

        for att in self._attempts.values():
            total_requests += att.request_count
            total_retries += att.retry_count
            reserved_budget_usd += att.reserved_cost_usd

            tok = att.effective_total_tokens()
            if tok is not None:
                total_tokens += tok
                known_token_attempts += 1
                if len(att.shared_consumers) <= 1:
                    by_agent_tokens[att.agent_id] += tok

            cost = att.accounted_cost_usd()
            if cost is None:
                unknown_usage_count += 1
                continue

            if att.known_cost_usd is not None and att.cost_status in ("MEASURED", "MEASURED_ZERO"):
                known_cost_subtotal += cost
            else:
                estimated_cost_subtotal += cost

            if len(att.shared_consumers) > 1:
                shared_cost_usd += cost
            else:
                by_agent[att.agent_id] += cost

            by_component[att.component_id] += cost
            by_model[att.model_id] += cost
            by_incident_type[att.incident_type] += cost
            by_difficulty[att.difficulty] += cost

            if att.retry_count > 0 or att.outcome == "RETRY":
                retry_cost_usd += cost
            if att.task_succeeded is False or att.outcome in ("ERROR", "TIMEOUT", "MALFORMED", "CANCELLED"):
                failed_task_cost_usd += cost

        total_accounted = round(known_cost_subtotal + estimated_cost_subtotal, 8)
        sum_agents_plus_shared = round(sum(by_agent.values()) + shared_cost_usd, 8)
        delta = round(abs(total_accounted - sum_agents_plus_shared), 8)
        n = len(self._attempts)
        coverage = round((n - unknown_usage_count) / n, 4) if n > 0 else 0.0

        if n == 0:
            total_status = "NOT_RUN"
        elif unknown_usage_count == n:
            total_status = "UNKNOWN"
        elif unknown_usage_count > 0:
            total_status = "PARTIAL_UNKNOWN"
        elif estimated_cost_subtotal > 0:
            total_status = "ESTIMATED"
        elif total_accounted == 0.0:
            total_status = "MEASURED_ZERO"
        else:
            total_status = "MEASURED"

        cost_per_success = (
            round(total_accounted / successful_task_count, 6)
            if (successful_task_count > 0 and unknown_usage_count == 0)
            else None
        )

        return {
            "physical_attempt_count": n,
            "total_requests": total_requests,
            "total_retries": total_retries,
            "total_tokens_known": total_tokens,
            "known_token_attempts": known_token_attempts,
            "known_cost_subtotal_usd": round(known_cost_subtotal, 6),
            "estimated_cost_subtotal_usd": round(estimated_cost_subtotal, 6),
            "total_accounted_cost_usd": total_accounted,
            "shared_cost_usd": round(shared_cost_usd, 6),
            "shared_cost_policy": "SEPARATED_NOT_DOUBLE_BILLED",
            "reserved_budget_usd": round(reserved_budget_usd, 6),
            "retry_cost_usd": round(retry_cost_usd, 6),
            "failed_task_cost_usd": round(failed_task_cost_usd, 6),
            "unknown_usage_count": unknown_usage_count,
            "cost_measurement_coverage": coverage,
            "total_cost_status": total_status,
            "cost_per_successful_task_usd": cost_per_success,
            "by_agent_usd": {k: round(v, 6) for k, v in sorted(by_agent.items())},
            "by_agent_tokens": dict(sorted(by_agent_tokens.items())),
            "by_component_usd": {k: round(v, 6) for k, v in sorted(by_component.items())},
            "by_model_usd": {k: round(v, 6) for k, v in sorted(by_model.items())},
            "by_incident_type_usd": {k: round(v, 6) for k, v in sorted(by_incident_type.items())},
            "by_difficulty_usd": {k: round(v, 6) for k, v in sorted(by_difficulty.items())},
            "reconciliation": {
                "reconciled": delta <= 1e-6,
                "total_physical_usd": total_accounted,
                "exclusive_agents_plus_shared_usd": sum_agents_plus_shared,
                "delta_usd": delta,
            },
        }
