"""Integrated worker and existing approval/executor on synthetic PostgreSQL."""

import json

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.ai_core import adaptive_integration
from app.ai_core.agents.runtime import ModelAgentPlannerAdapter
from app.ai_core.gemini_provider import local_input_bound
from app.ai_core.model_adapter import LLMModelAdapter
from app.core.config import Settings, get_settings
from app.db.session import get_sessionmaker
from app.models import (
    ActionProposal,
    Case,
    CaseEvent,
    IncidentCase,
    SimOrder,
    SimPaymentEvent,
    SimRefund,
    SupervisorActivity,
    Verification,
)
from app.supervisor.service import enqueue_case_investigation_job, process_next_supervisor_job
from tests import test_g2_shared_reads as g2
from tests.test_g0_characterization import gemini_fixture
from tests.test_prompt27_agent_console import headers


@pytest.fixture(autouse=True)
def exercise_g7_compatibility(monkeypatch):
    """Preserve historical G7 research scenarios independently of the AC-01 route tests."""
    from app.ai_core.adaptive_integration import enabled_for_case
    from app.incidents import adaptive_routing

    route = adaptive_routing.case_incident_route

    def compatibility(db, case_id, session_id):
        if enabled_for_case(db, case_id, session_id):
            return adaptive_routing.IncidentRoute("V1_COMPAT")
        return route(db, case_id, session_id)

    monkeypatch.setattr(adaptive_routing, "case_incident_route", compatibility)


subject = g2.subject


def enqueue(sid, *, cross_domain=False):
    with get_sessionmaker().begin() as db:
        link = db.get(IncidentCase, "link-CASE-G2")
        link.causal_factors_json = {
            "order_id": g2.ORDER_ID,
            "payment_id": g2.PAYMENT_ID,
            **({"error_code": "ERR_DROPPED_WEBHOOK_SYNC"} if cross_domain else {}),
        }
        if cross_domain:
            db.add(
                SimPaymentEvent(
                    id="EV-SYNTH",
                    session_id=sid,
                    payment_id=g2.PAYMENT_ID,
                    provider="LOCAL_MOCK",
                    source_mode="MOCK",
                    event_type="WEBHOOK_RECEIVED",
                )
            )
        enqueue_case_investigation_job(db, session_id=sid, case_id="CASE-G2")


def finish(sid):
    with get_sessionmaker()() as db:
        return db.scalar(
            select(CaseEvent).where(
                CaseEvent.session_id == sid, CaseEvent.type == "ADAPTIVE_INVESTIGATION_FINISHED"
            )
        )


def test_adaptive_worker_policy_approval_executor_and_console(
    client, active_session, subject, monkeypatch
):
    monkeypatch.setattr(get_settings(), "adaptive_coordinator_enabled", True)
    enqueue(subject)
    assert process_next_supervisor_job(session_id=subject, force_when_paused=True) is not None
    event = finish(subject)
    assert event is not None, "worker must persist the adaptive run"
    assert event.payload_json["stop_reason"] == "WAITING_APPROVAL"
    pid = event.payload_json["proposal_id"]
    with get_sessionmaker()() as db:
        proposal = db.get(ActionProposal, pid)
        assert proposal.params_json["recovery_skill"]["version"] == "LOCAL_MOCK_ORDER_SYNC_V1"
        assert proposal.status == "PROPOSED"
        assert db.get(SimOrder, g2.ORDER_ID).status == "PENDING"
        assert not db.scalar(select(Verification).where(Verification.case_id == "CASE-G2"))
    auth = headers(active_session)
    before = client.get("/api/v1/agent-console/runs/" + event.payload_json["run_id"], headers=auth)
    assert before.status_code == 200 and "ADAPTIVE_TOOL_RESULT" in before.text
    approval = client.post(
        f"/api/v1/actions/{pid}/simulate-demo-approval",
        headers=auth,
        json={"reason": "Explicit synthetic recovery approval"},
    )
    assert approval.status_code == 200, approval.text
    assert process_next_supervisor_job(session_id=subject, force_when_paused=True) is not None
    with get_sessionmaker()() as db:
        assert db.get(Case, "CASE-G2").state == "RESOLVED"
        assert db.get(SimOrder, g2.ORDER_ID).status == "PAID"
        verification = db.scalar(select(Verification).where(Verification.case_id == "CASE-G2"))
        assert verification.verdict == "PASSED"
        assert any(
            x.metadata_json.get("recovery") == "VERIFIED_RECOVERY"
            for x in db.scalars(
                select(SupervisorActivity).where(SupervisorActivity.session_id == subject)
            )
        )
    print(
        "PRODUCT_RECOVERY "
        + json.dumps(
            {
                "steps": event.payload_json,
                "console_status": before.status_code,
                "explicit_approval": approval.status_code,
                "independent_verdict": "PASSED",
                "final_case": "RESOLVED",
            }
        )
    )


