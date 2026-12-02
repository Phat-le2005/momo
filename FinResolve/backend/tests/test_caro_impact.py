"""Scoped reporting over durable monitor, read-admission and model records."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.db.session import get_sessionmaker
from app.models import AnomalyObservation, Case, CommerceSourceBinding
from app.models.gemini import GeminiAttempt
from app.models.shared_reads import SharedReadAttempt, SharedReadConsumer
from app.models.supervisor import SupervisorActivity, SupervisorJob
from app.monitoring.caro_workspace import (
    commerce_impact,
    enrich_delivery_value_reports,
    payment_report_evidence,
)
from app.monitoring.detectors import DetectedAnomaly


def test_scoped_impact_counts_and_unknown_values(active_session):
    session_id = active_session["id"]
    now = datetime.now(UTC)
    with get_sessionmaker().begin() as db:
        binding = CommerceSourceBinding(
            id="CARO-IMPACT-TEST",
            session_id=session_id,
            world_epoch=2,
            merchant_id="TEST",
            commerce_session_id="TEST",
            base_url="http://commerce-api:8100",
        )
        db.add(binding)
        db.flush()
        case = Case(
            id="CARO-IMPACT-CASE",
            session_id=session_id,
            goal="Scoped reporting fixture",
            source_system="COMMERCE_HTTP",
            source_binding_id=binding.id,
        )
        db.add(case)
        db.flush()
        for index, (payment_id, order_id, amount, verified) in enumerate(
            (
                ("PAY-1", "ORD-1", 120_000, True),
                ("PAY-1", "ORD-1", 120_000, True),
                ("PAY-2", "ORD-2", 80_000, False),
                ("PAY-3", "ORD-3", None, False),
                ("PAY-OFF", "ORD-OFF", 99_000, True),
            )
        ):
            candidate = DetectedAnomaly(
                detector_code="D06" if index in (2, 4) else "C07",
                anomaly_type="REPORT_FIXTURE",
                fingerprint=f"CARO-IMPACT-{index}",
                severity="MEDIUM",
                affected_order_id=order_id,
                affected_payment_id=payment_id,
                affected_entities={},
                evidence_refs=[],
                rationale="Scope and dedup fixture",
            )
            projection = payment_report_evidence(
                candidate,
                {
                    "payment_id": payment_id,
                    "order_id": order_id,
                    "amount_vnd": amount,
                    "provider": "LOCAL_MOCK",
                    "observation_source": "LOCAL_MOCK",
                    "signature_verified": verified,
                    "status": "SUCCEEDED" if verified else "PENDING",
                },
            )
            db.add(
                AnomalyObservation(
                    id=f"CARO-IMPACT-{index}",
                    fingerprint=candidate.fingerprint,
                    session_id=session_id,
                    world_epoch=1 if index == 4 else 2,
                    source_binding_id=binding.id,
                    merchant_id="TEST",
                    detector_code=candidate.detector_code,
                    anomaly_type=candidate.anomaly_type,
                    affected_order_id=order_id,
                    affected_payment_id=payment_id,
                    linked_case_id=case.id,
                    first_observed_at=now,
                    evidence_refs_json=[projection] if projection and index != 2 else [],
                )
            )
        empty = commerce_impact(db, binding)
        assert empty["resources"]["count_attempts"] is None
        assert empty["resources"]["logical_reads"] is None
        assert empty["first_decision_latency_ms"]["median_ms"] is None
        db.add_all(
            [
                SupervisorActivity(
                    id="CARO-ACTIVITY",
                    seq=1,
                    session_id=session_id,
                    world_epoch=2,
                    kind="TRIAGE_DECISION",
                    title_vi="Decision fixture",
                    created_at=now + timedelta(seconds=2),
                    metadata_json={"anomaly_id": "CARO-IMPACT-0"},
                ),
                SupervisorJob(
                    id="CARO-IMPACT-JOB",
                    session_id=session_id,
                    world_epoch=2,
                    job_type="INVESTIGATE_CASE",
                    dedupe_key="caro-impact-job",
                    target_case_id=case.id,
                ),
                SharedReadAttempt(
                    id="CARO-READ",
                    session_id=session_id,
                    subject_key="caro-subject",
                    read_key="caro-read",
                    state="COMPLETE",
                    started_at=now,
                ),
            ]
        )
        db.flush()
        for index, use_kind in enumerate(("PHYSICAL", "CACHE_HIT", "REFUNDED_NOT_STARTED")):
            db.add(
                SharedReadConsumer(
                    id=f"CARO-CONSUMER-{index}",
                    case_id=case.id,
                    subject_key="caro-subject",
                    run_id="test-run",
                    use_kind=use_kind,
                    attempt_id="CARO-READ" if index < 2 else None,
                )
            )
        for kind, status, tokens, epoch in (
            ("COUNT", "SUCCEEDED", 48, 2),
            ("GENERATE", "SUCCEEDED", 150, 2),
            ("GENERATE", "UNKNOWN", None, 2),
            ("GENERATE", "SUCCEEDED", 500, 1),
        ):
            db.add(
                GeminiAttempt(
                    id=str(uuid4()),
                    account_id="test",
                    project="test",
                    model="test",
                    task="PLANNER",
                    kind=kind,
                    status=status,
                    queued_at=now.timestamp(),
                    deadline=now.timestamp() + 10,
                    reserved_input=200,
                    total_tokens=tokens,
                    budget_session_id=session_id,
                    budget_epoch=epoch,
                    job_id="CARO-IMPACT-JOB",
                )
            )
        db.flush()
        d06 = db.get(AnomalyObservation, "CARO-IMPACT-2")
        stale = db.get(AnomalyObservation, "CARO-IMPACT-4")
        assert d06 is not None and stale is not None
        enrich_delivery_value_reports(
            db,
            binding,
            [d06, stale],
            {
                "PAY-2": {"payment_id": "PAY-2", "order_id": "ORD-2", "amount_vnd": 80_000},
                "PAY-OFF": {"payment_id": "PAY-OFF", "order_id": "ORD-OFF", "amount_vnd": 15},
            },
        )
        assert d06.verification_json["caro_report_payment"]["amount_vnd"] == 80_000
        assert "caro_report_payment" not in stale.verification_json
        db.flush()
        impact = commerce_impact(db, binding)
        assert impact["unique_affected_payments"] == 3
        assert impact["transaction_values"] == {
            "unit": "VND",
            "coverage": "PARTIAL",
            "total_vnd": None,
            "verified_vnd": 120_000,
            "unverified_vnd": 80_000,
            "verified_payment_count": 1,
            "unverified_payment_count": 1,
            "unknown_value_payment_count": 1,
        }
        assert impact["first_decision_latency_ms"]["median_ms"] == 2000.0
        assert impact["first_decision_latency_ms"]["without_sample"] == 3
        resources = impact["resources"]
        assert (resources["logical_reads"], resources["physical_reads"]) == (2, 1)
        assert (resources["count_attempts"], resources["generate_attempts"]) == (1, 2)
        assert resources["generate_usage_tokens"] is None
        assert resources["generate_usage_unknown_attempts"] == 1
