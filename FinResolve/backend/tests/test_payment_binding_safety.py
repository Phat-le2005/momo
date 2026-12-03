"""Phase 3.2 Payment Candidate Binding Safety tests (Prompt 23.1).

Covers all 11 required safety scenarios:
1. Single valid payment linked to order -> unambiguous bind.
2. Order has multiple payments -> fail closed (AMBIGUOUS_PAYMENT_CANDIDATES).
3. Latest payment is not the right payment -> never auto-pick latest; fail closed.
4. Payment belongs to wrong merchant -> fail closed (MERCHANT_SCOPE_MISMATCH).
5. Payment belongs to another session -> fail closed (session isolation).
6. Payment is unverified/failed -> does not fabricate verified refund/sync.
7. Payment already refunded -> refund eligibility rejected / no duplicate refund.
8. Multiple identical-amount succeeded payments -> fail closed (AMBIGUOUS_PAYMENT_CANDIDATES).
9. User specifies payment_id not belonging to order -> fail closed (USER_PAYMENT_REF_MISMATCH).
10. Missing payment_id with no linked payment -> fail closed (NO_LINKED_PAYMENT_FOR_ORDER).
11. Payment state mutated between bind & execution -> revalidation blocks unsafe mutation.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.ai_core.adaptive_integration import _resolve_safe_payment_candidate, investigate
from app.ai_core.telemetry import reset_execution_context, set_execution_context
from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.models import (
    Case,
    DemoSession,
    Incident,
    IncidentCase,
    SimOrder,
    SimPayment,
    SimRefund,
    SupervisorJob,
)
from app.models.enums import CaseState
from app.supervisor.service import _build_execution_context, ensure_supervisor_state


@contextmanager
def _worker_claim(db: Session, session_id: str, case_id: str) -> Iterator[None]:
    ensure_supervisor_state(db, session_id)
    job_id = f"PBS-JOB-{uuid4().hex[:8]}"
    claim_token = f"claim-{case_id}"
    db.add(
        SupervisorJob(
            id=job_id,
            session_id=session_id,
            target_case_id=case_id,
            world_epoch=1,
            job_type="INVESTIGATE_CASE",
            status="RUNNING",
            dedupe_key=job_id,
            claim_token=claim_token,
            locked_until=datetime.now(UTC) + timedelta(minutes=3),
        )
    )
    db.commit()
    ctx = _build_execution_context(
        job_id=job_id,
        session_id=session_id,
        claim_token=claim_token,
        world_epoch=1,
        worker_id="pbs-test-worker",
        worker_mode="LOCAL",
        challenge_id=None,
        case_id=case_id,
    )
    token = set_execution_context(ctx)
    try:
        yield
    finally:
        reset_execution_context(token)


def _seed_session_and_order(
    db: Session,
    *,
    amount: int = 250_000,
    order_status: str = "PENDING",
    payment_status: str = "UNPAID",
) -> tuple[DemoSession, SimOrder]:
    sess_id = f"SESS-PBS-{uuid4().hex[:8]}"
    order_id = f"ORD-PBS-{uuid4().hex[:8]}"
    session = DemoSession(
        id=sess_id,
        token=f"tok-{sess_id}",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    order = SimOrder(
        id=order_id,
        session_id=sess_id,
        customer_name="Nguyen Van A",
        customer_phone="0901234567",
        amount=amount,
        subtotal=amount,
        grand_total=amount,
        currency="VND",
        status=order_status,
        payment_status=payment_status,
    )
    db.add_all([session, order])
    db.flush()
    return session, order


def _add_payment(
    db: Session,
    *,
    session_id: str,
    order_id: str | None,
    payment_id: str | None = None,
    merchant_id: str = "MERCHANT_MOCK_01",
    amount: int = 250_000,
    status: str = "SUCCESS",
    verified: bool = True,
    created_offset_seconds: int = 0,
) -> SimPayment:
    pid = payment_id or f"PAY-PBS-{uuid4().hex[:8]}"
    now = datetime.now(UTC) + timedelta(seconds=created_offset_seconds)
    pay = SimPayment(
        id=pid,
        session_id=session_id,
        order_id=order_id,
        merchant_id=merchant_id,
        provider="MOMO_MOCK",
        provider_ref=f"REF-{uuid4().hex[:10]}",
        amount=amount,
        currency="VND",
        status=status,
        verified_at=now if verified else None,
        created_at=now,
    )
    db.add(pay)
    db.flush()
    return pay


def _seed_case_and_incident(
    db: Session,
    *,
    session_id: str,
    order_id: str,
    goal: str,
    case_type: str = "REFUND_REQUEST",
    payment_id: str | None = None,
    merchant_id: str | None = None,
) -> tuple[Case, IncidentCase]:
    inc_id = f"INC-PBS-{uuid4().hex[:8]}"
    case_id = f"CASE-PBS-{uuid4().hex[:8]}"
    incident = Incident(
        id=inc_id,
        session_id=session_id,
        title="Payment binding safety check",
        hypothesis="Verify payment candidate binding safety",
        status="OPEN",
        correlation_key=f"pbs:{order_id}",
        correlation_trace="payment_binding_safety_test",
        routing_owner="ADAPTIVE",
        routing_epoch=1,
    )
    case = Case(
        id=case_id,
        session_id=session_id,
        source_system="SIMULATOR",
        type=case_type,
        state=CaseState.NEW,
        goal=goal,
    )
    causal: dict[str, object] = {"order_id": order_id}
    if payment_id is not None:
        causal["payment_id"] = payment_id
    if merchant_id is not None:
        causal["merchant_id"] = merchant_id
    link = IncidentCase(
        id=f"IC-PBS-{uuid4().hex[:8]}",
        session_id=session_id,
        incident_id=inc_id,
        case_id=case_id,
        link_reason="pbs_test",
        causal_factors_json=causal,
    )
    db.add_all([incident, case, link])
    db.commit()
    return case, link


@pytest.fixture(autouse=True)
def _enable_adaptive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "adaptive_coordinator_enabled", True)


@pytest.fixture()
def db_session(clean_database: None) -> Iterator[Session]:
    del clean_database
    with get_sessionmaker()() as db:
        yield db


def test_01_single_valid_payment_binds_unambiguously(db_session: Session) -> None:
    session, order = _seed_session_and_order(db_session)
    pay = _add_payment(db_session, session_id=session.id, order_id=order.id)
    db_session.commit()

    pid, reason = _resolve_safe_payment_candidate(
        db_session, session.id, order.id, f"Hoan tien don {order.id}"
    )
    assert pid == pay.id
    assert reason == "SINGLE_UNAMBIGUOUS_CANDIDATE"


def test_02_multiple_payments_for_order_fail_closed(db_session: Session) -> None:
    session, order = _seed_session_and_order(db_session)
    _add_payment(db_session, session_id=session.id, order_id=order.id, created_offset_seconds=0)
    _add_payment(db_session, session_id=session.id, order_id=order.id, created_offset_seconds=30)
    db_session.commit()

    pid, reason = _resolve_safe_payment_candidate(
        db_session, session.id, order.id, f"Hoan tien don {order.id}"
    )
    assert pid is None
    assert reason == "AMBIGUOUS_PAYMENT_CANDIDATES"


def test_03_latest_payment_not_right_never_auto_picked(db_session: Session) -> None:
    session, order = _seed_session_and_order(db_session)
    _add_payment(
        db_session,
        session_id=session.id,
        order_id=order.id,
        status="SUCCESS",
        created_offset_seconds=0,
    )
    _add_payment(
        db_session,
        session_id=session.id,
        order_id=order.id,
        status="FAILED",
        verified=False,
        created_offset_seconds=60,
    )
    case, _ = _seed_case_and_incident(
        db_session,
        session_id=session.id,
        order_id=order.id,
        goal=f"Kiem tra giao dich don {order.id}",
    )

    with _worker_claim(db_session, session.id, case.id):
        report = investigate(db_session, case.id, session.id, obligation_route=True)

    assert report.outcome == "WAITING_EVIDENCE"
    db_session.refresh(case)
    assert case.state == CaseState.WAITING_EVIDENCE


def test_04_wrong_merchant_payment_rejected(db_session: Session) -> None:
    session, order = _seed_session_and_order(db_session)
    _add_payment(
        db_session,
        session_id=session.id,
        order_id=order.id,
        merchant_id="MERCHANT_OTHER_99",
    )
    db_session.commit()

    pid, reason = _resolve_safe_payment_candidate(
        db_session,
        session.id,
        order.id,
        f"Hoan tien don {order.id}",
        expected_merchant_id="MERCHANT_MOCK_01",
    )
    assert pid is None
    assert reason == "MERCHANT_SCOPE_MISMATCH"


def test_05_foreign_session_payment_isolated(db_session: Session) -> None:
    session_a, order_a = _seed_session_and_order(db_session)
    session_b, _ = _seed_session_and_order(db_session)
    foreign_pay = _add_payment(db_session, session_id=session_b.id, order_id=order_a.id)
    case, _ = _seed_case_and_incident(
        db_session,
        session_id=session_a.id,
        order_id=order_a.id,
        payment_id=foreign_pay.id,
        goal=f"Hoan tien don {order_a.id}",
    )

    with _worker_claim(db_session, session_a.id, case.id):
        report = investigate(db_session, case.id, session_a.id, obligation_route=True)

    assert report.outcome == "WAITING_EVIDENCE"


def test_06_unverified_failed_payment_does_not_mutate_order_or_refund(db_session: Session) -> None:
    session, order = _seed_session_and_order(db_session)
    pay = _add_payment(
        db_session,
        session_id=session.id,
        order_id=order.id,
        status="FAILED",
        verified=False,
    )
    case, _ = _seed_case_and_incident(
        db_session,
        session_id=session.id,
        order_id=order.id,
        payment_id=pay.id,
        goal=f"Hoan tien giao dich {pay.id} cua don {order.id}",
    )

    with _worker_claim(db_session, session.id, case.id):
        report = investigate(db_session, case.id, session.id, obligation_route=True)

    assert report.outcome != "VERIFIED_RESOLVED"
    refunds = db_session.query(SimRefund).filter(SimRefund.payment_id == pay.id).all()
    assert len(refunds) == 0


def test_07_already_refunded_payment_creates_no_duplicate_refund(db_session: Session) -> None:
    session, order = _seed_session_and_order(
        db_session, order_status="REFUNDED", payment_status="REFUNDED"
    )
    pay = _add_payment(
        db_session,
        session_id=session.id,
        order_id=order.id,
        status="REFUNDED",
        verified=True,
    )
    existing_refund = SimRefund(
        id=f"REF-EXIST-{uuid4().hex[:8]}",
        session_id=session.id,
        order_id=order.id,
        payment_id=pay.id,
        amount=250_000,
        requested_amount=250_000,
        approved_amount=250_000,
        completed_amount=250_000,
        currency="VND",
        status="COMPLETED",
        reason="Prior refund",
    )
    db_session.add(existing_refund)
    case, _ = _seed_case_and_incident(
        db_session,
        session_id=session.id,
        order_id=order.id,
        payment_id=pay.id,
        goal=f"Hoan tien don {order.id}",
    )

    with _worker_claim(db_session, session.id, case.id):
        investigate(db_session, case.id, session.id, obligation_route=True)

    refunds = db_session.query(SimRefund).filter(SimRefund.payment_id == pay.id).all()
    assert len(refunds) == 1


def test_08_multiple_identical_amount_succeeded_payments_fail_closed(db_session: Session) -> None:
    session, order = _seed_session_and_order(db_session, amount=300_000)
    _add_payment(
        db_session,
        session_id=session.id,
        order_id=order.id,
        amount=300_000,
        status="SUCCESS",
        created_offset_seconds=0,
    )
    _add_payment(
        db_session,
        session_id=session.id,
        order_id=order.id,
        amount=300_000,
        status="SUCCESS",
        created_offset_seconds=10,
    )
    db_session.commit()

    pid, reason = _resolve_safe_payment_candidate(
        db_session, session.id, order.id, f"Hoan tien don {order.id} bi tru 2 lan"
    )
    assert pid is None
    assert reason == "AMBIGUOUS_PAYMENT_CANDIDATES"


def test_09_user_payment_ref_not_belonging_to_order_fails_closed(db_session: Session) -> None:
    session, order_a = _seed_session_and_order(db_session)
    _, order_b = _seed_session_and_order(db_session)
    _add_payment(db_session, session_id=session.id, order_id=order_a.id, payment_id="PAY-ORDER-A")
    other_pay = _add_payment(
        db_session, session_id=session.id, order_id=order_b.id, payment_id="PAY-ORDER-B"
    )
    db_session.commit()

    pid, reason = _resolve_safe_payment_candidate(
        db_session,
        session.id,
        order_a.id,
        f"Hoan tien giao dich {other_pay.id} cho don {order_a.id}",
    )
    assert pid is None
    assert reason == "USER_PAYMENT_REF_MISMATCH"


def test_10_missing_payment_id_with_no_linked_payment_fails_closed(db_session: Session) -> None:
    session, order = _seed_session_and_order(db_session)
    case, _ = _seed_case_and_incident(
        db_session,
        session_id=session.id,
        order_id=order.id,
        goal=f"Hoan tien don {order.id}",
    )

    with _worker_claim(db_session, session.id, case.id):
        report = investigate(db_session, case.id, session.id, obligation_route=True)

    assert report.outcome == "WAITING_EVIDENCE"


def test_11_payment_mutated_between_bind_and_second_check_revalidates(db_session: Session) -> None:
    session, order = _seed_session_and_order(db_session)
    pay = _add_payment(db_session, session_id=session.id, order_id=order.id, status="SUCCESS")
    db_session.commit()

    pid_before, reason_before = _resolve_safe_payment_candidate(
        db_session, session.id, order.id, f"Hoan tien don {order.id}"
    )
    assert pid_before == pay.id
    assert reason_before == "SINGLE_UNAMBIGUOUS_CANDIDATE"

    # Mutate state: a second payment arrives concurrently for the same order
    _add_payment(
        db_session,
        session_id=session.id,
        order_id=order.id,
        status="SUCCESS",
        created_offset_seconds=5,
    )
    db_session.commit()

    pid_after, reason_after = _resolve_safe_payment_candidate(
        db_session, session.id, order.id, f"Hoan tien don {order.id}"
    )
    assert pid_after is None
    assert reason_after == "AMBIGUOUS_PAYMENT_CANDIDATES"


def test_12_multiple_conflicting_user_payment_refs_fail_closed(db_session: Session) -> None:
    session, order = _seed_session_and_order(db_session)
    p1 = _add_payment(
        db_session, session_id=session.id, order_id=order.id, payment_id="PAY-REF-111"
    )
    p2 = _add_payment(
        db_session, session_id=session.id, order_id=order.id, payment_id="PAY-REF-222"
    )
    db_session.commit()

    pid, reason = _resolve_safe_payment_candidate(
        db_session,
        session.id,
        order.id,
        f"Hoan tien giao dich {p1.id} hoac {p2.id} cho don {order.id}",
    )
    assert pid is None
    assert reason == "AMBIGUOUS_USER_PAYMENT_REFS"


def test_13_prebound_nonexistent_payment_fails_closed(db_session: Session) -> None:
    session, order = _seed_session_and_order(db_session)
    case, _ = _seed_case_and_incident(
        db_session,
        session_id=session.id,
        order_id=order.id,
        payment_id="PAY-DOES-NOT-EXIST-999",
        goal=f"Hoan tien don {order.id}",
    )

    with _worker_claim(db_session, session.id, case.id):
        report = investigate(db_session, case.id, session.id, obligation_route=True)

    assert report.outcome == "WAITING_EVIDENCE"
    refunds = db_session.query(SimRefund).filter(SimRefund.order_id == order.id).all()
    assert len(refunds) == 0


def test_14_prebound_unlinked_payment_order_id_none_fails_closed(db_session: Session) -> None:
    session, order = _seed_session_and_order(db_session)
    orphan_pay = _add_payment(db_session, session_id=session.id, order_id=None)
    case, _ = _seed_case_and_incident(
        db_session,
        session_id=session.id,
        order_id=order.id,
        payment_id=orphan_pay.id,
        goal=f"Hoan tien don {order.id}",
    )

    with _worker_claim(db_session, session.id, case.id):
        report = investigate(db_session, case.id, session.id, obligation_route=True)

    assert report.outcome == "WAITING_EVIDENCE"
    refunds = db_session.query(SimRefund).filter(SimRefund.payment_id == orphan_pay.id).all()
    assert len(refunds) == 0


def test_15_prebound_wrong_merchant_fails_closed(db_session: Session) -> None:
    session, order = _seed_session_and_order(db_session)
    wrong_merchant_pay = _add_payment(
        db_session,
        session_id=session.id,
        order_id=order.id,
        merchant_id="MERCHANT_OTHER_88",
    )
    case, _ = _seed_case_and_incident(
        db_session,
        session_id=session.id,
        order_id=order.id,
        payment_id=wrong_merchant_pay.id,
        merchant_id="MERCHANT_MOCK_01",
        goal=f"Hoan tien don {order.id}",
    )

    with _worker_claim(db_session, session.id, case.id):
        report = investigate(db_session, case.id, session.id, obligation_route=True)

    assert report.outcome == "WAITING_EVIDENCE"
    refunds = (
        db_session.query(SimRefund).filter(SimRefund.payment_id == wrong_merchant_pay.id).all()
    )
    assert len(refunds) == 0


def test_16_payment_mutated_to_failed_before_execution_blocks_financial_action(
    db_session: Session,
) -> None:
    session, order = _seed_session_and_order(db_session)
    pay = _add_payment(db_session, session_id=session.id, order_id=order.id, status="SUCCESS")
    case, _ = _seed_case_and_incident(
        db_session,
        session_id=session.id,
        order_id=order.id,
        payment_id=pay.id,
        goal=f"Hoan tien don {order.id}",
    )

    # Simulate upstream payment reversal / failure before worker investigates & executes
    pay.status = "FAILED"
    pay.verified_at = None
    db_session.commit()

    with _worker_claim(db_session, session.id, case.id):
        report = investigate(db_session, case.id, session.id, obligation_route=True)

    assert report.outcome != "VERIFIED_RESOLVED"
    refunds = db_session.query(SimRefund).filter(SimRefund.payment_id == pay.id).all()
    assert len(refunds) == 0
