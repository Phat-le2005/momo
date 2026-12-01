"""EGCR through PostgreSQL, the Supervisor queue, and the managed mock wire."""

import json
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import select

from app.ai_core import egcr_reasoning
from app.ai_core.adaptive_tasks import InvestigationContract, child_tasks
from app.ai_core.egcr_knowledge import load_knowledge
from app.ai_core.gemini_gateway import ManagedGeminiAdapter
from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.models import (
    ActionProposal,
    AgentTask,
    IncidentCase,
    SharedReadAttempt,
    SimOrder,
    SimPayment,
    SimPaymentEvent,
    SupervisorJob,
    Verification,
)
from app.models.gemini import GeminiAttempt
from app.supervisor.service import enqueue_case_investigation_job, process_next_supervisor_job
from tests import test_g2_shared_reads as g2
from tests import test_gemini_gateway as gf
from tests.test_adaptive_coordinator_ac01 import _advance, _root, _setup
from tests.test_g0_characterization import gemini_fixture
from tests.test_prompt27_agent_console import headers

subject = g2.subject
gateway_env = gf.gateway_env


def _event(event_type="WEBHOOK_RECEIVED", event_id="EGCR-EVENT"):
    return SimPaymentEvent(
        id=event_id,
        session_id=None,
        payment_id=g2.PAYMENT_ID,
        provider="LOCAL_MOCK",
        event_type=event_type,
        request_id="EGCR-PRIVATE-REQUEST",
    )


def _configure(subject, monkeypatch, *, delivery=False, mismatch=False, receipt=False):
    _setup(subject, monkeypatch)
    monkeypatch.setattr(get_settings(), "agent_egcr_enabled", True)
    monkeypatch.setattr(get_settings(), "agent_specialist_b1_enabled", True)
    with get_sessionmaker().begin() as db:
        link = db.get(IncidentCase, "link-CASE-G2")
        if delivery:
            link.causal_factors_json = {
                **link.causal_factors_json,
                "error_code": "ERR_DROPPED_WEBHOOK_SYNC",
            }
        if mismatch:
            db.get(SimPayment, g2.PAYMENT_ID).amount += 100
        if receipt:
            event = _event()
            event.session_id = subject
            db.add(event)
        enqueue_case_investigation_job(db, session_id=subject, case_id="CASE-G2")


def _gateway(client, gateway_env):
    account = gf.add(client, gf.PROJECT, gf.KEY_A, [gf.FAST])
    assert gf.quota(client, gf.PROJECT, gf.FAST).is_success
    assert gf.enable(client, account).is_success


def _reply(action="COMPLETE", *, hypotheses=None, findings=None, requests=None):
    return {
        "action_kind": action,
        "egcr_delta": {
            "schema_version": 1,
            "hypotheses": hypotheses or [],
            "findings": findings or [],
            "requests": requests or [],
            "stop_reason": "NEEDS_EVIDENCE" if requests else "ASSESSED",
        },
    }


def _model_response(payload):
    return gemini_fixture(
        json.dumps(payload),
        usage={
            "promptTokenCount": 220,
            "candidatesTokenCount": 48,
            "totalTokenCount": 268,
        },
    )


def _drive(session, limit=9, *, cancelled=False):
    for _ in range(limit):
        job = process_next_supervisor_job(session_id=session)
        if not job:
            return
        assert job["status"] in ({"COMPLETED", "CANCELLED"} if cancelled else {"COMPLETED"}), job
    pytest.fail("EGCR did not stop at the bounded frontier")


