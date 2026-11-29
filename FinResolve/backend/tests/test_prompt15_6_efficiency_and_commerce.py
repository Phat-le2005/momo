"""Prompt 15.6 Regression Suite: LLM Budget Reservation, Triage, D03 Formatting & Business APIs."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.api.v1.experience import _index_incidents_by_entity
from app.incidents import classify_anomaly, group_business_incidents, triage_anomaly
from app.supervisor.service import (
    CONSERVATIVE_LLM_TOKEN_RESERVATION,
    estimate_llm_request_tokens,
)


def _bootstrap_session(client: TestClient) -> tuple[str, str]:
    res = client.post("/api/v1/experience/bootstrap", json={"ttl_minutes": 60})
    assert res.status_code == 200, res.text
    body = res.json()
    return str(body["session"]["session_id"]), str(body["session"]["token"])


def test_request_aware_token_estimation_never_shrinks_below_safe_floor() -> None:
    """Reservation must never shrink below CONSERVATIVE_LLM_TOKEN_RESERVATION."""
    assert estimate_llm_request_tokens(0) == CONSERVATIVE_LLM_TOKEN_RESERVATION
    assert estimate_llm_request_tokens(12000) > CONSERVATIVE_LLM_TOKEN_RESERVATION


def test_intelligent_triage_routes_deterministic_vs_agentic_ai() -> None:
    """D03/D06/D08/D01 avoid wasteful LLM calls; D04/CLAIM_VERIF/OPEN_MV get full Agentic AI."""
    d03 = triage_anomaly(detector_code="D03", anomaly_type="ORDER_STALLED", severity="MEDIUM")
    assert d03.route == "BUSINESS_ACTION_REQUIRED"
    assert d03.requires_llm is False

    d06 = triage_anomaly(
        detector_code="D06", anomaly_type="MISSING_EVENT_DELIVERY", severity="MEDIUM"
    )
    assert d06.route == "DETERMINISTIC_CHECK"
    assert d06.requires_llm is False

    d01 = triage_anomaly(detector_code="D01", anomaly_type="PAYMENT_SYNC_MISMATCH", severity="HIGH")
    assert d01.route == "SAFE_AUTOMATIC_RECOVERY"
    assert d01.requires_llm is False

    d04 = triage_anomaly(detector_code="D04", anomaly_type="REFUND_ANOMALY", severity="CRITICAL")
    assert d04.route == "LLM_INVESTIGATION_REQUIRED"
    assert d04.requires_llm is True

    claim = triage_anomaly(
        detector_code="CLAIM_VERIF",
        anomaly_type="SUSPICIOUS_PAYMENT_RECEIPT_CLAIM",
        severity="HIGH",
    )
    assert claim.route == "LLM_INVESTIGATION_REQUIRED"
    assert claim.requires_llm is True

    open_mv = triage_anomaly(
        detector_code="OPEN_MV",
        anomaly_type="UNKNOWN_BUSINESS_ANOMALY",
        severity="HIGH",
    )
    assert open_mv.route == "LLM_INVESTIGATION_REQUIRED"
    assert open_mv.requires_llm is True


def test_d03_human_duration_formatting_and_groupable_fulfillment_tasks() -> None:
    """158045s (2634m 5s) must format as '1 ngày 19 giờ 54 phút', never '2634 phút'."""
    cls = classify_anomaly(
        detector_code="D03",
        anomaly_type="ORDER_STALLED",
        affected_order_id="ORD-SLOW",
        affected_payment_id=None,
        affected_entities={"order_id": "ORD-SLOW", "order_status": "CONFIRMED"},
        evidence_refs=[{"status": "CONFIRMED", "stalled_seconds": 158045}],
    )
    assert "1 ngày 19 giờ 54 phút" in cls.summary_vi
    assert "2634 phút" not in cls.summary_vi
    assert cls.groupable is True


def test_grouping_aggregates_mixed_execution_states_truthfully() -> None:
    """Mixed member execution states must be summarized explicitly, never copied from lead."""
    groups = group_business_incidents(
        [
            {
                "incident_id": "A1",
                "session_id": "S1",
                "merchant_id": "M1",
                "world_epoch": 1,
                "category": "SYNC",
                "reason_code": "MISSING_EVENT_ORDER_CREATED",
                "title_vi": "Thông tin tạo đơn chưa đồng bộ",
                "groupable": True,
                "lifecycle_state": "INVESTIGATING",
                "lifecycle_state_vi": "AI đang kiểm tra",
                "execution_state": "INVESTIGATING",
                "execution_state_vi": "AI thực sự đang điều tra",
                "first_observed_at": "2026-11-29T01:00:00Z",
                "last_observed_at": "2026-11-29T01:00:00Z",
            },
            {
                "incident_id": "A2",
                "session_id": "S1",
                "merchant_id": "M1",
                "world_epoch": 1,
                "category": "SYNC",
                "reason_code": "MISSING_EVENT_ORDER_CREATED",
                "title_vi": "Thông tin tạo đơn chưa đồng bộ",
                "groupable": True,
                "lifecycle_state": "INVESTIGATING",
                "lifecycle_state_vi": "AI đang kiểm tra",
                "execution_state": "BUDGET_EXHAUSTED",
                "execution_state_vi": "Tạm dừng phân tích nâng cao (hết ngân sách)",
                "first_observed_at": "2026-11-29T01:00:10Z",
                "last_observed_at": "2026-11-29T01:00:10Z",
            },
        ]
    )
    assert len(groups) == 1
    assert groups[0]["execution_state"] == "MIXED"
    assert "1 đang điều tra" in groups[0]["execution_state_vi"]
    assert "1 tạm dừng AI" in groups[0]["execution_state_vi"]


def test_multi_incident_entity_indexing_excludes_recovered_from_active() -> None:
    """Orders with multiple active incidents keep all of them; recovered go to historical."""
    active_by_order, hist_by_order, _, _ = _index_incidents_by_entity(
        [
            {"incident_id": "I1", "affected_order_id": "ORD-1", "lifecycle_state": "OBSERVED"},
            {"incident_id": "I2", "affected_order_id": "ORD-1", "lifecycle_state": "ESCALATED"},
            {"incident_id": "I3", "affected_order_id": "ORD-1", "lifecycle_state": "RECOVERED"},
        ]
    )
    assert len(active_by_order["ORD-1"]) == 2
    assert len(hist_by_order["ORD-1"]) == 1


def test_business_commerce_endpoints_handle_unconfigured_gracefully(client: TestClient) -> None:
    """All /experience/business/* endpoints return 200 with source_available=False (zero 500s)."""
    _, tok = _bootstrap_session(client)
    headers = {"X-Demo-Session": tok}
    for path in (
        "/api/v1/experience/business/summary",
        "/api/v1/experience/business/orders",
        "/api/v1/experience/business/payments",
        "/api/v1/experience/business/refunds",
        "/api/v1/experience/business/inventory",
    ):
        res = client.get(path, headers=headers)
        assert res.status_code == 200, f"{path} failed: {res.text}"
        assert "source_available" in res.json()
