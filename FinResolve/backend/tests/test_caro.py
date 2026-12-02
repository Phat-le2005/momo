"""Focused boundary cases for the CARO Commerce contracts."""

from datetime import UTC, datetime, timedelta

import pytest

from app.ai_core.commerce_investigation import CommerceSnapshot, sync_preconditions
from app.models import CommerceSourceBinding
from app.monitoring.caro_correlation import correlated_payment_candidates
from app.monitoring.caro_finance import ImportRequest, parse_import
from app.monitoring.caro_health import business_health, classify_regime
from app.monitoring.detectors import DetectedAnomaly
from tests import test_egcr

gateway_env = test_egcr.gateway_env
subject = test_egcr.subject


def snapshot(at: datetime, *, cancelled: bool = False, refunds: int = 0) -> CommerceSnapshot:
    return CommerceSnapshot.model_validate(
        {
            "revision": "1" * 64,
            "merchant_id": "M1",
            "commerce_session_id": "C1",
            "world_epoch": 1,
            "order": {
                "order_id": "ORD-1",
                "version": 1,
                "status": "CANCELLED" if cancelled else "PENDING_PAYMENT",
                "payment_status": "SUCCEEDED",
                "reconciliation_status": "NONE",
                "amount": 5000,
                "currency": "VND",
                "reservation_coverage": "COMPLETE",
                "reservations": [
                    {
                        "id": "RES-1",
                        "status": "ACTIVE",
                        "quantity": 1,
                        "expires_at": at + timedelta(minutes=5),
                    }
                ],
            },
            "payment": {
                "order_id": "ORD-1",
                "payment_id": "PAY-1",
                "status": "SUCCEEDED",
                "amount_vnd": 5000,
                "provider": "LOCAL_MOCK",
                "provider_environment": "LOCAL_MOCK",
                "confirmed_at": at,
                "is_synced_to_order": False,
                "reconciliation_required": False,
                "observation_source": "LOCAL_MOCK",
                "signature_verified": True,
            },
            "refunds": {
                "order_id": "ORD-1",
                "payment_id": "PAY-1",
                "request_count": refunds,
                "transaction_count": 0,
                "completed_minor": 0,
                "pending_minor": 0,
                "unknown_minor": 0,
            },
        }
    )


def test_commerce_sync_refuses_cancelled_refund_exposure_and_expired_reservations() -> None:
    now = datetime.now(UTC)
    assert sync_preconditions(snapshot(now), now)
    assert not sync_preconditions(snapshot(now, cancelled=True), now)
    assert not sync_preconditions(snapshot(now, refunds=1), now)
    assert not sync_preconditions(snapshot(now), now + timedelta(minutes=5))


def test_reports_separate_arithmetic_from_coverage() -> None:
    binding = CommerceSourceBinding()
    rows = [{"payment_id": str(index), "status": "SUCCEEDED"} for index in range(10)]
    rows.append({"payment_id": "pending", "status": "UNKNOWN"})
    complete = {"orders_complete": True, "payments_complete": True, "refunds_complete": True}
    data = business_health(
        binding,
        coverage=complete,
        orders=[],
        payments=rows,
        refunds=[],
        observed_at=datetime.now(UTC),
        grace_seconds=10,
    )
    assert data["payment_terminal_count"] == 10
    assert data["payment_unresolved_count"] == 1
    assert data["payment_failure_rate"] == 0.0
    incomplete = business_health(
        binding,
        coverage={**complete, "refunds_complete": False},
        orders=[],
        payments=rows,
        refunds=[],
        observed_at=datetime.now(UTC),
        grace_seconds=10,
    )
    assert incomplete["status"] == "UNKNOWN"
    assert incomplete["refund_payment_rate"] is None
    assert incomplete["payment_failure_rate"] is None


def test_strict_import_deduplicates_exact_rows_and_rejects_conflicting_ids() -> None:
    timestamp = "2026-12-01T01:00:00Z"
    csv = (
        "line_id,kind,reference,amount_minor,currency,occurred_at\n"
        f"payout,PAYOUT,PO-1,1000,VND,{timestamp}\n"
    )
    request = ImportRequest.model_validate(
        {
            "statement_ref": "ST-01",
            "batch_ref": "BAT-01",
            "source_kind": "SYNTHETIC_FIXTURE",
            "period_start": "2026-12-01T00:00:00Z",
            "period_end": "2026-12-02T00:00:00Z",
            "declared_complete": True,
            "csv_text": csv + csv.splitlines()[1],
        }
    )
    rows, fingerprint = parse_import(request)
    assert len(rows) == 1 and len(fingerprint) == 64
    for invalid in ("2000,VND", "1000,USD", "+1000,VND", "1000.0,VND"):
        text = csv + csv.splitlines()[1].replace("1000,VND", invalid)
        with pytest.raises(ValueError):
            parse_import(request.model_copy(update={"csv_text": text}))


