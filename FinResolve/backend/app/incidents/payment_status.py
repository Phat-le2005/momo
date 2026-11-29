"""Authoritative Order Payment Status Reconciliation (Prompt 15.6.2 Sections 8 & 9).

Evaluates ALL payment attempts, exact order total vs paid amount (UNDERPAID / OVERPAID),
currency consistency, refund totals, reconciliation flags, and data completeness without
hiding contradictions or treating missing/truncated data as normal.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PaymentReconciliationResult:
    status: str  # PAID | UNDERPAID | OVERPAID | PARTIALLY_REFUNDED | REFUNDED | PENDING | CONFLICT
    order_total_vnd: int | None
    total_succeeded_vnd: int
    shortfall_vnd: int
    overpaid_vnd: int
    total_refunded_vnd: int
    pending_refund_vnd: int
    attempts_count: int
    succeeded_count: int
    failed_count: int
    pending_count: int
    unknown_count: int
    has_contradiction: bool
    contradiction_reason: str | None
    data_completeness: str = "COMPLETE"  # COMPLETE | PARTIAL | TRUNCATED | UNAVAILABLE


def reconcile_order_payment_status(
    order: dict[str, Any],
    payments: list[dict[str, Any]],
    refunds: list[dict[str, Any]] | None = None,
    *,
    payments_complete: bool = True,
    refunds_complete: bool = True,
) -> PaymentReconciliationResult:
    """Derive authoritative payment status, amount deltas, and contradictions from ALL attempts."""
    order_status = str(order.get("status") or "").strip().upper()
    order_recon = str(order.get("reconciliation_status") or "").strip().upper()
    order_currency = str(order.get("currency") or "VND").strip().upper()
    raw_total = (
        order.get("total_vnd")
        if order.get("total_vnd") is not None
        else (
            order.get("total_amount_vnd")
            if order.get("total_amount_vnd") is not None
            else order.get("amount_vnd")
        )
    )
    order_total: int | None = int(raw_total) if raw_total is not None else None
    completeness = "COMPLETE" if (payments_complete and refunds_complete) else "PARTIAL"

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

    shortfall_vnd = (
        max(0, order_total - total_succeeded)
        if (order_total is not None and order_total > 0 and succeeded)
        else 0
    )
    overpaid_vnd = (
        max(0, total_succeeded - order_total)
        if (order_total is not None and order_total > 0 and succeeded)
        else 0
    )

    any_pay_recon_req = any(bool(p.get("reconciliation_required")) for p in unique_pays)
    any_unsynced_succeeded = any(
        str(p.get("status") or "").strip().upper() == "SUCCEEDED"
        and p.get("is_synced_to_order") is False
        for p in succeeded
    )
    currency_mismatch = any(
        bool(p.get("currency")) and str(p.get("currency")).strip().upper() != order_currency
        for p in unique_pays
    )

    contradictions: list[str] = []
    if currency_mismatch:
        contradictions.append("CURRENCY_MISMATCH")
    if len(succeeded) > 1 and (
        order_total is None or order_total <= 0 or total_succeeded > order_total
    ):
        contradictions.append("DUPLICATE_SUCCEEDED_PAYMENTS")
    elif overpaid_vnd > 0:
        contradictions.append("OVERPAID_AMOUNT_MISMATCH")
    if shortfall_vnd > 0:
        contradictions.append("UNDERPAID_AMOUNT_MISMATCH")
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
    if not payments_complete:
        contradictions.append("INCOMPLETE_PAYMENT_DATA")
    if not refunds_complete:
        contradictions.append("INCOMPLETE_REFUND_DATA")

    has_contradiction = len(contradictions) > 0
    contradiction_reason = ", ".join(contradictions) if contradictions else None

    # Determine authoritative status without masking contradictions or incomplete data
    if "CURRENCY_MISMATCH" in contradictions:
        derived_status = "CONFLICT"
    elif "DUPLICATE_SUCCEEDED_PAYMENTS" in contradictions:
        derived_status = "DUPLICATE_PAYMENT_CONFLICT"
    elif "SUCCEEDED_PAYMENT_ON_CANCELLED_ORDER" in contradictions:
        derived_status = "CONFLICT"
    elif succeeded:
        if total_refunded >= total_succeeded and total_succeeded > 0 and refunds_complete:
            derived_status = "REFUNDED"
        elif total_refunded > 0 and payments_complete and refunds_complete:
            derived_status = "PARTIALLY_REFUNDED"
        elif "SUCCEEDED_PAYMENT_NOT_SYNCED_TO_ORDER" in contradictions:
            derived_status = "CONFLICT"
        elif shortfall_vnd > 0:
            derived_status = "UNDERPAID"
        elif overpaid_vnd > 0:
            derived_status = "OVERPAID"
        elif not payments_complete or not refunds_complete:
            derived_status = "UNKNOWN"
        elif unknown:
            derived_status = "UNKNOWN_OUTCOME"
        elif order_total is None or order_total <= 0:
            derived_status = "UNKNOWN"
        else:
            derived_status = "PAID"
    elif unknown or not payments_complete:
        derived_status = "UNKNOWN_OUTCOME" if unknown else "UNKNOWN"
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
        order_total_vnd=order_total,
        total_succeeded_vnd=total_succeeded,
        shortfall_vnd=shortfall_vnd,
        overpaid_vnd=overpaid_vnd,
        total_refunded_vnd=total_refunded,
        pending_refund_vnd=pending_refund,
        attempts_count=len(unique_pays),
        succeeded_count=len(succeeded),
        failed_count=len(failed),
        pending_count=len(pending),
        unknown_count=len(unknown),
        has_contradiction=has_contradiction,
        contradiction_reason=contradiction_reason,
        data_completeness=completeness,
    )
