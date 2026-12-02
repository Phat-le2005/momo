"""Physical-Request Model Attempt Ledger & Independent Receipt Reconciliation (Prompt 18.2 Sections 6–7).

Hard Invariants:
1. ONE physical provider request = ONE `PhysicalModelAttempt` (`request_count` is ALWAYS 1).
   NEVER aggregates 6 requests into one trial-level attempt!
2. Unique `attempt_id` generated at dispatch time; retries share `logical_model_call_id` /
   `retry_group_id` with incrementing `retry_index`.
3. Retains `unresolved_reservation_usd` on `TIMEOUT` / `UNKNOWN` outcomes (NEVER free!).
4. Separates `shared_cost_usd` (`SEPARATED_NOT_DOUBLE_BILLED`) and `unattributed_cost_usd`.
5. `reconcile_against_receipts(independent_receipts)` cross-checks physical ledger against
   actual provider/gateway receipts (never self-reconciles from trial aggregates!).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any

from ..version import PRICEBOOK_VERSION


@dataclass
class PhysicalModelAttempt:
    """Section 6 canonical schema: strictly ONE physical provider request per record."""

    attempt_id: str
    agent_id: str
    component_id: str
    task_id: str
    provider_request_id: str | None = None
    logical_model_call_id: str | None = None
    retry_group_id: str | None = None
    retry_index: int = 0
    run_id: str = ""
    trial_id: str = "trial-1"
    incident_id: str | None = None
    incident_type: str = "UNKNOWN"
    difficulty: str = "UNKNOWN"
    trace_id: str | None = None
    span_id: str | None = None
    provider: str = "unknown"
    model_id: str = "unknown"
    dispatch_time: str | None = None
    response_time: str | None = None
    provider_latency_ms: float | None = None
    queue_wait_ms: float = 0.0
    input_tokens: int | None = None
    output_tokens: int | None = None
    thinking_tokens: int | None = None
    cached_input_tokens: int | None = None
    total_tokens: int | None = None
    thinking_included_in_total: bool = True
    cached_included_in_input: bool = True
    token_usage_status: str = "UNKNOWN"
    usage_status: str = "UNKNOWN"
    request_count: int = 1
    retry_count: int = 0
    reserved_cost_usd: float = 0.0
    unresolved_reservation_usd: float = 0.0
    known_cost_usd: float | None = None
    billed_cost_usd: float | None = None
    estimated_cost_usd: float | None = None
    cost_status: str = "UNKNOWN"
    pricebook_version: str = PRICEBOOK_VERSION
    request_status: str = "OK"  # OK, ERROR, TIMEOUT, RETRY, MALFORMED, CANCELLED, UNKNOWN
    outcome: str = "OK"
    error_code: str | None = None
    task_succeeded: bool | None = None
    shared_consumers: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.request_count != 1:
            raise ValueError(
                f"PhysicalModelAttempt '{self.attempt_id}' must represent exactly 1 physical request "
                f"(got request_count={self.request_count})."
            )
        if self.provider_request_id is None:
            self.provider_request_id = self.attempt_id
        if self.logical_model_call_id is None:
            self.logical_model_call_id = self.retry_group_id or self.attempt_id
        if self.usage_status == "UNKNOWN" and self.token_usage_status != "UNKNOWN":
            self.usage_status = self.token_usage_status
        elif self.token_usage_status == "UNKNOWN" and self.usage_status != "UNKNOWN":
            self.token_usage_status = self.usage_status
        if self.billed_cost_usd is None and self.known_cost_usd is not None:
            self.billed_cost_usd = self.known_cost_usd
        elif self.known_cost_usd is None and self.billed_cost_usd is not None:
            self.known_cost_usd = self.billed_cost_usd
        if self.request_status == "OK" and self.outcome != "OK":
            self.request_status = self.outcome
        elif self.outcome == "OK" and self.request_status != "OK":
            self.outcome = self.request_status
        if self.retry_index > 0 and self.retry_count == 0:
            self.retry_count = self.retry_index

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
        if self.billed_cost_usd is not None:
            return float(self.billed_cost_usd)
        if self.estimated_cost_usd is not None:
            return float(self.estimated_cost_usd)
        return None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["effective_total_tokens"] = self.effective_total_tokens()
        d["accounted_cost_usd"] = self.accounted_cost_usd()
        return d


class CostLedger:
    """Authoritative physical-request ledger with zero double-counting & independent receipt reconciliation."""

    def __init__(self) -> None:
        self._attempts: dict[str, PhysicalModelAttempt] = {}

    def record(self, attempt: PhysicalModelAttempt) -> None:
        self._attempts[attempt.attempt_id] = attempt

    @property
    def attempts(self) -> list[PhysicalModelAttempt]:
        return list(self._attempts.values())

    def reconcile_against_receipts(self, receipts: list[dict[str, Any]]) -> dict[str, Any]:
        """Cross-check physical ledger against independent provider/gateway receipts (Section 7)."""
        if not receipts:
            return {
                "independent_source_available": False,
                "reconciled": False,
                "reason": "NO_INDEPENDENT_PROVIDER_RECEIPTS_PROVIDED",
                "ledger_attempt_count": len(self._attempts),
                "receipt_count": 0,
                "missing_in_ledger": [],
                "missing_in_receipts": [],
                "cost_delta_usd": None,
            }
        receipt_by_id = {
            str(r.get("attempt_id") or r.get("provider_request_id")): r for r in receipts
        }
        ledger_ids = set(self._attempts.keys())
        receipt_ids = set(receipt_by_id.keys())
        missing_in_ledger = sorted(receipt_ids - ledger_ids)
        missing_in_receipts = sorted(ledger_ids - receipt_ids)

        ledger_cost = sum(
            float(a.accounted_cost_usd())
            for a in self._attempts.values()
            if a.accounted_cost_usd() is not None
        )
        receipt_cost = sum(
            float(r.get("billed_cost_usd") if r.get("billed_cost_usd") is not None else (r.get("estimated_cost_usd") or 0.0))
            for r in receipts
            if r.get("cost_status") != "UNKNOWN"
        )
        delta = round(abs(ledger_cost - receipt_cost), 8)
        ok = (not missing_in_ledger) and (not missing_in_receipts) and (delta <= 1e-6)
        return {
            "independent_source_available": True,
            "reconciled": ok,
            "ledger_attempt_count": len(self._attempts),
            "receipt_count": len(receipts),
            "missing_in_ledger": missing_in_ledger,
            "missing_in_receipts": missing_in_receipts,
            "ledger_cost_usd": round(ledger_cost, 6),
            "receipt_cost_usd": round(receipt_cost, 6),
            "cost_delta_usd": delta,
        }

    def summarize(
        self,
        *,
        attempted_task_count: int = 0,
        completed_task_count: int = 0,
        successful_task_count: int = 0,
        independent_receipts: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        by_agent: dict[str, float] = defaultdict(float)
        by_agent_tokens: dict[str, int] = defaultdict(int)
        by_component: dict[str, float] = defaultdict(float)
        by_model: dict[str, float] = defaultdict(float)
        by_incident_type: dict[str, float] = defaultdict(float)
        by_difficulty: dict[str, float] = defaultdict(float)

        logical_ids: set[str] = set()
        shared_cost_usd = 0.0
        unattributed_cost_usd = 0.0
        known_billed_cost = 0.0
        estimated_cost_subtotal = 0.0
        reserved_budget_usd = 0.0
        unresolved_reservation_usd = 0.0
        retry_cost_usd = 0.0
        failed_request_cost_usd = 0.0
        failed_task_cost_usd = 0.0
        unknown_usage_count = 0
        total_successful_requests = 0
        total_failed_requests = 0
        total_retry_requests = 0
        total_unknown_requests = 0
        total_tokens = 0
        known_token_attempts = 0

        for att in self._attempts.values():
            logical_ids.add(str(att.logical_model_call_id or att.attempt_id))
            reserved_budget_usd += att.reserved_cost_usd
            unresolved_reservation_usd += att.unresolved_reservation_usd

            st = att.request_status.upper()
            if st == "OK":
                total_successful_requests += 1
            elif st in ("UNKNOWN", "TIMEOUT"):
                total_unknown_requests += 1
                total_failed_requests += 1
            else:
                total_failed_requests += 1
            if att.retry_index > 0 or att.retry_count > 0 or st == "RETRY":
                total_retry_requests += 1

            tok = att.effective_total_tokens()
            if tok is not None:
                total_tokens += tok
                known_token_attempts += 1
                if len(att.shared_consumers) <= 1 and att.agent_id:
                    by_agent_tokens[att.agent_id] += tok

            cost = att.accounted_cost_usd()
            if cost is None:
                unknown_usage_count += 1
                continue

            if att.billed_cost_usd is not None and att.cost_status in ("MEASURED", "MEASURED_ZERO"):
                known_billed_cost += cost
            else:
                estimated_cost_subtotal += cost

            if len(att.shared_consumers) > 1:
                shared_cost_usd += cost
            elif att.agent_id:
                by_agent[att.agent_id] += cost
            else:
                unattributed_cost_usd += cost

            by_component[att.component_id] += cost
            by_model[att.model_id] += cost
            by_incident_type[att.incident_type] += cost
            by_difficulty[att.difficulty] += cost

            if att.retry_index > 0 or att.retry_count > 0 or st == "RETRY":
                retry_cost_usd += cost
            if st != "OK":
                failed_request_cost_usd += cost
            if att.task_succeeded is False or st in ("ERROR", "TIMEOUT", "MALFORMED", "CANCELLED"):
                failed_task_cost_usd += cost

        n = len(self._attempts)
        total_accounted = round(known_billed_cost + estimated_cost_subtotal, 8)
        sum_attributed = round(sum(by_agent.values()) + shared_cost_usd + unattributed_cost_usd, 8)
        delta = round(abs(total_accounted - sum_attributed), 8)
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

        def _per_task(den: int) -> float | None:
            return round(total_accounted / den, 6) if (den > 0 and unknown_usage_count == 0) else None

        receipt_check = (
            self.reconcile_against_receipts(independent_receipts)
            if independent_receipts is not None
            else None
        )

        return {
            "physical_attempt_count": n,
            "total_physical_model_requests": n,
            "total_logical_model_requests": len(logical_ids),
            "total_requests": n,
            "total_successful_requests": total_successful_requests,
            "total_failed_requests": total_failed_requests,
            "total_retry_requests": total_retry_requests,
            "total_retries": total_retry_requests,
            "total_unknown_requests": total_unknown_requests,
            "total_tokens_known": total_tokens,
            "known_token_attempts": known_token_attempts,
            "known_billed_cost_usd": round(known_billed_cost, 6),
            "known_cost_subtotal_usd": round(known_billed_cost, 6),
            "estimated_cost_subtotal_usd": round(estimated_cost_subtotal, 6),
            "total_accounted_cost_usd": total_accounted,
            "shared_cost_usd": round(shared_cost_usd, 6),
            "unattributed_cost_usd": round(unattributed_cost_usd, 6),
            "shared_cost_policy": "SEPARATED_NOT_DOUBLE_BILLED",
            "reserved_budget_usd": round(reserved_budget_usd, 6),
            "unresolved_reservation_usd": round(unresolved_reservation_usd, 6),
            "retry_cost_usd": round(retry_cost_usd, 6),
            "failed_request_cost_usd": round(failed_request_cost_usd, 6),
            "failed_task_cost_usd": round(failed_task_cost_usd, 6),
            "unknown_usage_count": unknown_usage_count,
            "cost_measurement_coverage": coverage,
            "total_cost_status": total_status,
            "cost_per_attempted_task_usd": _per_task(attempted_task_count),
            "cost_per_completed_task_usd": _per_task(completed_task_count),
            "cost_per_successful_task_usd": _per_task(successful_task_count),
            "by_agent_usd": {k: round(v, 6) for k, v in sorted(by_agent.items())},
            "by_agent_tokens": dict(sorted(by_agent_tokens.items())),
            "by_component_usd": {k: round(v, 6) for k, v in sorted(by_component.items())},
            "by_model_usd": {k: round(v, 6) for k, v in sorted(by_model.items())},
            "by_incident_type_usd": {k: round(v, 6) for k, v in sorted(by_incident_type.items())},
            "by_difficulty_usd": {k: round(v, 6) for k, v in sorted(by_difficulty.items())},
            "reconciliation": {
                "reconciled": delta <= 1e-6,
                "total_physical_usd": total_accounted,
                "exclusive_agents_plus_shared_usd": sum_attributed,
                "delta_usd": delta,
                "independent_receipt_check": receipt_check,
            },
        }
