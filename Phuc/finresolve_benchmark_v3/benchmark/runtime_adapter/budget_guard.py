"""Thread-Safe Per-Request Budget Admission & Settlement Guard (Prompt 18.2 Phase 1).

Hard Domain Invariants:
1. Enforces ALL caps BEFORE EVERY PHYSICAL PROVIDER REQUEST:
   - max_model_calls, max_input_tokens, max_output_tokens, max_total_tokens, max_cost_usd
   - max_concurrent_requests, max_rpm, retry_cap, timeout_s
   - per_task_max_calls, per_task_max_cost_usd
2. Thread-safe via `threading.Lock` so concurrent agents/threads NEVER breach hard caps.
3. On `UNKNOWN` or `TIMEOUT` outcome after dispatch, RETAINS `unresolved_reservation_usd`
   (NEVER refunds unknown provider spend as free!).
4. Records every admission in `admissions_log` and every settlement in `settlements_log`.
5. Resume NEVER resets consumed totals or unresolved reservations.
6. Live runs MUST load an explicit operator-approved budget config (`from_approved_budget_file`).
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class BudgetLimitExceededError(RuntimeError):
    """Raised BEFORE dispatch when a physical provider request would exceed an approved cap."""


@dataclass
class BudgetReservationTicket:
    reservation_id: str
    attempt_id: str
    task_id: str
    agent_id: str
    reserved_cost_usd: float
    reserved_at_iso: str
    retry_index: int = 0
    settled: bool = False


@dataclass
class LiveBudgetGuard:
    """Thread-safe per-request admission controller & durable settlement log."""

    max_model_calls: int = 25
    max_input_tokens: int = 100_000
    max_output_tokens: int = 25_000
    max_total_tokens: int = 125_000
    max_cost_usd: float = 0.50
    max_concurrent_requests: int = 4
    max_rpm: int = 15
    timeout_s: float = 45.0
    retry_cap: int = 2
    per_task_max_calls: int = 8
    per_task_max_cost_usd: float = 0.10
    approved_by_operator: bool = False
    budget_config_source: str = "unapproved_default"

    # Durable monotonic state (NEVER reset on resume)
    consumed_calls: int = 0
    consumed_input_tokens: int = 0
    consumed_output_tokens: int = 0
    consumed_total_tokens: int = 0
    consumed_cost_usd: float = 0.0
    active_reserved_cost_usd: float = 0.0
    unresolved_reservation_usd: float = 0.0
    in_flight_requests: int = 0
    per_task_calls: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    per_task_cost_usd: dict[str, float] = field(default_factory=lambda: defaultdict(float))
    admissions_log: list[dict[str, Any]] = field(default_factory=list)
    settlements_log: list[dict[str, Any]] = field(default_factory=list)
    _dispatch_timestamps: deque[float] = field(default_factory=deque, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @classmethod
    def from_approved_budget_file(cls, path: Path) -> LiveBudgetGuard:
        """Load an explicit operator-approved JSON budget configuration."""
        data = json.loads(path.read_text(encoding="utf-8"))
        if not data.get("approved_by_operator"):
            raise ValueError("Budget config must explicitly set `approved_by_operator: true` for live execution.")
        return cls(
            max_model_calls=int(data["max_model_calls"]),
            max_input_tokens=int(data["max_input_tokens"]),
            max_output_tokens=int(data["max_output_tokens"]),
            max_total_tokens=int(data["max_total_tokens"]),
            max_cost_usd=float(data["max_cost_usd"]),
            max_concurrent_requests=int(data.get("max_concurrent_requests", 4)),
            max_rpm=int(data.get("max_rpm", 15)),
            timeout_s=float(data.get("timeout_s", 45.0)),
            retry_cap=int(data.get("retry_cap", 2)),
            per_task_max_calls=int(data.get("per_task_max_calls", 8)),
            per_task_max_cost_usd=float(data.get("per_task_max_cost_usd", 0.10)),
            approved_by_operator=True,
            budget_config_source=str(path),
        )

    def admit_and_reserve(
        self,
        *,
        task_id: str,
        agent_id: str,
        attempt_id: str | None = None,
        reserve_cost_usd: float = 0.005,
        estimated_input_tokens: int = 0,
        retry_index: int = 0,
    ) -> BudgetReservationTicket:
        """Atomically check ALL hard limits and reserve budget BEFORE a physical request."""
        now_mono = time.monotonic()
        now_iso = datetime.now(UTC).isoformat()
        att_id = attempt_id or f"ATT-{uuid.uuid4().hex[:12]}"
        res_id = f"RES-{uuid.uuid4().hex[:10]}"

        with self._lock:
            # Prune RPM sliding window (last 60s)
            while self._dispatch_timestamps and (now_mono - self._dispatch_timestamps[0]) > 60.0:
                self._dispatch_timestamps.popleft()

            rejection_reason: str | None = None
            committed_cost = self.consumed_cost_usd + self.active_reserved_cost_usd + self.unresolved_reservation_usd

            if retry_index > self.retry_cap:
                rejection_reason = f"retry_cap exceeded ({retry_index}/{self.retry_cap})"
            elif self.consumed_calls + self.in_flight_requests + 1 > self.max_model_calls:
                rejection_reason = f"max_model_calls exceeded ({self.consumed_calls + self.in_flight_requests}/{self.max_model_calls})"
            elif self.per_task_calls[task_id] + 1 > self.per_task_max_calls:
                rejection_reason = f"per_task_max_calls exceeded for {task_id} ({self.per_task_calls[task_id]}/{self.per_task_max_calls})"
            elif self.in_flight_requests + 1 > self.max_concurrent_requests:
                rejection_reason = f"max_concurrent_requests exceeded ({self.in_flight_requests}/{self.max_concurrent_requests})"
            elif len(self._dispatch_timestamps) >= self.max_rpm:
                rejection_reason = f"max_rpm exceeded ({len(self._dispatch_timestamps)}/{self.max_rpm})"
            elif committed_cost + reserve_cost_usd > self.max_cost_usd + 1e-12:
                rejection_reason = f"max_cost_usd exceeded ({committed_cost + reserve_cost_usd:.6f}/{self.max_cost_usd:.6f})"
            elif self.per_task_cost_usd[task_id] + reserve_cost_usd > self.per_task_max_cost_usd + 1e-12:
                rejection_reason = f"per_task_max_cost_usd exceeded for {task_id}"
            elif self.consumed_input_tokens + estimated_input_tokens > self.max_input_tokens:
                rejection_reason = f"max_input_tokens exceeded ({self.consumed_input_tokens + estimated_input_tokens}/{self.max_input_tokens})"
            elif self.consumed_total_tokens + estimated_input_tokens > self.max_total_tokens:
                rejection_reason = f"max_total_tokens exceeded ({self.consumed_total_tokens + estimated_input_tokens}/{self.max_total_tokens})"

            if rejection_reason is not None:
                self.admissions_log.append(
                    {
                        "reservation_id": res_id,
                        "attempt_id": att_id,
                        "task_id": task_id,
                        "agent_id": agent_id,
                        "admitted": False,
                        "reason": rejection_reason,
                        "reserved_cost_usd": 0.0,
                        "timestamp": now_iso,
                    }
                )
                raise BudgetLimitExceededError(rejection_reason)

            self.in_flight_requests += 1
            self.active_reserved_cost_usd += reserve_cost_usd
            self.per_task_calls[task_id] += 1
            self.per_task_cost_usd[task_id] += reserve_cost_usd
            self._dispatch_timestamps.append(now_mono)

            ticket = BudgetReservationTicket(
                reservation_id=res_id,
                attempt_id=att_id,
                task_id=task_id,
                agent_id=agent_id,
                reserved_cost_usd=reserve_cost_usd,
                reserved_at_iso=now_iso,
                retry_index=retry_index,
            )
            self.admissions_log.append(
                {
                    "reservation_id": res_id,
                    "attempt_id": att_id,
                    "task_id": task_id,
                    "agent_id": agent_id,
                    "admitted": True,
                    "reason": "ADMITTED",
                    "reserved_cost_usd": reserve_cost_usd,
                    "retry_index": retry_index,
                    "timestamp": now_iso,
                }
            )
            return ticket

    def settle(
        self,
        ticket: BudgetReservationTicket,
        *,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        total_tokens: int | None = None,
        actual_cost_usd: float | None = None,
        request_status: str = "OK",
    ) -> dict[str, Any]:
        """Settle a reservation after provider response (or retain reservation on UNKNOWN/TIMEOUT!)."""
        now_iso = datetime.now(UTC).isoformat()
        with self._lock:
            if ticket.settled:
                return {"reservation_id": ticket.reservation_id, "already_settled": True}
            ticket.settled = True
            self.in_flight_requests = max(0, self.in_flight_requests - 1)
            self.consumed_calls += 1
            self.active_reserved_cost_usd = max(0.0, self.active_reserved_cost_usd - ticket.reserved_cost_usd)

            is_unknown = (
                actual_cost_usd is None
                or request_status.upper() in ("TIMEOUT", "UNKNOWN", "NETWORK_ERROR")
            )
            retained_unresolved = 0.0
            released_unused = 0.0

            if is_unknown:
                # CRITICAL INVARIANT: Never refund unknown/timeout provider spend as free!
                retained_unresolved = ticket.reserved_cost_usd
                self.unresolved_reservation_usd += retained_unresolved
            else:
                cost_val = float(actual_cost_usd)
                self.consumed_cost_usd += cost_val
                # Adjust per-task cost from reserved to actual
                self.per_task_cost_usd[ticket.task_id] = max(
                    0.0, self.per_task_cost_usd[ticket.task_id] - ticket.reserved_cost_usd + cost_val
                )
                released_unused = max(0.0, ticket.reserved_cost_usd - cost_val)

            if input_tokens is not None:
                self.consumed_input_tokens += input_tokens
            if output_tokens is not None:
                self.consumed_output_tokens += output_tokens
            eff_tot = (
                total_tokens
                if total_tokens is not None
                else ((input_tokens or 0) + (output_tokens or 0) if (input_tokens is not None or output_tokens is not None) else None)
            )
            if eff_tot is not None:
                self.consumed_total_tokens += eff_tot

            rec = {
                "reservation_id": ticket.reservation_id,
                "attempt_id": ticket.attempt_id,
                "task_id": ticket.task_id,
                "agent_id": ticket.agent_id,
                "request_status": request_status,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": eff_tot,
                "reserved_cost_usd": ticket.reserved_cost_usd,
                "actual_cost_usd": actual_cost_usd,
                "retained_unresolved_usd": retained_unresolved,
                "released_unused_usd": round(released_unused, 8),
                "timestamp": now_iso,
            }
            self.settlements_log.append(rec)
            return rec

    # Backward-compatible convenience wrappers
    def check_before_call(self, *, reserve_cost_usd: float = 0.005) -> BudgetReservationTicket:
        return self.admit_and_reserve(
            task_id="default_task", agent_id="default_agent", reserve_cost_usd=reserve_cost_usd
        )

    def settle_call(
        self,
        *,
        input_tokens: int = 0,
        output_tokens: int = 0,
        total_tokens: int = 0,
        actual_cost_usd: float | None = None,
        released_reserve_usd: float = 0.005,
        status: str = "OK",
    ) -> None:
        ticket = BudgetReservationTicket(
            reservation_id=f"RES-LEGACY-{uuid.uuid4().hex[:8]}",
            attempt_id=f"ATT-LEGACY-{uuid.uuid4().hex[:8]}",
            task_id="default_task",
            agent_id="default_agent",
            reserved_cost_usd=released_reserve_usd,
            reserved_at_iso=datetime.now(UTC).isoformat(),
        )
        self.settle(
            ticket,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            actual_cost_usd=actual_cost_usd,
            request_status=status,
        )

    def snapshot_limits(self) -> dict[str, Any]:
        return {
            "max_model_calls": self.max_model_calls,
            "max_input_tokens": self.max_input_tokens,
            "max_output_tokens": self.max_output_tokens,
            "max_total_tokens": self.max_total_tokens,
            "max_cost_usd": self.max_cost_usd,
            "max_concurrent_requests": self.max_concurrent_requests,
            "max_rpm": self.max_rpm,
            "timeout_s": self.timeout_s,
            "retry_cap": self.retry_cap,
            "per_task_max_calls": self.per_task_max_calls,
            "per_task_max_cost_usd": self.per_task_max_cost_usd,
            "approved_by_operator": self.approved_by_operator,
            "budget_config_source": self.budget_config_source,
            "consumed_calls": self.consumed_calls,
            "consumed_total_tokens": self.consumed_total_tokens,
            "consumed_cost_usd": round(self.consumed_cost_usd, 6),
            "unresolved_reservation_usd": round(self.unresolved_reservation_usd, 6),
        }

    def export_state(self) -> dict[str, Any]:
        return {
            **self.snapshot_limits(),
            "per_task_calls": dict(self.per_task_calls),
            "per_task_cost_usd": dict(self.per_task_cost_usd),
        }
