"""Read database receipts for the successful UW01 journeys in isolated Compose."""

from __future__ import annotations

import json
import os
import sys

from sqlalchemy import func, select


def shop(proofs: dict[str, dict]) -> dict:
    from app.db.session import get_sessionmaker
    from app.models.entities import (
        CommerceEvent,
        Complaint,
        EventOutbox,
        InventoryReservation,
        Order,
        Payment,
        RefundRequest,
        RefundTransaction,
        VoucherRedemption,
    )

    result = {}
    with get_sessionmaker()() as db:
        for journey in ("J02", "J03"):
            if journey not in proofs:
                continue
            row = proofs[journey]
            order = db.get(Order, row["order"])
            assert order is not None
            order_count = db.scalar(
                select(func.count()).select_from(Order).where(
                    Order.merchant_id == order.merchant_id,
                    Order.commerce_session_id == order.commerce_session_id,
                    Order.customer_id == order.customer_id,
                    Order.idempotency_key == order.idempotency_key,
                )
            )
            payment_count = db.scalar(
                select(func.count()).select_from(Payment).where(Payment.order_id == order.id)
            )
            reservations = db.scalars(
                select(InventoryReservation).where(InventoryReservation.order_id == order.id)
            ).all()
            voucher_count = db.scalar(
                select(func.count()).select_from(VoucherRedemption)
                .where(VoucherRedemption.order_id == order.id)
            )
            outbox = dict(
                db.execute(
                    select(CommerceEvent.event_type, func.count())
                    .join(EventOutbox, EventOutbox.commerce_event_id == CommerceEvent.id)
                    .where(CommerceEvent.order_id == order.id)
                    .group_by(CommerceEvent.event_type)
                ).all()
            )
            assert order_count == payment_count == len(reservations) == 1
            assert reservations[0].quantity == (2 if journey == "J02" else 1)
            assert voucher_count == (1 if journey == "J02" else 0)
            assert outbox and all(count == 1 for count in outbox.values())
            if journey == "J03":
                assert row["live"] and order.live_session_id == row["live"]
            result[journey] = {
                "orders_in_intent": order_count,
                "payments": payment_count,
                "reservation_rows": len(reservations),
                "reserved_quantity": reservations[0].quantity,
                "voucher_redemptions": voucher_count,
                "outbox": outbox,
                "live": order.live_session_id,
            }
        if "J05" in proofs:
            support = proofs["J05"]
            complaint = db.get(Complaint, support["complaint"])
            refund = db.get(RefundRequest, support["refund"])
            assert complaint is not None and refund is not None
            assert complaint.order_id == refund.order_id == support["order"]
            assert complaint.evidence_kind == "CLAIM" and complaint.merchant_response
            assert refund.status == "REJECTED" and refund.merchant_note
            transaction_count = db.scalar(
                select(func.count()).select_from(RefundTransaction)
                .where(RefundTransaction.payment_id == refund.payment_id)
            )
            assert transaction_count == 0
            result["J05"] = {
                "complaint_evidence": complaint.evidence_kind,
                "merchant_response_saved": bool(complaint.merchant_response),
                "refund_status": refund.status,
                "refund_transactions": transaction_count,
            }
    return result


def finresolve(proofs: dict[str, dict]) -> dict:
    from app.db.session import get_sessionmaker
    from app.models import MerchantWorkItem, RecoveryCommand

    result = {}
    with get_sessionmaker()() as db:
        if "J07" in proofs:
            row = proofs["J07"]
            command = db.get(RecoveryCommand, row["execution"])
            assert command and command.state == "VERIFIED"
            assert command.case_id == row["case"]
            result["J07"] = {"verified_command": command.id, "case": command.case_id}
        if "J08" in proofs:
            work = db.get(MerchantWorkItem, proofs["J08"]["work"])
            assert work and work.state == "ACKNOWLEDGED"
            result["J08"] = {"work": work.id, "state": work.state, "version": work.version}
    return result


if __name__ == "__main__":
    if os.environ.get("UW01_PROJECT") not in {
        "finresolve-uw01-candidate",
        "finresolve-uw01-candidate-final",
        "finresolve-uw01-candidate-workflow",
        "finresolve-ux01-candidate",
        "finresolve-ux01-candidate-workflow",
        "finresolve-riec01-legacy",
        "finresolve-riec01-adaptive-workflow",
        "finresolve-prpe01-legacy",
        "finresolve-prpe01-adaptive-workflow",
        "finresolve-uoi01-legacy",
        "finresolve-uoi01-adaptive-workflow",
    }:
        raise SystemExit("Requires the dedicated UW01 Compose project")
    observations = {
        row["journey"]: row for row in json.load(sys.stdin) if row.get("status") == "PASS"
    }
    mode = sys.argv[1]
    if mode not in {"shop", "finresolve"}:
        raise SystemExit("Mode must be shop or finresolve")
    print(json.dumps(shop(observations) if mode == "shop" else finresolve(observations), sort_keys=True))