@pytest.mark.parametrize(
    ("profile", "selection", "reads", "outcome"),
    [
        ("deterministic", "get_refund_history", 4, "WAITING_APPROVAL"),
        ("single_agent", "get_refund_history", 3, "WAITING_EVIDENCE"),
        ("adaptive", "get_refund_history", 4, "WAITING_APPROVAL"),
        ("adaptive_reread", "get_payment_record", 3, "REVIEW_REQUIRED"),
    ],
)
def test_worker_compares_profiles(subject, monkeypatch, profile, selection, reads, outcome):
    monkeypatch.setattr(get_settings(), "adaptive_coordinator_enabled", True)
    enqueue(subject, cross_domain=True)
    request_sizes = []

    def respond(request):
        body = json.loads(request.content)
        text = request.content.decode()
        assert "get_refund_history" in text and "get_payment_record" in text
        assert subject not in text and g2.ORDER_ID not in text and g2.PAYMENT_ID not in text
        request_sizes.append(
            {"bytes": len(request.content), "local_input_bound": local_input_bound(body)}
        )
        return gemini_fixture(
            json.dumps(
                {
                    "action_kind": "READ_TOOL",
                    "tool_calls": [{"tool_name": selection, "args": {"payment_id": "payment"}}],
                }
            ),
            usage={
                "promptTokenCount": 30,
                "cachedContentTokenCount": 0,
                "candidatesTokenCount": 10,
                "thoughtsTokenCount": 0,
                "totalTokenCount": 40,
            },
        )

    actual = adaptive_integration.investigate
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:

        def investigate(*args):
            planner = (
                None
                if profile == "deterministic"
                else ModelAgentPlannerAdapter(
                    LLMModelAdapter(
                        Settings(
                            model_provider="gemini",
                            model_name="gemini-3.6-flash",
                            model_api_key=SecretStr("g5-synthetic-fixture-key"),
                            model_max_retries=0,
                        ),
                        http_client=http,
                    )
                )
            )
            return actual(*args, planner=planner, delegate_operations=profile != "single_agent")

        monkeypatch.setattr(adaptive_integration, "investigate", investigate)
        process_next_supervisor_job(session_id=subject, force_when_paused=True)
    event = finish(subject)
    assert event is not None
    row = event.payload_json
    assert row["llm_calls"] == len(request_sizes) == (0 if profile == "deterministic" else 1)
    assert row["logical_reads"] == row["physical_reads"] == reads
    assert row["stop_reason"] == outcome
    assert bool(row["proposal_id"]) == (outcome == "WAITING_APPROVAL")
    print(
        "PRODUCT_WIRE "
        + json.dumps(
            {
                "profile": profile,
                "selected": selection if request_sizes else None,
                "request": request_sizes,
                "logical_reads": row["logical_reads"],
                "physical_reads": row["physical_reads"],
                "llm_calls": row["llm_calls"],
                "accounted_tokens": row["accounted_tokens"],
                "reference_cost_usd": row["reference_cost_usd"],
                "elapsed_ms": row["elapsed_ms"],
                "stop": outcome,
            }
        )
    )


def test_refund_uncertainty_routes_risk_without_a_proposal(subject, monkeypatch):
    monkeypatch.setattr(get_settings(), "adaptive_coordinator_enabled", True)
    enqueue(subject)
    with get_sessionmaker().begin() as db:
        db.get(Case, "CASE-G2").type = "REFUND_REQUEST"
        db.add(
            SimRefund(
                id="REF-UNKNOWN",
                session_id=subject,
                order_id=g2.ORDER_ID,
                payment_id=g2.PAYMENT_ID,
                status="UNKNOWN",
                amount=100,
                requested_amount=100,
                reason="Synthetic unknown fixture",
            )
        )
    process_next_supervisor_job(session_id=subject, force_when_paused=True)
    event = finish(subject)
    assert event.payload_json["stop_reason"] == "WAITING_EVIDENCE"
    assert event.payload_json["proposal_id"] is None and event.payload_json["llm_calls"] == 0
    with get_sessionmaker()() as db:
        reads = db.scalars(
            select(CaseEvent).where(
                CaseEvent.session_id == subject, CaseEvent.type == "ADAPTIVE_TOOL_RESULT"
            )
        ).all()
        assert any(e.payload_json.get("role") == "risk_agent" for e in reads)
        assert db.scalars(select(ActionProposal)).all() == []


def test_approved_skill_cannot_execute_after_refund_state_changes(
    client, active_session, subject, monkeypatch
):
    monkeypatch.setattr(get_settings(), "adaptive_coordinator_enabled", True)
    enqueue(subject)
    process_next_supervisor_job(session_id=subject, force_when_paused=True)
    pid = finish(subject).payload_json["proposal_id"]
    approval = client.post(
        f"/api/v1/actions/{pid}/simulate-demo-approval",
        headers=headers(active_session),
        json={"reason": "Explicit synthetic recovery approval"},
    )
    assert approval.status_code == 200
    with get_sessionmaker().begin() as db:
        db.add(
            SimRefund(
                id="REF-LATE",
                session_id=subject,
                order_id=g2.ORDER_ID,
                payment_id=g2.PAYMENT_ID,
                status="UNKNOWN",
                amount=100,
                requested_amount=100,
                reason="Changed after approval fixture",
            )
        )
    process_next_supervisor_job(session_id=subject, force_when_paused=True)
    with get_sessionmaker()() as db:
        assert db.get(SimOrder, g2.ORDER_ID).status == "PENDING"
        assert db.get(Case, "CASE-G2").state != "RESOLVED"
        assert not db.scalar(select(Verification).where(Verification.case_id == "CASE-G2"))
