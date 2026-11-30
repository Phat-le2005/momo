"""Prompt 15.6.1 Integration Tests: Runtime Triage, Per-Attempt Budget & Commerce Correctness."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.ai_core.model_adapter import LLMModelAdapter
from app.ai_core.telemetry import BudgetExhaustedError, LlmRequestDescriptor
from app.connectors.commerce import CommerceReadConnector
from app.core.config import Settings
from app.db.session import get_sessionmaker
from app.incidents.grouping import group_business_incidents
from app.incidents.payment_status import reconcile_order_payment_status
from app.models.session import DemoSession
from app.models.supervisor import SupervisorJob, SupervisorState
from app.monitoring.detectors import CommerceSnapshot, DetectedAnomaly, detect_d03_stalled_order
from app.monitoring.service import ensure_commerce_binding, record_or_update_anomaly
from app.supervisor.service import (
    ensure_supervisor_state,
    estimate_llm_request_tokens,
    session_budget_context,
)


def _create_test_session(db: Any, sid: str) -> DemoSession:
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


def test_runtime_triage_integration_d03_d06_d08_escalation_and_d02() -> None:
    """Prove triage runs inside real `record_or_update_anomaly` and controls Case/Job creation."""
    maker = get_sessionmaker()
    sid = f"SESS-TRIAGE-{datetime.now(UTC).strftime('%H%M%S%f')}"
    with maker() as db:
        _create_test_session(db, sid)
        binding = ensure_commerce_binding(
            db,
            session_id=sid,
            base_url="http://127.0.0.1:8100",
            merchant_id="M-TRIAGE",
            commerce_session_id="CS-TRIAGE",
        )

        # 1. Normal D03 overdue -> BUSINESS_ACTION_REQUIRED -> 0 LLM SupervisorJobs!
        d03_cand = DetectedAnomaly(
            detector_code="D03",
            anomaly_type="ORDER_STALLED",
            fingerprint="D03:M-TRIAGE:ORD-1:CONFIRMED",
            severity="MEDIUM",
            affected_order_id="ORD-1",
            affected_payment_id=None,
            affected_entities={
                "order_id": "ORD-1",
                "order_status": "CONFIRMED",
                "fulfillment_state": "OVERDUE",
            },
            evidence_refs=[{"status": "CONFIRMED", "overdue_seconds": 300}],
            rationale="Order ORD-1 exceeded SLA by 300s",
            case_type="ORDER_STALLED",
            recommended_action_hint="MERCHANT_FULFILLMENT_REVIEW",
        )
        obs_d03, created_d03 = record_or_update_anomaly(db, binding=binding, candidate=d03_cand)
        assert created_d03 is False
        assert obs_d03.linked_job_id is None
        assert (obs_d03.verification_json or {})["triage"]["route"] == "BUSINESS_ACTION_REQUIRED"

        # 2. D03 with technical block -> escalates to LLM_INVESTIGATION_REQUIRED and creates job!
        d03_blocked = DetectedAnomaly(
            detector_code="D03",
            anomaly_type="ORDER_STALLED",
            fingerprint="D03:M-TRIAGE:ORD-1:CONFIRMED",
            severity="HIGH",
            affected_order_id="ORD-1",
            affected_payment_id=None,
            affected_entities={
                "order_id": "ORD-1",
                "order_status": "CONFIRMED",
                "fulfillment_state": "TECHNICALLY_BLOCKED",
                "technically_blocked": True,
            },
            evidence_refs=[{"status": "CONFIRMED", "technically_blocked": True}],
            rationale="Order ORD-1 technically blocked by reconciliation",
            case_type="ORDER_STALLED",
            recommended_action_hint="INVESTIGATE_TECHNICAL_BLOCK",
        )
        obs_d03_esc, created_d03_esc = record_or_update_anomaly(
            db, binding=binding, candidate=d03_blocked
        )
        assert created_d03_esc is True
        assert obs_d03_esc.linked_job_id is not None
        assert (obs_d03_esc.verification_json or {})["triage"][
            "route"
        ] == "LLM_INVESTIGATION_REQUIRED"
        assert (obs_d03_esc.verification_json or {})["triage"]["escalated"] is True

        # 3. D06 missing event -> DETERMINISTIC_CHECK -> 0 LLM jobs!
        d06_cand = DetectedAnomaly(
            detector_code="D06",
            anomaly_type="MISSING_EVENT_DELIVERY",
            fingerprint="D06:M-TRIAGE:EVT-1",
            severity="MEDIUM",
            affected_order_id="ORD-2",
            affected_payment_id=None,
            affected_entities={"event_id": "EVT-1"},
            evidence_refs=[{"event_id": "EVT-1"}],
            rationale="Missing event EVT-1",
            case_type="SYNC_DELAY",
            recommended_action_hint="PULL_RECONCILE",
        )
        obs_d06, created_d06 = record_or_update_anomaly(db, binding=binding, candidate=d06_cand)
        assert created_d06 is False
        assert obs_d06.linked_job_id is None
        assert (obs_d06.verification_json or {})["triage"]["route"] == "DETERMINISTIC_CHECK"

        # 4. D08 escalates on 3rd observation cycle (obs 1 & 2 = no job, obs 3 = LLM job!)
        d08_cand = DetectedAnomaly(
            detector_code="D08",
            anomaly_type="OPERATIONAL_DEGRADATION",
            fingerprint="D08:M-TRIAGE:BACKLOG",
            severity="MEDIUM",
            affected_order_id=None,
            affected_payment_id=None,
            affected_entities={"outbox_lag_count": 15},
            evidence_refs=[{"outbox_lag_count": 15}],
            rationale="Outbox lag 15",
            case_type="OPERATIONAL_DEGRADATION",
            recommended_action_hint="MONITOR",
        )
        _, c1 = record_or_update_anomaly(db, binding=binding, candidate=d08_cand)
        _, c2 = record_or_update_anomaly(db, binding=binding, candidate=d08_cand)
        obs_d08_3, c3 = record_or_update_anomaly(db, binding=binding, candidate=d08_cand)
        assert c1 is False and c2 is False and c3 is True
        assert obs_d08_3.linked_job_id is not None
        assert (obs_d08_3.verification_json or {})["triage"][
            "escalation_trigger"
        ] == "PERSISTENT_BACKLOG_3_CYCLES"

        # 5. D01 clean sync mismatch -> SAFE_AUTOMATIC_RECOVERY with skip_llm_if_deterministic=True
        d01_cand = DetectedAnomaly(
            detector_code="D01",
            anomaly_type="PAYMENT_SYNC_MISMATCH",
            fingerprint="D01:M-TRIAGE:ORD-3:PAY-3",
            severity="HIGH",
            affected_order_id="ORD-3",
            affected_payment_id="PAY-3",
            affected_entities={
                "order_id": "ORD-3",
                "payment_id": "PAY-3",
                "order_status": "PENDING_PAYMENT",
            },
            evidence_refs=[{"payment_status": "SUCCEEDED", "order_status": "PENDING_PAYMENT"}],
            rationale="Payment PAY-3 succeeded but order ORD-3 still PENDING_PAYMENT",
            case_type="PAYMENT_SYNC_MISMATCH",
            recommended_action_hint="ORDER_SYNC",
        )
        obs_d01, c_d01 = record_or_update_anomaly(db, binding=binding, candidate=d01_cand)
        assert c_d01 is True
        job_d01 = db.scalar(select(SupervisorJob).where(SupervisorJob.id == obs_d01.linked_job_id))
        assert job_d01 is not None
        assert (job_d01.payload_json or {}).get("triage_route") == "SAFE_AUTOMATIC_RECOVERY"
        assert (job_d01.payload_json or {}).get("skip_llm_if_deterministic") is True


def test_fulfillment_sla_detector_distinguishes_on_track_overdue_and_blocked() -> None:
    """D03 emits 0 anomalies for ON_TRACK, MEDIUM for OVERDUE, and HIGH for TECHNICALLY_BLOCKED."""
    now = datetime.now(UTC)
    snap = CommerceSnapshot(
        merchant_id="M1",
        commerce_session_id="CS1",
        observed_at=now,
        orders=[
            # Within SLA (10 min old, SLA=30 min) -> ON_TRACK -> 0 anomalies
            {
                "id": "ORD-OK",
                "status": "CONFIRMED",
                "updated_at": (now - timedelta(minutes=10)).isoformat(),
            },
            # Overdue (45 min old, SLA=30 min) -> OVERDUE -> MEDIUM
            {
                "id": "ORD-LATE",
                "status": "CONFIRMED",
                "updated_at": (now - timedelta(minutes=45)).isoformat(),
            },
            # Technically blocked (reconciliation_status=RECONCILIATION_REQUIRED) -> HIGH
            {
                "id": "ORD-BLK",
                "status": "CONFIRMED",
                "reconciliation_status": "RECONCILIATION_REQUIRED",
                "updated_at": (now - timedelta(minutes=5)).isoformat(),
            },
        ],
        payments=[],
    )
    anoms = detect_d03_stalled_order(snap, stall_seconds=1800)
    by_oid = {a.affected_order_id: a for a in anoms}
    assert "ORD-OK" not in by_oid
    assert by_oid["ORD-LATE"].severity == "MEDIUM"
    assert by_oid["ORD-LATE"].affected_entities["fulfillment_state"] == "OVERDUE"
    assert by_oid["ORD-BLK"].severity == "HIGH"
    assert by_oid["ORD-BLK"].affected_entities["fulfillment_state"] == "TECHNICALLY_BLOCKED"
    assert by_oid["ORD-BLK"].affected_entities["technically_blocked"] is True


def test_payload_aware_per_attempt_llm_budget_accounting_with_mock_transport() -> None:
    """Verify payload-aware reservation, retry/fallback budget gating, and MAX_TOKENS usage."""
    small_desc = LlmRequestDescriptor(
        provider="gemini",
        model="gemini-3.5-flash-lite",
        system_prompt="You are a planner.",
        user_message="Check order ORD-1.",
    )
    large_desc = LlmRequestDescriptor(
        provider="gemini",
        model="gemini-3.5-flash-lite",
        system_prompt="System prompt " * 200,
        user_message="Evidence payload " * 600,
    )
    small_est = estimate_llm_request_tokens(descriptor=small_desc)
    large_est = estimate_llm_request_tokens(descriptor=large_desc)
    assert large_est > small_est >= 1200

    maker = get_sessionmaker()
    sid = f"SESS-BUDGET-{datetime.now(UTC).strftime('%H%M%S%f')}"
    with maker() as db:
        _create_test_session(db, sid)
        st = db.get(SupervisorState, sid)
        assert st is not None
        st.llm_budget_calls = 1
        st.llm_budget_tokens = 5000  # Isolate the call cap from the output-exposure bound.
        db.commit()

    # 1. Retry on 503 MUST be blocked when llm_budget_calls == 1 (only 1 HTTP attempt sent!)
    http_calls = {"count": 0}

    def handler_503(request: httpx.Request) -> httpx.Response:
        http_calls["count"] += 1
        return httpx.Response(503, json={"error": {"message": "unavailable"}})

    settings = Settings(
        model_provider="gemini",
        model_name="gemini-3.5-flash-lite",
        model_fallback_name="gemini-3.1-flash-lite",
        model_api_key=SecretStr("test-key"),
        model_max_retries=2,
        model_timeout_seconds=5,
    )
    client_503 = httpx.Client(transport=httpx.MockTransport(handler_503))
    adapter = LLMModelAdapter(settings=settings, http_client=client_503)

    with session_budget_context(sid):
        with pytest.raises(BudgetExhaustedError):
            adapter.generate_structured_json("sys", "user")

    assert http_calls["count"] == 1
    with maker() as db:
        st2 = db.get(SupervisorState, sid)
        assert st2 is not None
        assert st2.llm_attempts_count == 1
        assert st2.llm_failed_count == 1
        assert st2.llm_reserved_calls == 0

    # 2. Gemini MAX_TOKENS records usageMetadata (incl. thoughtsTokenCount) BEFORE raising!
    sid2 = f"SESS-TRUNC-{datetime.now(UTC).strftime('%H%M%S%f')}"
    with maker() as db:
        _create_test_session(db, sid2)
        st_t = db.get(SupervisorState, sid2)
        assert st_t is not None
        st_t.llm_budget_calls = 5
        st_t.llm_budget_tokens = 10000
        db.commit()

    def handler_trunc(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": '{"partial":'}]}}
                ],
                "usageMetadata": {
                    "promptTokenCount": 400,
                    "cachedContentTokenCount": 0,
                    "candidatesTokenCount": 1024,
                    "thoughtsTokenCount": 210,
                    "totalTokenCount": 1634,
                },
            },
        )

    client_trunc = httpx.Client(transport=httpx.MockTransport(handler_trunc))
    adapter_trunc = LLMModelAdapter(settings=settings, http_client=client_trunc)
    with session_budget_context(sid2):
        with pytest.raises(ValueError, match="truncated"):
            adapter_trunc.generate_structured_json("sys", "user")

    with maker() as db:
        st_t2 = db.get(SupervisorState, sid2)
        assert st_t2 is not None
        assert st_t2.llm_tokens_used == 1634
        assert st_t2.llm_failed_count == 1
        assert st_t2.llm_reserved_tokens == 0


def test_commerce_full_pagination_past_200_and_authoritative_payment_status() -> None:
    """Verify cursor pagination handles 250+ orders & all 8 payment status cases pass."""
    # Build 250 mock orders served in pages of 200 via `after_id`
    all_orders = [
        {"id": f"ORD-{i:04d}", "status": "CONFIRMED", "total_vnd": 100_000} for i in range(1, 251)
    ]

    def commerce_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/service/orders":
            after_id = request.url.params.get("after_id")
            limit = int(request.url.params.get("limit", "200"))
            start = 0
            if after_id:
                for idx, o in enumerate(all_orders):
                    if o["id"] == after_id:
                        start = idx + 1
                        break
            return httpx.Response(200, json=all_orders[start : start + limit])
        return httpx.Response(200, json=[])

    conn = CommerceReadConnector(
        base_url="http://127.0.0.1:8100",
        service_key="k" * 32,
        merchant_id="M1",
        commerce_session_id="CS1",
        transport=httpx.MockTransport(commerce_handler),
    )
    fetched, _, is_complete = conn.list_all_orders(page_size=200)
    assert len(fetched) == 250
    assert is_complete is True
    assert fetched[-1]["id"] == "ORD-0250"

    # All 8 mandatory authoritative payment status scenarios (Section 14)
    # 1. Failed first, succeeded later -> PAID
    r1 = reconcile_order_payment_status(
        {"id": "O1", "status": "CONFIRMED", "total_vnd": 200_000},
        [
            {"payment_id": "P1", "status": "FAILED", "amount_vnd": 200_000},
            {
                "payment_id": "P2",
                "status": "SUCCEEDED",
                "amount_vnd": 200_000,
                "is_synced_to_order": True,
            },
        ],
    )
    assert r1.status == "PAID" and not r1.has_contradiction and r1.attempts_count == 2

    # 2. Succeeded then another failed attempt -> PAID
    r2 = reconcile_order_payment_status(
        {"id": "O2", "status": "CONFIRMED", "total_vnd": 200_000},
        [
            {
                "payment_id": "P1",
                "status": "SUCCEEDED",
                "amount_vnd": 200_000,
                "is_synced_to_order": True,
            },
            {"payment_id": "P2", "status": "FAILED", "amount_vnd": 200_000},
        ],
    )
    assert r2.status == "PAID" and not r2.has_contradiction

    # 3. Multiple succeeded payments (duplicate charge!) -> DUPLICATE_PAYMENT_CONFLICT
    r3 = reconcile_order_payment_status(
        {"id": "O3", "status": "CONFIRMED", "total_vnd": 200_000},
        [
            {"payment_id": "P1", "status": "SUCCEEDED", "amount_vnd": 200_000},
            {"payment_id": "P2", "status": "SUCCEEDED", "amount_vnd": 200_000},
        ],
    )
    assert r3.status == "DUPLICATE_PAYMENT_CONFLICT" and r3.has_contradiction

    # 4. Pending -> PENDING
    r4 = reconcile_order_payment_status(
        {"id": "O4", "status": "PENDING_PAYMENT", "total_vnd": 200_000},
        [{"payment_id": "P1", "status": "PENDING", "amount_vnd": 200_000}],
    )
    assert r4.status == "PENDING"

    # 5. Unknown outcome -> UNKNOWN_OUTCOME + contradiction
    r5 = reconcile_order_payment_status(
        {"id": "O5", "status": "PENDING_PAYMENT", "total_vnd": 200_000},
        [{"payment_id": "P1", "status": "UNKNOWN", "amount_vnd": 200_000}],
    )
    assert r5.status == "UNKNOWN_OUTCOME" and r5.has_contradiction

    # 6. Partial refund -> PARTIALLY_REFUNDED
    r6 = reconcile_order_payment_status(
        {"id": "O6", "status": "DELIVERED", "total_vnd": 200_000},
        [
            {
                "payment_id": "P1",
                "status": "SUCCEEDED",
                "amount_vnd": 200_000,
                "refunded_amount_vnd": 50_000,
            }
        ],
    )
    assert r6.status == "PARTIALLY_REFUNDED"

    # 7. Full refund -> REFUNDED
    r7 = reconcile_order_payment_status(
        {"id": "O7", "status": "DELIVERED", "total_vnd": 200_000},
        [
            {
                "payment_id": "P1",
                "status": "SUCCEEDED",
                "amount_vnd": 200_000,
                "refunded_amount_vnd": 200_000,
            }
        ],
    )
    assert r7.status == "REFUNDED"

    # 8. Order CANCELLED + payment SUCCEEDED -> CONFLICT (never hidden!)
    r8 = reconcile_order_payment_status(
        {"id": "O8", "status": "CANCELLED", "total_vnd": 200_000},
        [
            {
                "payment_id": "P1",
                "status": "SUCCEEDED",
                "amount_vnd": 200_000,
                "refunded_amount_vnd": 0,
            }
        ],
    )
    assert r8.status == "CONFLICT" and r8.has_contradiction


def test_incident_grouping_stable_id_max_severity_and_all_mixed_states() -> None:
    """Group ID stays stable across lead reorder, severity = max active, all states preserved."""
    m1 = {
        "incident_id": "INC-1",
        "groupable": True,
        "session_id": "S1",
        "merchant_id": "M1",
        "world_epoch": 1,
        "category": "FULFILLMENT",
        "category_label_vi": "Giao nhận",
        "reason_code": "D03",
        "title_vi": "Đơn quá hạn",
        "summary_vi": "s1",
        "severity": "MEDIUM",
        "severity_vi": "Trung bình",
        "lifecycle_state": "OBSERVED",
        "lifecycle_state_vi": "Đang theo dõi",
        "execution_state": "WAITING_APPROVAL",
        "first_observed_at": "2026-11-29T01:00:00Z",
        "last_observed_at": "2026-11-29T01:05:00Z",
    }
    m2 = {
        **m1,
        "incident_id": "INC-2",
        "severity": "CRITICAL",
        "severity_vi": "Khẩn cấp",
        "execution_state": "UNKNOWN_OUTCOME",
    }
    g_a = group_business_incidents([m1, m2])[0]
    g_b = group_business_incidents([m2, m1])[0]
    assert g_a["group_id"] == g_b["group_id"]
    assert g_a["severity"] == "CRITICAL"
    assert g_a["execution_state"] == "MIXED"
    assert "chờ phê duyệt" in g_a["execution_state_vi"]
    assert "kết quả bất định" in g_a["execution_state_vi"]