def test_weak_or_foreign_traces_never_become_common_cause() -> None:
    at = datetime.now(UTC).isoformat()
    targets = [
        DetectedAnomaly(
            "D01", "PAYMENT_SYNC_MISMATCH", f"D01-{n}", "HIGH", f"ORD-{n}", f"PAY-{n}", {}, [], ""
        )
        for n in range(5)
    ]
    events = [
        {
            "event_id": f"EVT-{n}",
            "event_type": "DEMO_PAYMENT_CONFIRMED",
            "source_mode": "MOCK",
            "order_id": f"ORD-{n}",
            "payment_id": f"PAY-{n}",
            "occurred_at": at,
            "world_epoch": 2 if n == 3 else 1,
            "correlation_id": "LOOKALIKE" if n == 4 else "COMMON",
        }
        for n in range(5)
    ]
    result = correlated_payment_candidates(targets, events, epoch=1)
    assert len(result) == 1
    assert result[0]["order_refs"] == ["ORD-0", "ORD-1", "ORD-2"]
    assert result[0]["verified_cause"] is None


def test_regime_requires_complete_non_transitional_window() -> None:
    start = datetime.now(UTC)
    end = start + timedelta(minutes=1)
    live = {
        "status": "LIVE",
        "starts_at": (start - timedelta(minutes=1)).isoformat(),
        "ends_at": (end + timedelta(minutes=1)).isoformat(),
    }
    assert classify_regime([], start, end) == "NORMAL"
    assert classify_regime([live], start, end) == "LIVE"
    assert classify_regime([{**live, "starts_at": end.isoformat()}], start, end) == "NORMAL"
    assert (
        classify_regime(
            [{**live, "ends_at": (start + timedelta(seconds=5)).isoformat()}], start, end
        )
        == "UNKNOWN"
    )
    assert classify_regime([{**live, "status": "ENDED"}], start, end) == "UNKNOWN"


def test_unpaired_payment_does_not_claim_zero_backlog() -> None:
    data = business_health(
        CommerceSourceBinding(),
        coverage={"orders_complete": True, "payments_complete": True, "refunds_complete": True},
        orders=[],
        payments=[
            {
                "status": "SUCCEEDED",
                "payment_id": "PAY-1",
                "order_id": "ORD-MISSING",
                "is_synced_to_order": False,
            }
        ],
        refunds=[],
        observed_at=datetime.now(UTC),
        grace_seconds=10,
    )
    assert data["aged_unsynced_orders_or_payments"] is None
    assert data["status"] == "UNKNOWN"


def test_completed_window_separates_refund_activity_and_cohort():
    from app.monitoring.caro_health import window_health

    base = {
        "complete": True,
        "start": "2026-12-01T00:00:00+00:00",
        "end": "2026-12-01T00:01:00+00:00",
        "revision": "source",
        "terminal": 20,
        "paid": 20,
        "failed": 0,
        "refunded_in_paid_cohort": 2,
        "refund_activity_payments": 8,
    }
    healthy = window_health(base, regime="LIVE", observed_backlog=0)
    assert healthy["status"] == "OBSERVED" and healthy["payment_failure_rate"] == 0
    next_window = window_health(
        {
            **base,
            "terminal": 40,
            "paid": 40,
            "refunded_in_paid_cohort": 4,
            "refund_activity_payments": 19,
        },
        regime="LIVE",
        observed_backlog=0,
    )
    assert next_window["refund_activity_payments"] > healthy["refund_activity_payments"]
    assert next_window["refund_payment_rate"] == healthy["refund_payment_rate"] == 0.1
    degraded = window_health(
        {**base, "failed": 8, "paid": 12},
        regime="NORMAL",
        observed_backlog=3,
    )
    assert degraded["status"] == "DEGRADED" and degraded["payment_failure_rate"] == 0.4
    assert (
        window_health({**base, "complete": False}, regime="LIVE", observed_backlog=0)[
            "payment_failure_rate"
        ]
        is None
    )
    assert window_health(base, regime="UNKNOWN", observed_backlog=0)["status"] == "UNKNOWN"


def test_concurrent_delivery_failure_is_scoped_operational_evidence():
    from app.monitoring.caro_correlation import observed_delivery_batches

    batch = {
        "event_id": "batch",
        "event_type": "OUTBOX_BATCH_DESTINATION_FAILURE",
        "source_mode": "MOCK",
        "world_epoch": 2,
        "payload": {
            "signature": "FINRESOLVE_INBOX_HTTP_5XX",
            "http_status": 503,
            "members": [{"order_id": order, "event_id": f"event-{order}"} for order in "abc"],
        },
    }
    (observed,) = observed_delivery_batches(
        [{**batch, "world_epoch": 1}, {**batch, "source_mode": "TEST_FIXTURE"}, batch],
        epoch=2,
    )
    assert observed["order_refs"] == ["a", "b", "c"]
    assert observed["member_event_refs"] == ["event-a", "event-b", "event-c"]
    assert observed["verified_cause"] is None


