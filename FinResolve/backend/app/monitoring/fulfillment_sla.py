"""Fulfillment SLA Policy & Technical-Block Classification (Prompt 15.6.1 Section 11).

Distinguishes normal merchant fulfillment work (ON_TRACK, DUE_SOON, OVERDUE) from
technically blocked orders (TECHNICALLY_BLOCKED) and unconfigured SLA (UNKNOWN).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any


@dataclass(frozen=True)
class FulfillmentSlaPolicy:
    """Explicitly configured sandbox/merchant SLA thresholds by order status."""

    confirmed_sla_seconds: int | None = 1800
    processing_sla_seconds: int | None = 3600
    due_soon_ratio: float = 0.8

    def sla_seconds_for_status(self, status: str) -> int | None:
        st = (status or "").strip().upper()
        if st == "CONFIRMED":
            return self.confirmed_sla_seconds
        if st == "PROCESSING":
            return self.processing_sla_seconds
        return None


def resolve_merchant_fulfillment_policy(
    merchant_id: str,
    *,
    default_confirmed_seconds: int | None = 1800,
    default_processing_seconds: int | None = 3600,
    merchant_overrides: dict[str, dict[str, int | None]] | None = None,
) -> FulfillmentSlaPolicy:
    """Resolve fulfillment SLA policy with priority: merchant override > sandbox default > None."""
    mid = (merchant_id or "").strip()
    if merchant_overrides and mid in merchant_overrides:
        cfg = merchant_overrides[mid]
        return FulfillmentSlaPolicy(
            confirmed_sla_seconds=cfg.get("confirmed_sla_seconds"),
            processing_sla_seconds=cfg.get("processing_sla_seconds"),
        )
    return FulfillmentSlaPolicy(
        confirmed_sla_seconds=default_confirmed_seconds,
        processing_sla_seconds=default_processing_seconds,
    )


@dataclass(frozen=True)
class FulfillmentSlaEvaluation:
    state: str  # ON_TRACK | DUE_SOON | OVERDUE | TECHNICALLY_BLOCKED | UNKNOWN
    deadline_at: str | None
    elapsed_seconds: float
    overdue_seconds: float
    sla_seconds: int | None
    sla_source: str  # ORDER_DEADLINE | CONFIGURED_STATUS_SLA | UNCONFIGURED
    technically_blocked: bool
    payment_contradiction: bool
    block_reason: str | None


def _parse_iso_utc(raw: Any) -> datetime | None:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=UTC)
    if isinstance(raw, str) and raw.strip():
        try:
            dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
            return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
        except ValueError:
            return None
    return None


def evaluate_order_fulfillment_sla(
    order: dict[str, Any],
    *,
    observed_at: datetime,
    policy: FulfillmentSlaPolicy | None = None,
    order_payments: list[dict[str, Any]] | None = None,
) -> FulfillmentSlaEvaluation:
    """Classify an order's fulfillment SLA state using authoritative order & payment facts."""
    eff_policy = policy or FulfillmentSlaPolicy()
    status = str(order.get("status") or "").strip().upper()
    ref_time = _parse_iso_utc(order.get("updated_at")) or _parse_iso_utc(order.get("created_at"))
    elapsed_s = max(0.0, (observed_at - ref_time).total_seconds()) if ref_time is not None else 0.0

    # Check for technical blocks / payment contradictions before blaming merchant SLA
    recon_status = str(order.get("reconciliation_status") or "").strip().upper()
    payments = list(order_payments or [])
    pay_recon_req = any(bool(p.get("reconciliation_required")) for p in payments)
    pay_unsynced_succeeded = any(
        str(p.get("status") or "").upper() == "SUCCEEDED" and not bool(p.get("is_synced_to_order"))
        for p in payments
    )
    payment_contradiction = (
        recon_status == "RECONCILIATION_REQUIRED" or pay_recon_req or pay_unsynced_succeeded
    )
    technically_blocked = bool(order.get("technically_blocked")) or payment_contradiction
    block_reason: str | None = None
    if recon_status == "RECONCILIATION_REQUIRED" or pay_recon_req:
        block_reason = "RECONCILIATION_REQUIRED"
    elif pay_unsynced_succeeded:
        block_reason = "UNSYNCED_PAYMENT_BLOCK"
    elif bool(order.get("technically_blocked")):
        block_reason = "ORDER_TRANSITION_BLOCKED"

    # Determine authoritative deadline (explicit order deadline > configured policy > UNKNOWN)
    explicit_deadline = _parse_iso_utc(
        order.get("fulfillment_deadline_at") or order.get("sla_deadline_at")
    )
    sla_seconds: int | None = None
    sla_source = "UNCONFIGURED"
    deadline_dt: datetime | None = None

    if explicit_deadline is not None:
        deadline_dt = explicit_deadline
        sla_source = "ORDER_DEADLINE"
        if ref_time is not None:
            sla_seconds = max(1, int((explicit_deadline - ref_time).total_seconds()))
    else:
        cfg_sla = eff_policy.sla_seconds_for_status(status)
        if cfg_sla is not None and cfg_sla > 0 and ref_time is not None:
            sla_seconds = cfg_sla
            deadline_dt = ref_time + timedelta(seconds=cfg_sla)
            sla_source = "CONFIGURED_STATUS_SLA"

    if deadline_dt is None:
        return FulfillmentSlaEvaluation(
            state="TECHNICALLY_BLOCKED" if technically_blocked else "UNKNOWN",
            deadline_at=None,
            elapsed_seconds=round(elapsed_s, 1),
            overdue_seconds=0.0,
            sla_seconds=None,
            sla_source=sla_source,
            technically_blocked=technically_blocked,
            payment_contradiction=payment_contradiction,
            block_reason=block_reason,
        )

    overdue_s = max(0.0, (observed_at - deadline_dt).total_seconds())
    if technically_blocked:
        state = "TECHNICALLY_BLOCKED"
    elif overdue_s > 0.0:
        state = "OVERDUE"
    elif sla_seconds is not None and elapsed_s >= float(sla_seconds) * eff_policy.due_soon_ratio:
        state = "DUE_SOON"
    else:
        state = "ON_TRACK"

    return FulfillmentSlaEvaluation(
        state=state,
        deadline_at=deadline_dt.isoformat(),
        elapsed_seconds=round(elapsed_s, 1),
        overdue_seconds=round(overdue_s, 1),
        sla_seconds=sla_seconds,
        sla_source=sla_source,
        technically_blocked=technically_blocked,
        payment_contradiction=payment_contradiction,
        block_reason=block_reason,
    )