@pytest.mark.parametrize(
    "variant",
    [
        "received",
        "absent",
        "forged",
        "stale",
        "no_progress",
        "unknown",
        "invalid_finding",
        "cancelled",
    ],
)
def test_egcr_model_delta_changes_worker_frontier(
    client, active_session, subject, gateway_env, monkeypatch, variant
):
    _gateway(client, gateway_env)
    received = variant in {"received", "stale", "invalid_finding"}
    _configure(subject, monkeypatch, delivery=True, mismatch=True, receipt=received)
    roles = []
    wires = []

    def handler(request):
        for forbidden in (
            g2.ORDER_ID,
            g2.PAYMENT_ID,
            subject,
            "EGCR-PRIVATE-REQUEST",
            "PRIVATE-FIXTURE",
            "EGCR-EVENT",
        ):
            assert forbidden.encode() not in request.content
        assert len(request.content) < 8500
        if request.url.path.endswith(":countTokens"):
            return httpx.Response(200, json={"totalTokens": 220})
        assert request.url.path.endswith(":generateContent")
        body = json.loads(request.content)
        prompt = body["systemInstruction"]["parts"][0]["text"]
        packet = json.loads(body["contents"][0]["parts"][0]["text"])
        role = packet["role"]
        roles.append(role)
        wires.append(packet)
        assert packet["authority"] == "ONE_READ_ONLY_QUANTUM"
        assert any(x["state"] == "CONFLICT" for x in packet["obligations"])
        facts = {item["tool"]: item["ref"] for item in packet["facts"]}
        if role == "lead":
            assert "Lead reasoning" in prompt
            assert packet["finance"]["amount_equal"] is False
            with get_sessionmaker()() as db:
                assert set(_root(db).handoff_json["children"]) == {
                    "order",
                    "payment",
                    "lead_diagnosis",
                }
            refs = [facts["get_order"], facts["get_payment_record"]]
            if variant == "cancelled":
                with get_sessionmaker().begin() as db:
                    active = db.scalars(
                        select(SupervisorJob).where(
                            SupervisorJob.session_id == subject,
                            SupervisorJob.job_type == "ADAPTIVE_TASK",
                            SupervisorJob.status == "RUNNING",
                        )
                    ).one()
                    active.cancel_requested_at = datetime.now(UTC)
            if variant == "unknown":
                return gemini_fixture(json.dumps(_reply()))
            if variant == "no_progress":
                return _model_response(_reply())
            if variant == "forged":
                return _model_response(
                    _reply(
                        "REQUEST_HANDOFF",
                        requests=[
                            {
                                "capability": "INSPECT_DELIVERY_HISTORY",
                                "target": "order",
                                "refs": ["f8"],
                            }
                        ],
                    )
                )
            return _model_response(
                _reply(
                    "REQUEST_HANDOFF",
                    hypotheses=[
                        {"code": code, "target": "payment", "refs": refs}
                        for code in ("CALLBACK_RECORDED", "CALLBACK_NOT_RECORDED")
                    ],
                    requests=[
                        {"capability": "INSPECT_DELIVERY_HISTORY", "target": "order", "refs": refs}
                    ],
                )
            )
        if role == "operations_agent":
            assert "Operations reasoning" in prompt
            assert set(facts) == {"get_order", "get_order_events"}
            events = next(x["value"] for x in packet["facts"] if x["tool"] == "get_order_events")
            assert events["coverage"] == "COMPLETE"
            observed = any(item["event_type"] == "WEBHOOK_RECEIVED" for item in events["timeline"])
            assert observed == received
            assert packet["hypotheses"]["CALLBACK_RECORDED"] == (
                "SUPPORTED" if received else "REFUTED"
            )
            if variant == "stale":
                with get_sessionmaker().begin() as db:
                    extra = _event("STATUS_CHANGED", "EGCR-MATERIAL-CHANGE")
                    extra.session_id = subject
                    db.add(extra)
            refs = [facts["get_order_events"]]
            finding = {
                "code": "CALLBACK_RECEIVED" if observed else "CALLBACK_ABSENT_IN_COVERED_HISTORY",
                "refs": [facts["get_order"]] if variant == "invalid_finding" else refs,
            }
            return _model_response(
                _reply(
                    "REQUEST_HANDOFF" if observed and variant != "invalid_finding" else "COMPLETE",
                    findings=[finding],
                    requests=[
                        {
                            "capability": "CHECK_FINANCIAL_CONFLICT",
                            "target": "payment",
                            "refs": refs,
                        }
                    ]
                    if observed and variant != "invalid_finding"
                    else [],
                )
            )
        assert role == "critic_agent" and "Critic reasoning" in prompt
        assert packet["finance"]["amount_equal"] is False
        return _model_response(
            _reply(
                findings=[
                    {
                        "code": "AMOUNT_OR_CURRENCY_CONFLICT",
                        "refs": [facts["get_order"], facts["get_payment_record"]],
                    }
                ]
            )
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as transport:
        adapter = ManagedGeminiAdapter(gateway_env, transport)
        monkeypatch.setattr(egcr_reasoning, "get_model_adapter", lambda: adapter)
        _drive(subject, cancelled=variant == "cancelled")
    mode = "critic_agent" if variant == "received" else None
    expected = (
        ["lead"]
        if variant in {"forged", "no_progress", "unknown", "cancelled"}
        else ["lead", "operations_agent"]
    )
    if mode is not None:
        expected.append(mode)
    assert roles == expected, roles
    with get_sessionmaker()() as db:
        root = _root(db)
        receipt = root.adaptive_receipt
        assert root.adaptive_contract["version"] == 3
        assert not receipt["action_ready"] and not db.scalars(select(ActionProposal)).all()
        assert receipt["physical_reads"] == (
            2 if variant in {"forged", "no_progress", "unknown", "cancelled"} else 3
        )
        if variant == "stale":
            assert receipt["stop_reason"] == "SUPERSEDED"
            assert receipt["knowledge"]["validity"] == "STALE"
            assert not receipt["knowledge"]["findings"]
        elif variant == "cancelled":
            assert receipt["stop_reason"] == "CANCELLED"
            assert receipt["knowledge"]["validity"] == "STALE"
            assert not receipt["knowledge"]["requests"]
        elif variant == "unknown":
            assert receipt["stop_reason"] == "DISPATCH_UNKNOWN"
            assert receipt["llm_calls"] == 1 and len(root.handoff_json["children"]) == 3
        elif variant == "invalid_finding":
            assert receipt["knowledge"]["findings"] == {}
            assert (
                db.get(
                    AgentTask, root.handoff_json["children"]["interpret_delivery"]
                ).adaptive_receipt["stop_reason"]
                == "EGCR_DELTA_REJECTED"
            )
        elif variant in {"forged", "no_progress"}:
            assert len(root.handoff_json["children"]) == 3
            assert receipt["knowledge"]["findings"] == {}
            stop = "EGCR_DELTA_REJECTED" if variant == "forged" else "NO_PROGRESS"
            assert (
                db.get(AgentTask, root.handoff_json["children"]["lead_diagnosis"]).adaptive_receipt[
                    "stop_reason"
                ]
                == stop
            )
        else:
            knowledge = receipt["knowledge"]
            assert knowledge["processing"] == "UNKNOWN"
            assert knowledge["discriminated_pairs"] == 1
            assert knowledge["hypotheses"]["CALLBACK_NOT_RECORDED"]["state"] == (
                "REFUTED" if received else "SUPPORTED"
            )
            assert ("AMOUNT_OR_CURRENCY_CONFLICT" in knowledge["findings"]) == (
                variant == "received"
            )
            assert ("CALLBACK_RECEIVED" in knowledge["findings"]) == received
            assert knowledge["finance"]["amount_equal"] is False
            assert receipt["llm_calls"] == len(roles)
            assert list(
                db.scalars(
                    select(GeminiAttempt.total_tokens).where(
                        GeminiAttempt.budget_session_id == subject,
                        GeminiAttempt.kind == "GENERATE",
                        GeminiAttempt.status == "SUCCESS",
                    )
                )
            ) == [268] * len(roles)
            assert len(knowledge["facts"]) == 3
            assert "history_check" in [
                step for item in receipt["selection_trace"] for step in item["selected"]
            ]
        assert len(wires) == len(roles)
    assert process_next_supervisor_job(session_id=subject) is None
    incident = client.get("/api/v1/incidents/INC-G2", headers=headers(active_session))
    assert incident.is_success
    projection = next(
        task for task in incident.json()["assigned_tasks"] if task["role"] == "COORDINATOR"
    )
    assert projection["diagnostic_summary"]["revision"] == receipt["knowledge"]["revision"]
    assert "timeline" not in str(projection["diagnostic_summary"])


@pytest.mark.parametrize("delivery,refund_race", [(False, False), (True, False), (False, True)])
def test_egcr_zero_model_skill_and_projection_authority(
    client, active_session, subject, monkeypatch, delivery, refund_race
):
    _configure(subject, monkeypatch, delivery=delivery, receipt=delivery)
    _drive(subject)
    with get_sessionmaker().begin() as db:
        root = _root(db)
        assert root.adaptive_receipt["llm_calls"] == 0
        assert root.adaptive_receipt["physical_reads"] == 3 + int(delivery)
        assert root.adaptive_receipt["stop_reason"] == "WAITING_APPROVAL"
        assert root.adaptive_receipt["knowledge"]["finance"]["amount_equal"]
        proposal = db.scalars(select(ActionProposal)).one()
        proposal_id = proposal.id
        assert db.get(SimOrder, g2.ORDER_ID).status == "PENDING"
        contract = InvestigationContract.model_validate(root.adaptive_contract)
        children = child_tasks(db, root)
        child = children["payment"]
        proof = child.adaptive_receipt["observations"][0]
        canonical = db.get(SharedReadAttempt, proof["ref"]).result_json
        assert canonical["data"] == {}
        assert canonical["diagnostic_projection"]["data"]["amount"] == 1000
        child.adaptive_receipt = {
            **child.adaptive_receipt,
            "observations": [{**proof, "data": {"amount": 5000}}],
        }
        view = load_knowledge(db, root, children, contract, g2.ORDER_ID, g2.PAYMENT_ID)
        assert "get_payment_record" not in view.facts
        # A valid order reference still cannot be borrowed by the payment task.
        order_ref = children["order"].adaptive_receipt["observations"][0]["ref"]
        child.adaptive_receipt = {
            **child.adaptive_receipt,
            "observations": [{"ref": order_ref, "tool": "get_payment_record"}],
        }
        child.evidence_refs = [order_ref]
        assert (
            "get_payment_record"
            not in load_knowledge(db, root, children, contract, g2.ORDER_ID, g2.PAYMENT_ID).facts
        )
    approved = client.post(
        f"/api/v1/actions/{proposal_id}/simulate-demo-approval",
        headers=headers(active_session),
        json={"reason": "EGCR offline synthetic approval"},
    )
    assert approved.status_code == 200
    if refund_race:
        from app.models import SimRefund

        with get_sessionmaker().begin() as db:
            db.add(
                SimRefund(
                    id="EGCR-CONCURRENT-REFUND",
                    session_id=subject,
                    order_id=g2.ORDER_ID,
                    payment_id=g2.PAYMENT_ID,
                    status="UNKNOWN",
                    amount=100,
                    requested_amount=100,
                    reason="Post-approval synthetic interleaving",
                )
            )
        result = process_next_supervisor_job(session_id=subject)
        assert result["status"] == "FAILED"
        assert "RECOVERY_SKILL_PRECONDITION_CHANGED" in result["error"]
        with get_sessionmaker()() as db:
            assert not db.scalars(select(Verification)).all()
            assert db.get(SimOrder, g2.ORDER_ID).status == "PENDING"
            assert _root(db).adaptive_receipt["stop_reason"] == "RECOVERY_REVIEW_REQUIRED"
    else:
        _advance(subject)
        with get_sessionmaker()() as db:
            assert db.scalars(select(Verification)).one().verdict == "PASSED"
            assert _root(db).adaptive_receipt["stop_reason"] == "VERIFIED_RECOVERY"


def test_egcr_flag_off_holds_owned_inflight_root(client, active_session, subject, monkeypatch):
    _configure(subject, monkeypatch)
    _advance(subject)
    monkeypatch.setattr(get_settings(), "agent_egcr_enabled", False)
    response = client.post("/api/v1/incidents/INC-G2/taskforce", headers=headers(active_session))
    assert response.status_code == 200 and response.headers["X-Incident-Route"] == "HOLD"
    _drive(subject)
    with get_sessionmaker()() as db:
        root = _root(db)
        assert root.adaptive_contract["version"] == 3
        assert root.adaptive_receipt["stop_reason"] == "EGCR_DISABLED_HOLD"
        assert not db.scalars(select(SharedReadAttempt)).all()


@pytest.mark.parametrize("cap", [3, 1])
def test_egcr_parallel_receipts_share_cap_and_append_once(subject, monkeypatch, cap):
    import multiprocessing

    from tests.test_adaptive_base import _parallel_read_worker

    _configure(subject, monkeypatch)
    monkeypatch.setattr(get_settings(), "agent_max_total_read_tools", cap)
    monkeypatch.setenv("ADAPTIVE_COORDINATOR_ENABLED", "true")
    monkeypatch.setenv("AGENT_EGCR_ENABLED", "true")
    monkeypatch.setenv("AGENT_SPECIALIST_B1_ENABLED", "true")
    monkeypatch.setenv("AGENT_MAX_TOTAL_READ_TOOLS", str(cap))
    _advance(subject)
    spawn = multiprocessing.get_context("spawn")
    barrier, results = spawn.Barrier(2), spawn.Queue()
    children = [
        spawn.Process(
            target=_parallel_read_worker, args=(subject, f"egcr-{i}", barrier, results, cap == 1)
        )
        for i in range(2)
    ]
    try:
        for worker in children:
            worker.start()
        jobs = [results.get(timeout=35) for _ in children]
        assert len({job["job_id"] for job in jobs}) == 2
        assert all(job["status"] == "COMPLETED" for job in jobs)
        for worker in children:
            worker.join(timeout=5)
            assert worker.exitcode == 0
    finally:
        for worker in children:
            if worker.is_alive():
                worker.terminate()
                worker.join(timeout=5)
        results.close()
        results.join_thread()
    _drive(subject)
    with get_sessionmaker()() as db:
        root = _root(db)
        receipt = root.adaptive_receipt
        assert len(receipt["knowledge"]["facts"]) == cap
        assert receipt["physical_reads"] == cap
        assert receipt["llm_calls"] == 0
        assert receipt["stop_reason"] == ("WAITING_APPROVAL" if cap == 3 else "BUDGET_EXHAUSTED")
        if cap == 3:
            assert set(root.handoff_json["children"]) == {"order", "payment", "exposure"}
            assert sum("exposure" in row["selected"] for row in receipt["selection_trace"]) == 1


def test_egcr_refund_review_is_advisory(subject, monkeypatch):
    from app.models import Case

    _configure(subject, monkeypatch)
    with get_sessionmaker().begin() as db:
        db.get(Case, "CASE-G2").type = "REFUND_REQUEST"
    _drive(subject)
    with get_sessionmaker()() as db:
        root = _root(db)
        assert root.adaptive_receipt["stop_reason"] == "REVIEW_REQUIRED"
        assert root.adaptive_receipt["llm_calls"] == 0
        assert not db.scalars(select(ActionProposal)).all()


def test_ac01_paired_delivery_conflict_keeps_legacy_tool_frontier(
    client, subject, gateway_env, monkeypatch
):
    from app.ai_core import adaptive_integration

    _gateway(client, gateway_env)
    _configure(subject, monkeypatch, delivery=True, mismatch=True, receipt=True)
    monkeypatch.setattr(get_settings(), "agent_egcr_enabled", False)
    roles = []

    def handler(request):
        if request.url.path.endswith(":countTokens"):
            return httpx.Response(200, json={"totalTokens": 220})
        packet = json.loads(json.loads(request.content)["contents"][0]["parts"][0]["text"])
        roles.append(packet["role"])
        return _model_response(
            {"action_kind": "READ_TOOL", "tool_calls": packet["offered_tool_calls"][:1]}
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as transport:
        adapter = ManagedGeminiAdapter(gateway_env, transport)
        monkeypatch.setattr(adaptive_integration, "get_model_adapter", lambda: adapter)
        _drive(subject)
    with get_sessionmaker()() as db:
        root = _root(db)
        receipt = root.adaptive_receipt
        assert root.adaptive_contract["version"] == 2
        assert roles == ["critic_agent"]
        assert receipt["physical_reads"] == 3 and receipt["logical_reads"] == 3
        assert receipt["llm_calls"] == 1 and receipt["stop_reason"] == "REVIEW_REQUIRED"
        assert "knowledge" not in receipt
        assert list(
            db.scalars(
                select(GeminiAttempt.total_tokens).where(
                    GeminiAttempt.budget_session_id == subject,
                    GeminiAttempt.kind == "GENERATE",
                    GeminiAttempt.status == "SUCCESS",
                )
            )
        ) == [268]
        assert not db.scalars(select(ActionProposal)).all()


def test_overflowed_timeline_does_not_claim_absence_or_recovery(subject, monkeypatch):
    _configure(subject, monkeypatch, delivery=True)
    with get_sessionmaker().begin() as db:
        for i in range(13):
            event = _event("QUERY_ATTEMPTED", f"EGCR-LARGE-TIMELINE-{i}")
            event.session_id = subject
            db.add(event)
    _drive(subject)
    with get_sessionmaker()() as db:
        root = _root(db)
        receipt = root.adaptive_receipt
        assert receipt["knowledge"]["delivery_outcome"] == "UNKNOWN"
        assert not receipt["action_ready"]
        assert not db.scalars(select(ActionProposal)).all()
        contract = InvestigationContract.model_validate(root.adaptive_contract)
        view = load_knowledge(db, root, child_tasks(db, root), contract, g2.ORDER_ID, g2.PAYMENT_ID)
        assert view.facts["get_order_events"].data["coverage"] == "INCOMPLETE"


def test_comparable_physical_conflict_preserves_both_lineages(subject, monkeypatch):
    from app.ai_core.adaptive_tasks import CooperativeRead, append_tasks
    from app.connectors.read_tools import ReadToolRegistry

    _configure(subject, monkeypatch)
    _advance(subject)
    _advance(subject)  # initial order observation
    with get_sessionmaker().begin() as db:
        root = db.get(AgentTask, _root(db).id, with_for_update=True)
        append_tasks(
            db,
            root,
            (
                CooperativeRead(
                    name="corroboration",
                    role="lead",
                    tool="get_order",
                ),
            ),
        )
    original = ReadToolRegistry.execute
    calls = 0

    def inconsistent_connector(self, tool, *args, **kwargs):
        nonlocal calls
        result = original(self, tool, *args, **kwargs)
        if tool == "get_order":
            calls += 1
            result.data = {**result.data, "grand_total": 1200}
        return result

    monkeypatch.setattr(ReadToolRegistry, "execute", inconsistent_connector)
    _drive(subject)
    assert calls == 1
    with get_sessionmaker()() as db:
        root = _root(db)
        receipt = root.adaptive_receipt
        knowledge = receipt["knowledge"]
        refs = knowledge["comparable_conflicts"]["get_order"]
        assert len(set(refs)) == 2
        assert set(
            db.scalars(
                select(SharedReadAttempt.id).where(
                    SharedReadAttempt.id.in_(refs), SharedReadAttempt.state == "COMPLETE"
                )
            )
        ) == set(refs)
        assert not receipt["action_ready"]
        assert receipt["stop_reason"] == "REVIEW_REQUIRED"
        assert not db.scalars(select(ActionProposal)).all()


def test_egcr_reclaims_unapplied_turn_without_model_replay(
    client, subject, gateway_env, monkeypatch
):
    from datetime import timedelta

    from app.ai_core import adaptive_integration
    from app.supervisor.service import recover_stale_supervisor_jobs

    _gateway(client, gateway_env)
    _configure(subject, monkeypatch, delivery=True, mismatch=True)
    for _ in range(3):
        _advance(subject)
    completed_turns = 0

    def handler(request):
        nonlocal completed_turns
        if request.url.path.endswith(":countTokens"):
            return httpx.Response(200, json={"totalTokens": 220})
        completed_turns += 1
        return _model_response(_reply())

    def abort_after_gateway(*args):
        egcr_reasoning.reason(*args)
        raise SystemExit("synthetic worker lease loss after provider settlement")

    with httpx.Client(transport=httpx.MockTransport(handler)) as transport:
        adapter = ManagedGeminiAdapter(gateway_env, transport)
        monkeypatch.setattr(egcr_reasoning, "get_model_adapter", lambda: adapter)
        with monkeypatch.context() as patch:
            patch.setattr(adaptive_integration, "reason_egcr", abort_after_gateway)
            with pytest.raises(SystemExit, match="synthetic worker lease loss"):
                process_next_supervisor_job(session_id=subject, worker_id="egcr-before-restart")
        with get_sessionmaker().begin() as db:
            job = db.scalars(select(SupervisorJob).where(SupervisorJob.status == "RUNNING")).one()
            job_id = job.id
            job.locked_until = datetime.now(UTC) - timedelta(seconds=1)
        with get_sessionmaker()() as db:
            assert recover_stale_supervisor_jobs(db, session_id=subject) == [job_id]
        with get_sessionmaker().begin() as db:
            db.get(SupervisorJob, job_id).next_retry_at = None
        _advance(subject)
    assert completed_turns == 1
    with get_sessionmaker()() as db:
        receipt = _root(db).adaptive_receipt
        assert receipt["stop_reason"] == "DISPATCH_UNKNOWN"
        assert receipt["llm_calls"] == 1
        assert receipt["knowledge"]["requests"] == {}
        assert len(receipt["knowledge"]["facts"]) == 2