@pytest.mark.parametrize("reply_valid", [True, False])
def test_supervisor_complaint_model_delta_controls_scoped_b1_reads(
    client, subject, gateway_env, monkeypatch, reply_valid
):
    import json

    import httpx
    from sqlalchemy import select

    from app.ai_core import caro_complaint_reasoning
    from app.ai_core.gemini_gateway import ManagedGeminiAdapter
    from app.db.session import get_sessionmaker
    from app.models import AnomalyObservation, Case, CaseEvent
    from app.supervisor.service import enqueue_case_investigation_job, process_next_supervisor_job
    from tests.test_adaptive_coordinator_ac01 import _setup
    from tests.test_egcr import _gateway, _model_response

    _setup(subject, monkeypatch)
    for flag in (
        "agent_commerce_adaptive_enabled",
        "agent_egcr_enabled",
        "agent_reasoning_admission_enabled",
        "agent_specialist_b1_enabled",
    ):
        monkeypatch.setattr(gateway_env, flag, True)
    from pydantic import SecretStr

    monkeypatch.setattr(gateway_env, "commerce_service_key", SecretStr("local-fixture"))
    monkeypatch.setattr(gateway_env, "gemini_gateway_data_class", "SYNTHETIC")
    _gateway(client, gateway_env)
    complaint = "CMP-123456789A"
    revision = datetime.now(UTC).isoformat()
    case_id = "CASE-CARO-CANDIDATES"
    with get_sessionmaker().begin() as db:
        binding = CommerceSourceBinding(
            id="BIND-CARO",
            session_id=subject,
            merchant_id="MERCHANT_FINSHOP_01",
            commerce_session_id="CSESS_FINSHOP_DEFAULT_01",
            base_url="http://commerce-api:8100",
        )
        db.add(binding)
        db.add(
            Case(
                id=case_id,
                session_id=subject,
                source_system="COMMERCE_HTTP",
                source_binding_id=binding.id,
                goal="Scoped complaint investigation",
            )
        )
        db.flush()
        db.add(
            AnomalyObservation(
                id="OBS-CARO",
                session_id=subject,
                world_epoch=1,
                source_binding_id=binding.id,
                merchant_id=binding.merchant_id,
                detector_code="CARO_CANDIDATES",
                anomaly_type="COMMERCE_COMPLAINT_CANDIDATES",
                severity="MEDIUM",
                fingerprint=f"CARO-AMBIGUOUS:{complaint}:{revision}",
                linked_case_id=case_id,
                rationale="Ambiguous",
                affected_entities_json={"complaint_candidate_scope": complaint},
            )
        )
        enqueue_case_investigation_job(
            db,
            session_id=subject,
            case_id=case_id,
            payload_extra={"caro_complaint": complaint},
        )
    reads = []
    attempts = []
    candidates = [{"order_id": f"ORD-{i}", "payment_id": f"PAY-{i}"} for i in (1, 2)]

    def commerce(req):
        if req.url.path.endswith("/investigation-candidates"):
            return httpx.Response(
                200,
                json={
                    "complaint_id": complaint,
                    "identity": "AMBIGUOUS",
                    "coverage": "COMPLETE",
                    "revision": revision,
                    "candidates": candidates,
                },
            )
        reads.append(req.url.path)
        assert req.url.path in {"/api/v1/service/orders/ORD-1", "/api/v1/service/orders/ORD-2"}
        return httpx.Response(
            200,
            json={
                "id": req.url.path.rsplit("/", 1)[-1],
                "status": "SHIPPED" if req.url.path.endswith("ORD-1") else "CANCELLED",
            },
        )

    def gemini(req):
        attempts.append(req.url.path.rsplit(":", 1)[-1])
        if req.url.path.endswith(":countTokens"):
            return httpx.Response(200, json={"totalTokens": 220})
        assert b"ORD-" not in req.content and complaint.encode() not in req.content
        payload = json.loads(req.content)
        packet = json.loads(payload["contents"][0]["parts"][0]["text"])
        assert packet["candidate_count"] == 2
        return _model_response(
            {
                "revision": packet["revision"],
                "facet": "FULFILLMENT" if reply_valid else "REFUND_EXECUTE",
            }
        )

    with httpx.Client(transport=httpx.MockTransport(gemini)) as mock_client:
        monkeypatch.setattr(
            caro_complaint_reasoning,
            "get_model_adapter",
            lambda: ManagedGeminiAdapter(gateway_env, mock_client),
        )
        result = process_next_supervisor_job(
            session_id=subject, commerce_transport=httpx.MockTransport(commerce)
        )
    assert result["status"] == "COMPLETED"
    assert attempts == ["countTokens", "generateContent"], result
    assert len(reads) == (2 if reply_valid else 0)
    with get_sessionmaker()() as db:
        event = db.scalar(
            select(CaseEvent).where(
                CaseEvent.case_id == case_id, CaseEvent.type == "CARO_COMPLAINT_DIAGNOSIS"
            )
        )
        if reply_valid:
            assert db.get(Case, case_id).state == "WAITING_EVIDENCE"
            knowledge = event.payload_json["knowledge"]
            assert len({row["receipt"] for row in knowledge}) == 2
            assert {row["facts"]["order_status"] for row in knowledge} == {"SHIPPED", "CANCELLED"}
        else:
            assert event is None
