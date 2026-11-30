"""Version contract shared by read projections; never rewrite historical verification."""

from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.actions import Verification
from app.models.cases import Case, CaseEvent
from app.models.simulator import SimOrder, SimPayment


def order_readback_still_matches(
    db: Session,
    sid: str,
    params: dict[str, Any],
    post: dict[str, Any],
) -> bool:
    """Read projection cannot keep a green result after its source snapshot changes."""
    if "observed_order_version" not in post:
        return True  # Legacy checks without an order snapshot retain version-only semantics.
    order = db.scalar(
        select(SimOrder).where(
            SimOrder.id == params.get("order_id"),
            SimOrder.session_id == sid,
        )
    )
    payment = db.scalar(
        select(SimPayment).where(
            SimPayment.id == params.get("payment_id"),
            SimPayment.session_id == sid,
        )
    )
    return bool(
        order
        and payment
        and order.version == post["observed_order_version"]
        and order.status == post.get("observed_order_status")
        and order.payment_status == post.get("observed_order_payment_status")
        and payment.status == "SUCCESS"
        and payment.verified_at is not None
        and payment.result_code == 0
        and payment.order_id == order.id
        and payment.amount == order.amount
        and payment.currency == order.currency
        and payment.merchant_id
    )


def covers_case_version(
    verification: Verification, case: Case, events: Iterable[CaseEvent]
) -> bool:
    """The checked version or its exact, audited completion is covered.

    VERIFYING(v) -> RESOLVED(v+1) is a lifecycle change, not a new business
    observation. Any further version change invalidates this proof. Legacy rows
    are supported only when their existing completion event binds both IDs.
    """
    if verification.case_id != case.id or verification.verdict != "PASSED":
        return False
    if verification.case_version == case.version:
        return True
    if case.state != "RESOLVED" or case.version != verification.case_version + 1:
        return False
    return any(
        e.type == "STATE_TRANSITION"
        and e.case_id == case.id
        and e.session_id == case.session_id
        and e.payload_json.get("from_state") == "VERIFYING"
        and e.payload_json.get("to_state") == "RESOLVED"
        and e.payload_json.get("version") == case.version
        and e.payload_json.get("verification_id") == verification.id
        and e.payload_json.get("execution_id") == verification.action_execution_id
        for e in events
    )
