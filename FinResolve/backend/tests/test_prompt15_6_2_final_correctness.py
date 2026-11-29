"""Prompt 15.6.2 Final Correctness Tests: Reinvestigation, Budget, Finance & Merchant SLA."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from app.ai_core.model_adapter import LLMModelAdapter
from app.db.session import get_sessionmaker
from app.incidents.payment_status import reconcile_order_payment_status
from app.models.cases import Case
from app.models.enums import SupervisorJobStatus
from app.models.session import DemoSession
from app.models.supervisor import SupervisorJob
from app.monitoring.detectors import DetectedAnomaly
from app.monitoring.fulfillment_sla import (
    evaluate_order_fulfillment_sla,
    resolve_merchant_fulfillment_policy,
)
from app.monitoring.service import ensure_commerce_binding, record_or_update_anomaly
from app.supervisor.service import compute_conservative_unknown_usage, ensure_supervisor_state


def _make_session(db: Any, sid: str) -> DemoSession:
    now = datetime.now(UTC)
    sess = DemoSession(
        id=sid,
        token=f"tok-{sid}",
        status="ACTIVE",
        max_cases=50,
        expires_at=now + timedelta(hours=2),
        created_at=now,
        updated_at=now,
    )
    db.add(sess)
    db.commit()
    ensure_supervisor_state(db, sid)
    db.commit()
    return sess


def test_deterministic_check_execution_and_evidence_driven_reinvestigation() -> None:
    """Verify real deterministic check persistence and reinvestigation on existing Case."""
    maker = get_sessionmaker()
    sid = f"SESS-1562-{datetime.now(UTC).strftime('%H%M%S%f')}"
    with maker() as db:
        _make_session(db, sid)
        binding = ensure_commerce_binding(
            db,
            session_id=sid,
            base_url="http://127.0.0.1:8100",
            merchant_id="M-1562",
            commerce_session_id="CS-1562",
        )

        # 1. D08 deterministic check records trend (STABLE -> INCREASING)
        d08_1 = DetectedAnomaly(
            detector_code="D08",
            anomaly_type="OPERATIONAL_DEGRADATION",
            fingerprint="D08:M-1562:LAG",
            severity="MEDIUM",
            affected_order_id=None,
            affected_payment_id=None,
            affected_entities={"outbox_lag_count": 12},
            evidence_refs=[{"outbox_lag_count": 12}],
            rationale="Lag 12",
            case_type="OPERATIONAL_DEGRADATION",
            recommended_action_hint="MONITOR",
        )
        obs1, _ = record_or_update_anomaly(db, binding=binding, candidate=d08_1)
        chk1 = (obs1.verification_json or {}).get("deterministic_check") or {}
        assert chk1.get("status") == "MONITORING"

        d08_2 = DetectedAnomaly(
            detector_code="D08",
            anomaly_type="OPERATIONAL_DEGRADATION",
            fingerprint="D08:M-1562:LAG",
            severity="MEDIUM",
            affected_order_id=None,
            affected_payment_id=None,
            affected_entities={"outbox_lag_count": 25},
            evidence_refs=[{"outbox_lag_count": 25}],
            rationale="Lag 25",
            case_type="OPERATIONAL_DEGRADATION",
            recommended_action_hint="MONITOR",
        )
        obs2, _ = record_or_update_anomaly(db, binding=binding, candidate=d08_2)
        chk2 = (obs2.verification_json or {}).get("deterministic_check") or {}
        assert chk2.get("status") == "MONITORING_TREND_UP"
        assert chk2.get("trend") == "INCREASING"

        # 2. Evidence-driven reinvestigation reuses EXISTING Case (never duplicates Case!)
        d02_1 = DetectedAnomaly(
            detector_code="D02",
            anomaly_type="PAYMENT_ON_CANCELLED_ORDER",
            fingerprint="D02:M-1562:ORD-99:PAY-99",
            severity="HIGH",
            affected_order_id="ORD-99",
            affected_payment_id="PAY-99",
            affected_entities={"order_id": "ORD-99", "payment_id": "PAY-99"},
            evidence_refs=[{"amount_vnd": 500_000}],
            rationale="Initial payment on cancelled order",
            case_type="PAYMENT_DISPUTE",
            recommended_action_hint="HUMAN_APPROVAL_REFUND_OR_RECONCILE",
        )
        obs_d02, created = record_or_update_anomaly(db, binding=binding, candidate=d02_1)
        assert created is True
        first_case_id = obs_d02.linked_case_id
        first_job_id = obs_d02.linked_job_id
        assert first_case_id is not None and first_job_id is not None

        # Mark first job COMPLETED so reinvestigation is allowed when new evidence arrives
        job1 = db.get(SupervisorJob, first_job_id)
        assert job1 is not None
        job1.status = SupervisorJobStatus.COMPLETED.value
        db.commit()

        # Unchanged scan MUST NOT enqueue a duplicate job
        record_or_update_anomaly(db, binding=binding, candidate=d02_1)
        jobs_unchanged = int(
            db.scalar(
                select(func.count(SupervisorJob.id)).where(
                    SupervisorJob.target_case_id == first_case_id
                )
            )
            or 0
        )
        assert jobs_unchanged == 1

        # New contradictory evidence -> MUST reuse same Case and enqueue reinvestigation job!
        d02_2 = DetectedAnomaly(
            detector_code="D02",
            anomaly_type="PAYMENT_ON_CANCELLED_ORDER",
            fingerprint="D02:M-1562:ORD-99:PAY-99",
            severity="CRITICAL",
            affected_order_id="ORD-99",
            affected_payment_id="PAY-99",
            affected_entities={
                "order_id": "ORD-99",
                "payment_id": "PAY-99",
                "duplicate_charge": True,
            },
            evidence_refs=[{"amount_vnd": 500_000}, {"second_charge_vnd": 500_000}],
            rationale="Second charge detected on cancelled order",
            case_type="PAYMENT_DISPUTE",
            recommended_action_hint="HUMAN_APPROVAL_REFUND_OR_RECONCILE",
        )
        obs_d02_re, created_re = record_or_update_anomaly(db, binding=binding, candidate=d02_2)
        assert created_re is False
        assert obs_d02_re.linked_case_id == first_case_id
        assert obs_d02_re.linked_job_id != first_job_id
        total_cases = int(db.scalar(select(func.count(Case.id)).where(Case.session_id == sid)) or 0)
        assert total_cases == 1
        jobs_after = int(
            db.scalar(
                select(func.count(SupervisorJob.id)).where(
                    SupervisorJob.target_case_id == first_case_id
                )
            )
            or 0
        )
        assert jobs_after == 2


def test_conservative_unknown_usage_and_gemini_thinking_config() -> None:
    """Large timed-out request charges 75% of reservation; Gemini 3 uses thinkingLevel."""
    assert compute_conservative_unknown_usage(4000, failure_category="TIMEOUT") == 3000
    assert compute_conservative_unknown_usage(4000, succeeded=True) == 4000
    assert compute_conservative_unknown_usage(0, failure_category="TIMEOUT") == 500

    assert LLMModelAdapter._build_gemini_thinking_config("gemini-3.5-flash-lite") == {
        "thinkingLevel": "LOW"
    }
    assert LLMModelAdapter._build_gemini_thinking_config("gemini-2.5-flash") == {
        "thinkingBudget": 256
    }
    assert LLMModelAdapter._build_gemini_thinking_config("gemini-2.0-flash") is None


def test_financial_amount_reconciliation_and_incomplete_data_guards() -> None:
    """Verify UNDERPAID, OVERPAID, CURRENCY_MISMATCH, and incomplete-data guards."""
    # Underpaid: 500k order, 300k paid -> UNDERPAID (NEVER PAID!)
    under = reconcile_order_payment_status(
        {"id": "O-U", "status": "CONFIRMED", "total_vnd": 500_000, "currency": "VND"},
        [{"payment_id": "P-U", "status": "SUCCEEDED", "amount_vnd": 300_000}],
    )
    assert under.status == "UNDERPAID"
    assert under.shortfall_vnd == 200_000
    assert under.has_contradiction is True

    # Overpaid: 500k order, 650k single payment -> OVERPAID
    over = reconcile_order_payment_status(
        {"id": "O-O", "status": "CONFIRMED", "total_vnd": 500_000, "currency": "VND"},
        [{"payment_id": "P-O", "status": "SUCCEEDED", "amount_vnd": 650_000}],
    )
    assert over.status == "OVERPAID"
    assert over.overpaid_vnd == 150_000
    assert over.has_contradiction is True

    # Currency mismatch -> CONFLICT
    curr = reconcile_order_payment_status(
        {"id": "O-C", "status": "CONFIRMED", "total_vnd": 500_000, "currency": "VND"},
        [{"payment_id": "P-C", "status": "SUCCEEDED", "amount_vnd": 500_000, "currency": "USD"}],
    )
    assert curr.status == "CONFLICT"
    assert "CURRENCY_MISMATCH" in (curr.contradiction_reason or "")

    # Incomplete payment list MUST NOT conclude UNPAID
    inc_pay = reconcile_order_payment_status(
        {"id": "O-IP", "status": "PENDING_PAYMENT", "total_vnd": 500_000},
        [],
        payments_complete=False,
    )
    assert inc_pay.status == "UNKNOWN"
    assert inc_pay.data_completeness == "PARTIAL"

    # Incomplete refund list MUST NOT conclude clean PAID
    inc_ref = reconcile_order_payment_status(
        {"id": "O-IR", "status": "CONFIRMED", "total_vnd": 500_000},
        [{"payment_id": "P-IR", "status": "SUCCEEDED", "amount_vnd": 500_000}],
        refunds_complete=False,
    )
    assert inc_ref.status == "UNKNOWN"
    assert "INCOMPLETE_REFUND_DATA" in (inc_ref.contradiction_reason or "")


def test_configurable_merchant_fulfillment_policy_unconfigured_returns_unknown() -> None:
    """When merchant SLA is explicitly unconfigured (None), evaluator returns UNKNOWN."""
    now = datetime.now(UTC)
    policy = resolve_merchant_fulfillment_policy(
        "M-NO-SLA",
        merchant_overrides={
            "M-NO-SLA": {"confirmed_sla_seconds": None, "processing_sla_seconds": None}
        },
    )
    res = evaluate_order_fulfillment_sla(
        {
            "id": "ORD-1",
            "status": "CONFIRMED",
            "updated_at": (now - timedelta(hours=5)).isoformat(),
        },
        observed_at=now,
        policy=policy,
    )
    assert res.state == "UNKNOWN"
    assert res.sla_source == "UNCONFIGURED"
