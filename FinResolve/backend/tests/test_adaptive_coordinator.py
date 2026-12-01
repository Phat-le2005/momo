"""Vertical-slice scenarios with PostgreSQL, B1 and a mock Gemini transport."""

import json
from dataclasses import replace
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import select

from app.ai_core.adaptive_coordinator import AdaptiveShadowCoordinator
from app.ai_core.agents.runtime import ModelAgentPlannerAdapter
from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.models import ActionProposal, SimOrder, SimPayment, SimPaymentEvent
from app.monitoring.detectors import (
    CommerceSnapshot,
    DetectedAnomaly,
    detect_d01_payment_sync_mismatch,
)
from tests import test_g2_shared_reads as shared_fixture
from tests.test_g0_characterization import adapter_for, gemini_fixture
from tests.test_g2_shared_reads import ORDER_ID, PAYMENT_ID
from tests.test_shadow_safety import MARKER, claim

subject = shared_fixture.subject


def detect():
    # Existing pure detector, fed a translated simulator fixture. Its output is a hint.
    snapshot = CommerceSnapshot(
        "MERCHANT_MOCK_01",
        "fixture",
        datetime.now(UTC),
        orders=[{"id": ORDER_ID, "status": "PENDING_PAYMENT"}],
        payments=[{"payment_id": PAYMENT_ID, "order_id": ORDER_ID, "status": "SUCCEEDED"}],
    )
    return detect_d01_payment_sync_mismatch(snapshot, grace_seconds=0)[0]


def backlog():
    return DetectedAnomaly(
        "D08",
        "OPERATIONAL_DEGRADATION",
        "fixture",
        "CRITICAL",
        ORDER_ID,
        PAYMENT_ID,
        {},
        [],
        MARKER,
    )


def reply():
    return gemini_fixture(
        json.dumps(
            {
                "action_kind": "READ_TOOL",
                "tool_calls": [
                    {"tool_name": "get_refund_history", "args": {"payment_id": "payment"}}
                ],
            }
        ),
        usage={"promptTokenCount": 30, "candidatesTokenCount": 10, "totalTokenCount": 40},
    )


def record(name, report):
    print(
        "VERTICAL_SLICE_TRACE "
        + json.dumps(
            {
                "scenario": name,
                "decision": report.outcome,
                "recommendation": report.recommendation,
                "trace": report.trace,
                "logical_reads": report.logical_reads,
                "physical_reads": report.physical_reads,
                "llm_calls": report.llm_calls,
                "elapsed_ms": report.elapsed_ms,
            }
        )
    )
    with get_sessionmaker()() as db:
        assert db.scalars(select(ActionProposal)).all() == []
        assert db.get(SimOrder, ORDER_ID).status == "PENDING"


def test_shadow_d01_fast_path(subject):
    with claim(subject):
        result = AdaptiveShadowCoordinator().run("CASE-G2", "INC-G2", detect())
    assert result.recommendation == "REVIEW_ORDER_SYNC"
    assert result.triage == "SAFE_AUTOMATIC_RECOVERY"
    assert (result.logical_reads, result.physical_reads, result.llm_calls) == (3, 3, 0)
    record("d01_fast_path", result)


@pytest.mark.parametrize("delegate", [False, True], ids=["finance_only", "finance_plus_operations"])
def test_paired_backlog_with_same_fixture_and_script(subject, delegate):
    requests = []

    def handler(request):
        requests.append(request.content)
        return reply()

    with get_sessionmaker().begin() as db:
        db.add(
            SimPaymentEvent(
                id="SYNTHETIC-CALLBACK",
                session_id=subject,
                payment_id=PAYMENT_ID,
                event_type="WEBHOOK_RECEIVED",
                provider="LOCAL_MOCK",
                payload_json={"comment": MARKER},
            )
        )
    with claim(subject), httpx.Client(transport=httpx.MockTransport(handler)) as http:
        result = AdaptiveShadowCoordinator(ModelAgentPlannerAdapter(adapter_for(http))).run(
            "CASE-G2", "INC-G2", backlog(), observations=3, delegate_operations=delegate
        )
    assert len(requests) == result.llm_calls == 1
    assert all(raw.encode() not in requests[0] for raw in (MARKER, ORDER_ID, PAYMENT_ID, subject))
    assert result.logical_reads == result.physical_reads == (4 if delegate else 3)
    assert result.recommendation == ("REVIEW_ORDER_SYNC" if delegate else None)
    assert result.outcome == ("REVIEW_REQUIRED" if delegate else "WAITING_EVIDENCE")
    assert any(x.get("role") == "operations_agent" for x in result.trace) == delegate
    record("backlog_finance_ops" if delegate else "backlog_finance_only", result)


def test_stops_on_budget_without_increasing_incident_cap(subject, monkeypatch):
    monkeypatch.setattr(get_settings(), "agent_max_total_read_tools", 2)
    with claim(subject):
        result = AdaptiveShadowCoordinator().run("CASE-G2", "INC-G2", detect())
    assert result.outcome == "BUDGET_EXHAUSTED" and result.recommendation is None
    assert (result.logical_reads, result.physical_reads, result.llm_calls) == (2, 2, 0)
    record("budget_stop", result)


def test_payment_changed_during_reasoning_never_becomes_recommendation(subject):
    def handler(request):
        with get_sessionmaker().begin() as db:
            db.get(SimPayment, PAYMENT_ID).status = "PENDING"
        return reply()

    with claim(subject), httpx.Client(transport=httpx.MockTransport(handler)) as http:
        result = AdaptiveShadowCoordinator(ModelAgentPlannerAdapter(adapter_for(http))).run(
            "CASE-G2", "INC-G2", backlog(), observations=3, delegate_operations=False
        )
    assert result.outcome == "FENCED_OR_UNAVAILABLE"
    assert result.recommendation is None and result.obligations == []
    assert (result.logical_reads, result.physical_reads, result.llm_calls) == (2, 2, 1)
    record("material_change", result)


def test_weak_signal_has_no_reads_or_model(subject):
    with claim(subject):
        result = AdaptiveShadowCoordinator().run(
            "CASE-G2", "INC-G2", replace(backlog(), severity="LOW")
        )
    assert result.outcome == "WATCH_ONLY"
    assert (result.logical_reads, result.physical_reads, result.llm_calls) == (0, 0, 0)
    record("weak_signal", result)


def test_lead_uses_one_bounded_reread_and_stops_for_review(subject):
    def handler(request):
        return gemini_fixture(
            json.dumps(
                {
                    "action_kind": "READ_TOOL",
                    "tool_calls": [
                        {"tool_name": "get_payment_record", "args": {"payment_id": "payment"}}
                    ],
                }
            ),
            usage={"promptTokenCount": 30, "candidatesTokenCount": 10, "totalTokenCount": 40},
        )

    with claim(subject), httpx.Client(transport=httpx.MockTransport(handler)) as http:
        result = AdaptiveShadowCoordinator(ModelAgentPlannerAdapter(adapter_for(http))).run(
            "CASE-G2",
            "INC-G2",
            replace(backlog(), detector_code="D05", anomaly_type="AMBIGUOUS_PAYMENT"),
        )
    assert result.outcome == "REVIEW_REQUIRED" and result.recommendation is None
    assert (result.logical_reads, result.physical_reads, result.llm_calls) == (3, 3, 1)
    assert any(x["stage"] == "reason" and x["role"] == "lead" for x in result.trace)
    record("lead_reread", result)
