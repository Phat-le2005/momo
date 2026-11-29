"""Authoritative Order Payment Status Reconciliation (Prompt 15.6.1 Section 14).

Eliminates the bug of picking the first payment row as the order's payment status.
Evaluates ALL payment attempts, order status, refund totals, and reconciliation flags
without hiding contradictions.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PaymentReconciliationResult:
    status: str  # PAID | PARTIALLY_REFUNDED | REFUNDED | PENDING | FAILED | UNPAID | CONFLICT
    total_succeeded_vnd: int
    total_refunded_vnd: int
    pending_refund_vnd: int
    attempts_count: int
    succeeded_count: int
    failed_count: int
    pending_count: int
    unknown_count: int
    has_contradiction: bool
    contradiction_reason: str | None


def reconcile_order_payment_status(
    order: dict[str, Any],
    payments: list[dict[str, Any]],
    refunds: list[dict[str, Any]] | None = None,
) -> PaymentReconciliationResult:
    """Derive authoritative payment status & contradiction flags from ALL payment attempts."""
    order_status = str(order.get("status") or "").strip().upper()
    order_recon = str(order.get("reconciliation_status") or "").strip().upper()
    raw_total = (
        order.get("total_vnd")
        if order.get("total_vnd") is not None
        else (order.get("total_amount_vnd") or order.get("amount_vnd") or 0)
    )
    order_total = int(raw_total or 0)

    # Deduplicate payment rows by payment_id/id
    seen_pids: set[str] = set()
    unique_pays: list[dict[str, Any]] = []
    for p in payments:
        pid = str(p.get("payment_id") or p.get("id") or "")
        if pid and pid in seen_pids:
            continue
        if pid:
            seen_pids.add(pid)
        unique_pays.append(p)

    succeeded = [
        p
        for p in unique_pays
        if str(p.get("status") or "").strip().upper()
        in ("SUCCEEDED", "PAID", "REFUNDED", "PARTIALLY_REFUNDED")
    ]
    failed = [
        p
        for p in unique_pays
        if str(p.get("status") or "").strip().upper() in ("FAILED", "CANCELLED", "EXPIRED")
    ]
    pending = [
        p
        for p in unique_pays
        if str(p.get("status") or "").strip().upper() in ("PENDING", "INITIATED", "PROCESSING")
    ]
    unknown = [
        p
        for p in unique_pays
        if str(p.get("status") or "").strip().upper() in ("UNKNOWN", "UNKNOWN_OUTCOME")
    ]

    total_succeeded = sum(int(p.get("amount_vnd") or 0) for p in succeeded)
    # Refunded & pending refund from authoritative payment fields or explicit refund records
    refunded_from_pays = sum(int(p.get("refunded_amount_vnd") or 0) for p in unique_pays)
    pending_ref_from_pays = sum(int(p.get("pending_refund_amount_vnd") or 0) for p in unique_pays)
    if refunds:
        refunded_from_recs = sum(
            int(r.get("amount_vnd") or 0)
            for r in refunds
            if str(r.get("status") or "").strip().upper() == "SUCCEEDED"
        )
        pending_ref_from_recs = sum(
            int(r.get("amount_vnd") or 0)
            for r in refunds
            if str(r.get("status") or "").strip().upper() == "PENDING"
        )
        total_refunded = max(refunded_from_pays, refunded_from_recs)
        pending_refund = max(pending_ref_from_pays, pending_ref_from_recs)
    else:
        total_refunded = refunded_from_pays
        pending_refund = pending_ref_from_pays

    any_pay_recon_req = any(bool(p.get("reconciliation_required")) for p in unique_pays)
    any_unsynced_succeeded = any(
        str(p.get("status") or "").strip().upper() == "SUCCEEDED"
        and p.get("is_synced_to_order") is False
        for p in succeeded
    )

    contradictions: list[str] = []
    if len(succeeded) > 1 and (order_total <= 0 or total_succeeded > order_total):
        contradictions.append("DUPLICATE_SUCCEEDED_PAYMENTS")
    if order_status == "CANCELLED" and succeeded and total_refunded < total_succeeded:
        contradictions.append("SUCCEEDED_PAYMENT_ON_CANCELLED_ORDER")
    if order_status == "PENDING_PAYMENT" and succeeded and any_unsynced_succeeded:
        contradictions.append("SUCCEEDED_PAYMENT_NOT_SYNCED_TO_ORDER")
    if order_recon == "RECONCILIATION_REQUIRED" or any_pay_recon_req:
        contradictions.append("RECONCILIATION_REQUIRED")
    if unknown:
        contradictions.append("UNKNOWN_PAYMENT_OUTCOME")
    if total_succeeded > 0 and total_refunded > total_succeeded:
        contradictions.append("EXCESSIVE_REFUND_AMOUNT")

    has_contradiction = len(contradictions) > 0
    contradiction_reason = ", ".join(contradictions) if contradictions else None

    # Determine authoritative status without masking severe contradictions
    if "DUPLICATE_SUCCEEDED_PAYMENTS" in contradictions:
        derived_status = "DUPLICATE_PAYMENT_CONFLICT"
    elif "SUCCEEDED_PAYMENT_ON_CANCELLED_ORDER" in contradictions:
        derived_status = "CONFLICT"
    elif succeeded:
        if total_refunded >= total_succeeded and total_succeeded > 0:
            derived_status = "REFUNDED"
        elif total_refunded > 0:
            derived_status = "PARTIALLY_REFUNDED"
        elif "SUCCEEDED_PAYMENT_NOT_SYNCED_TO_ORDER" in contradictions:
            derived_status = "CONFLICT"
        else:
            derived_status = "PAID"
    elif unknown:
        derived_status = "UNKNOWN_OUTCOME"
    elif pending:
        derived_status = "PENDING"
    elif failed:
        derived_status = "FAILED"
    else:
        raw_ord_pay = str(order.get("payment_status") or "").strip().upper()
        if raw_ord_pay:
            derived_status = raw_ord_pay
        elif order_status == "PENDING_PAYMENT":
            derived_status = "UNPAID"
        else:
            derived_status = "UNKNOWN"

    return PaymentReconciliationResult(
        status=derived_status,
        total_succeeded_vnd=total_succeeded,
        total_refunded_vnd=total_refunded,
        pending_refund_vnd=pending_refund,
        attempts_count=len(unique_pays),
        succeeded_count=len(succeeded),
        failed_count=len(failed),
        pending_count=len(pending),
        unknown_count=len(unknown),
        has_contradiction=has_contradiction,
        contradiction_reason=contradiction_reason,
    )
