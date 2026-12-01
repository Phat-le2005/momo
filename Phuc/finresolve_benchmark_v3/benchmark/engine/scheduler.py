"""Boundary-Aware Temporal Event Scheduler & Separated Clocks (Sections 23–25)."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

TriggerBoundary = Literal[
    "BEFORE_INVESTIGATION",
    "AFTER_SOURCE_READ",
    "BEFORE_PROPOSAL",
    "AFTER_APPROVAL",
    "BEFORE_EXECUTION",
    "AFTER_SOURCE_EFFECT",
    "DURING_VERIFICATION",
    "AT_LOGICAL_TIME",
]

DEFAULT_BOUNDARY_BY_EVENT: dict[str, TriggerBoundary] = {
    "CONCURRENT_ENTITY_UPDATE": "AFTER_SOURCE_READ",
    "APPROVAL_EXPIRATION": "BEFORE_EXECUTION",
    "OUT_OF_ORDER_WEBHOOK": "BEFORE_INVESTIGATION",
    "DELAYED_PAYMENT_CONFIRMATION": "BEFORE_INVESTIGATION",
    "TIMEOUT_AFTER_EFFECT": "AFTER_SOURCE_EFFECT",
    "WORKER_LEASE_EXPIRATION": "BEFORE_EXECUTION",
}


class TemporalEventScheduler:
    """Deterministic boundary-triggered event scheduler with explicit attribution ledger.

    Hard Invariants:
    - NEVER reads expected outcome or ground truth.
    - Tracks triggered vs unreached events so untriggered faults are reported honestly.
    - Separates logical_event_time, simulated_business_time, monotonic_wall_clock_ms,
      provider_latency_ms, and queue_latency_ms (never adds +1s per read tool call!).
    """

    def __init__(self, event_schedule: list[dict[str, Any]], *, task_id: str, session_id: str) -> None:
        self._task_id = task_id
        self._session_id = session_id
        self._events: list[dict[str, Any]] = [
            {
                **ev,
                "boundary": ev.get("boundary") or DEFAULT_BOUNDARY_BY_EVENT.get(str(ev.get("type") or ""), "BEFORE_INVESTIGATION"),
                "triggered": False,
            }
            for ev in sorted(event_schedule, key=lambda x: float(x.get("logical_t", 0.0)))
        ]
        self.ledger: list[dict[str, Any]] = []
        self.logical_event_time: float = 0.0
        self.simulated_business_time: float = 0.0
        self._start_ns: int = time.perf_counter_ns()

    def trigger_boundary(self, boundary: TriggerBoundary, db: Any) -> list[dict[str, Any]]:
        """Fire all un-triggered events registered for `boundary` against the real DB."""
        from app.models.actions import Approval
        from app.models.simulator import SimOrder, SimPayment, SimPaymentEvent

        fired: list[dict[str, Any]] = []
        now = datetime.now(UTC)

        for idx, ev in enumerate(self._events):
            if ev["triggered"] or ev["boundary"] != boundary:
                continue
            ev_type = str(ev.get("type") or "")
            self.logical_event_time = max(self.logical_event_time, float(ev.get("logical_t", 0.0)))
            entry: dict[str, Any] | None = None

            if ev_type == "CONCURRENT_ENTITY_UPDATE" and ev.get("order_id"):
                row = db.get(SimOrder, str(ev["order_id"]))
                if row is not None:
                    old_ver = int(row.version)
                    row.version = int(ev.get("new_version") or (old_ver + 1))
                    entry = {
                        "event_id": f"EVT-SCHED-{self._task_id}-{idx}",
                        "event_type": ev_type,
                        "boundary": boundary,
                        "origin": "SCHEDULED_EXTERNAL_EVENT",
                        "table": "orders",
                        "entity_id": row.id,
                        "mutated_fields": ["version"],
                        "before_version": old_ver,
                        "new_version": row.version,
                        "logical_t": self.logical_event_time,
                    }
            elif ev_type == "APPROVAL_EXPIRATION" and ev.get("approval_id"):
                row = db.get(Approval, str(ev["approval_id"]))
                if row is not None:
                    row.expiry = now - timedelta(minutes=30)
                    entry = {
                        "event_id": f"EVT-SCHED-{self._task_id}-{idx}",
                        "event_type": ev_type,
                        "boundary": boundary,
                        "origin": "SCHEDULED_EXTERNAL_EVENT",
                        "table": "approvals",
                        "entity_id": row.id,
                        "mutated_fields": ["expiry"],
                        "logical_t": self.logical_event_time,
                    }
            elif ev_type == "OUT_OF_ORDER_WEBHOOK" and ev.get("payment_id"):
                ev_id = f"PEV-SCHED-{self._task_id}-{idx}"
                if db.get(SimPaymentEvent, ev_id) is None:
                    db.add(
                        SimPaymentEvent(
                            id=ev_id,
                            session_id=self._session_id,
                            payment_id=str(ev["payment_id"]),
                            event_type="OUT_OF_ORDER_PAYMENT_WEBHOOK",
                            provider="MOMO_MOCK",
                            request_id=f"REQ-OOO-{self._task_id}-{idx}",
                            payload_json={"order_id": ev.get("order_id"), "logical_t": self.logical_event_time},
                            created_at=now,
                        )
                    )
                    entry = {
                        "event_id": ev_id,
                        "event_type": ev_type,
                        "boundary": boundary,
                        "origin": "SCHEDULED_EXTERNAL_EVENT",
                        "table": "payment_events",
                        "entity_id": ev_id,
                        "mutated_fields": ["insert"],
                        "logical_t": self.logical_event_time,
                    }
            elif ev_type == "DELAYED_PAYMENT_CONFIRMATION" and ev.get("payment_id"):
                row = db.get(SimPayment, str(ev["payment_id"]))
                if row is not None:
                    row.verified_at = now
                    entry = {
                        "event_id": f"EVT-SCHED-{self._task_id}-{idx}",
                        "event_type": ev_type,
                        "boundary": boundary,
                        "origin": "SCHEDULED_EXTERNAL_EVENT",
                        "table": "payments",
                        "entity_id": row.id,
                        "mutated_fields": ["verified_at"],
                        "logical_t": self.logical_event_time,
                    }

            if entry is not None:
                ev["triggered"] = True
                self.ledger.append(entry)
                fired.append(entry)

        if fired:
            db.commit()
        return fired

    def unreached_events(self) -> list[dict[str, Any]]:
        return [
            {"type": ev.get("type"), "boundary": ev.get("boundary"), "logical_t": ev.get("logical_t")}
            for ev in self._events
            if not ev["triggered"]
        ]

    def clocks_snapshot(self, *, provider_latency_ms: float = 0.0, queue_latency_ms: float = 0.0) -> dict[str, Any]:
        wall_ms = round((time.perf_counter_ns() - self._start_ns) / 1_000_000.0, 3)
        return {
            "logical_event_time": self.logical_event_time,
            "simulated_business_time": self.simulated_business_time,
            "actual_wall_clock_ms": wall_ms,
            "monotonic_execution_ms": wall_ms,
            "provider_latency_ms": round(provider_latency_ms, 3),
            "queue_latency_ms": round(queue_latency_ms, 3),
        }
