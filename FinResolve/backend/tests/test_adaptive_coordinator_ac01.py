"""AC-01 proofs through the real Incident API, Supervisor queue and PostgreSQL."""

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.models import (
    ActionExecution,
    ActionProposal,
    AgentTask,
    Case,
    Evidence,
    Incident,
    IncidentCase,
    SimOrder,
    SimPayment,
    SupervisorJob,
    Verification,
)
from app.supervisor.service import (
    enqueue_case_investigation_job,
    enqueue_incident_correlation_job,
    process_next_supervisor_job,
)
from tests import test_g2_shared_reads as g2
from tests import test_gemini_gateway as gf
from tests.test_g0_characterization import gemini_fixture
from tests.test_prompt27_agent_console import headers

subject = g2.subject
gateway_env = gf.gateway_env


def _setup(session_id, monkeypatch, *, multi=False):
    monkeypatch.setattr(get_settings(), "adaptive_coordinator_enabled", True)
    with get_sessionmaker().begin() as db:
        for case_id in ("CASE-G2", "CASE-G2-OPS"):
            if case_id == "CASE-G2-OPS" and not multi:
                db.delete(db.get(IncidentCase, f"link-{case_id}"))
                continue
            db.get(Case, case_id).type = "PAYMENT_DISPUTE"
            db.get(IncidentCase, f"link-{case_id}").causal_factors_json = {
                "order_id": g2.ORDER_ID,
                "payment_id": g2.PAYMENT_ID,
            }


def _advance(session_id):
    result = process_next_supervisor_job(session_id=session_id)
    assert result and result["status"] == "COMPLETED", result
    return result


def _root(db):
    return db.scalars(select(AgentTask).where(AgentTask.role == "COORDINATOR")).one()


@pytest.mark.parametrize("refund_race", [False, True])
def test_receipts_append_new_capability_and_verified_recovery(
    client,
    active_session,
    subject,
    monkeypatch,
    refund_race,
):
    _setup(subject, monkeypatch)
    auth = headers(active_session)
    route = client.post("/api/v1/incidents/INC-G2/taskforce", headers=auth)
    assert route.status_code == 202 and route.headers["X-Incident-Route"] == "ADAPTIVE"
    assert route.json() == []
    _advance(subject)
    with get_sessionmaker()() as db:
        root = _root(db)
        assert set(root.handoff_json["children"]) == {"order", "payment"}
        assert not root.adaptive_receipt["action_ready"]
    _advance(subject)
    with get_sessionmaker()() as db:
        root = _root(db)
        assert set(root.handoff_json["children"]) == {"order", "payment"}
        assert not db.scalars(select(ActionProposal)).all()
    _advance(subject)
    with get_sessionmaker()() as db:
        root = _root(db)
        assert set(root.handoff_json["children"]) == {"order", "payment", "exposure"}
        assert root.adaptive_receipt["selection_trace"][-1]["selected"] == ["exposure"]
    _advance(subject)
    with get_sessionmaker()() as db:
        root = _root(db)
        assert root.adaptive_receipt["action_ready"]
        assert root.adaptive_receipt["stop_reason"] == "WAITING_APPROVAL"
        proposal_id = db.scalars(select(ActionProposal)).one().id
        assert root.adaptive_receipt["proposal_id"] == proposal_id
        assert db.get(SimOrder, g2.ORDER_ID).status == "PENDING"
        assert not db.scalars(select(Verification)).all()
    approval = client.post(
        f"/api/v1/actions/{proposal_id}/simulate-demo-approval",
        headers=auth,
        json={"reason": "AC-01 synthetic approval"},
    )
    assert approval.status_code == 200, approval.text
    if refund_race:
        from app.models import SimRefund

        with get_sessionmaker().begin() as db:
            db.add(
                SimRefund(
                    id="AC01-RACE",
                    session_id=subject,
                    order_id=g2.ORDER_ID,
                    payment_id=g2.PAYMENT_ID,
                    status="UNKNOWN",
                    amount=100,
                    requested_amount=100,
                    reason="Synthetic concurrent refund",
                )
            )
    execution = process_next_supervisor_job(session_id=subject)
    assert execution and execution["status"] == ("FAILED" if refund_race else "COMPLETED")
    if refund_race:
        assert "RECOVERY_SKILL_PRECONDITION_CHANGED" in execution["error"]
    with get_sessionmaker()() as db:
        if refund_race:
            assert db.get(SimOrder, g2.ORDER_ID).status == "PENDING"
            assert _root(db).adaptive_receipt["stop_reason"] == "RECOVERY_REVIEW_REQUIRED"
            assert not db.scalars(select(Verification)).all()
            return
        assert _root(db).adaptive_receipt["stop_reason"] == "VERIFIED_RECOVERY"
        assert db.scalars(select(Verification)).one().verdict == "PASSED"
        assert db.get(SimOrder, g2.ORDER_ID).status == "PAID"
        assert db.get(Case, "CASE-G2-OPS").state == "NEW"
        assert len(list(db.scalars(select(ActionProposal)))) == 1


def test_correlation_owns_two_cases_and_api_cannot_fall_back(
    client,
    active_session,
    subject,
    monkeypatch,
):
    _setup(subject, monkeypatch, multi=True)
    with get_sessionmaker().begin() as db:
        at = datetime.now(UTC)
        for cid in ("CASE-G2", "CASE-G2-OPS"):
            db.delete(db.get(IncidentCase, f"link-{cid}"))
            db.add(
                Evidence(
                    id=f"EVIDENCE-{cid}",
                    case_id=cid,
                    session_id=subject,
                    kind="OBSERVED_FACT",
                    source="ORDER_EVENT_LOG_DB",
                    source_ref=g2.ORDER_ID,
                    payload_json={
                        "order_id": g2.ORDER_ID,
                        "payment_id": g2.PAYMENT_ID,
                        "provider": "LOCAL_MOCK",
                        "worker_id": "synthetic-sync-worker",
                        "batch_id": "synthetic-ac01",
                        "error_code": "ERR_DROPPED_WEBHOOK_SYNC",
                        "event_timestamp": at.isoformat(),
                        "payment_status": "SUCCESS",
                        "order_status": "PENDING",
                        "amount": 1000,
                        "currency": "VND",
                    },
                )
            )
        enqueue_incident_correlation_job(db, session_id=subject, representative_case_id="CASE-G2")
    _advance(subject)
    with get_sessionmaker()() as db:
        owned = db.scalars(select(Incident).where(Incident.routing_owner == "ADAPTIVE")).one()
        incident_id = owned.id
        assert len(owned.incident_cases) == 2
        jobs = list(db.scalars(select(SupervisorJob).where(SupervisorJob.status == "QUEUED")))
        assert {job.target_case_id for job in jobs} == {"CASE-G2", "CASE-G2-OPS"}
        assert not db.scalars(select(AgentTask)).all()

    auth = headers(active_session)
    assert client.post("/api/v1/incidents/correlate", headers=auth).status_code == 200
    repeated = client.post(f"/api/v1/incidents/{incident_id}/taskforce", headers=auth)
    assert repeated.status_code == 202 and repeated.json() == []
    with get_sessionmaker()() as db:
        assert (
            len(list(db.scalars(select(SupervisorJob).where(SupervisorJob.status == "QUEUED"))))
            == 2
        )
    monkeypatch.setattr(get_settings(), "adaptive_coordinator_enabled", False)
    held = client.post(f"/api/v1/incidents/{incident_id}/taskforce", headers=auth)
    assert held.status_code == 200 and held.headers["X-Incident-Route"] == "HOLD"
    _advance(subject)
    with get_sessionmaker()() as db:
        assert not db.scalars(select(AgentTask)).all()


def test_refund_and_conflict_are_review_only(subject, monkeypatch):
    _setup(subject, monkeypatch)
    with get_sessionmaker().begin() as db:
        db.get(Case, "CASE-G2").type = "REFUND_REQUEST"
        db.get(SimPayment, g2.PAYMENT_ID).amount += 100
        enqueue_case_investigation_job(db, session_id=subject, case_id="CASE-G2")
    for _ in range(4):
        _advance(subject)
    with get_sessionmaker()() as db:
        root = _root(db)
        assert root.adaptive_receipt["stop_reason"] == "REVIEW_REQUIRED"
        assert not root.adaptive_receipt["action_ready"]
        assert not db.scalars(select(ActionProposal)).all()


@pytest.mark.parametrize("conflict", [False, True])
def test_obligation_selects_managed_handoff_or_critic(
    client, subject, gateway_env, monkeypatch, conflict
):
    from app.ai_core import adaptive_integration
    from app.ai_core.gemini_gateway import ManagedGeminiAdapter

    _setup(subject, monkeypatch)
    monkeypatch.setattr(gateway_env, "agent_specialist_b1_enabled", True)
    account = gf.add(client, gf.PROJECT, gf.KEY_A, [gf.FAST])
    assert gf.quota(client, gf.PROJECT, gf.FAST).is_success
    assert gf.enable(client, account).is_success
    with get_sessionmaker().begin() as db:
        link = db.get(IncidentCase, "link-CASE-G2")
        link.causal_factors_json = {
            **link.causal_factors_json,
            "error_code": "ERR_DROPPED_WEBHOOK_SYNC",
        }
        if conflict:
            db.get(SimPayment, g2.PAYMENT_ID).amount += 100
        enqueue_case_investigation_job(db, session_id=subject, case_id="CASE-G2")

    roles = []

    def model(request):
        if request.url.path.endswith(":countTokens"):
            return httpx.Response(200, json={"totalTokens": 90})
        assert request.url.path.endswith(":generateContent")
        for text in (g2.ORDER_ID, g2.PAYMENT_ID, subject):
            assert text.encode() not in request.content
        context = json.loads(json.loads(request.content)["contents"][0]["parts"][0]["text"])
        roles.append(context["role"])
        assert context["obligation_context"]
        if context["role"] == "lead":
            decision = {
                "action_kind": "PARALLEL_READ_TOOLS",
                "read_tasks": [
                    {
                        "task_id": "payment",
                        "tool_name": "get_payment_record",
                        "args": {"payment_id": "payment"},
                    },
                    {
                        "task_id": "order",
                        "tool_name": "get_order",
                        "arg_refs": {
                            "order_id": {"from_task_id": "payment", "output_field": "order_id"}
                        },
                    },
                ],
            }
        else:
            decision = {"action_kind": "READ_TOOL", "tool_calls": context["offered_tool_calls"][:1]}
        return gemini_fixture(
            json.dumps(decision),
            usage={
                "promptTokenCount": 90,
                "candidatesTokenCount": 10,
                "totalTokenCount": 100,
            },
        )

    with httpx.Client(transport=httpx.MockTransport(model)) as http:
        adapter = ManagedGeminiAdapter(gateway_env, http)
        monkeypatch.setattr(adaptive_integration, "get_model_adapter", lambda: adapter)
        for _ in range(10):
            job = process_next_supervisor_job(session_id=subject)
            if job is None:
                break
            assert job["status"] == "COMPLETED", job
    assert roles == (["critic_agent"] if conflict else ["lead", "finance_agent"])
    with get_sessionmaker()() as db:
        root = _root(db)
        assert not db.scalars(select(ActionProposal)).all()
        assert root.adaptive_receipt["stop_reason"] == (
            "REVIEW_REQUIRED" if conflict else "WAITING_EVIDENCE"
        )
        chosen = [entry["selected"] for entry in root.adaptive_receipt["selection_trace"]]
        if not conflict:
            assert ["lead_gap"] in chosen and ["specialist_delivery"] in chosen
        else:
            assert ["review_conflict"] in chosen and ["lead_gap"] not in chosen


def test_owned_case_manual_api_returns_real_queue_status(
    client, active_session, subject, monkeypatch
):
    _setup(subject, monkeypatch)
    resp = client.post(
        "/api/v1/cases/CASE-G2/investigate", headers=headers(active_session), json={}
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["details"]["route"] == "ADAPTIVE"
    with get_sessionmaker()() as db:
        assert db.scalars(select(SupervisorJob)).one().status == "QUEUED"
        assert not db.scalars(select(AgentTask)).all()


def test_new_obligation_registration_uses_actual_worker(subject, monkeypatch):
    from app.ai_core import adaptive_integration
    from app.ai_core.adaptive_objectives import Objective, ObjectiveRegistry, ObjectiveRule
    from app.ai_core.adaptive_obligations import Capability, Evaluation
    from app.ai_core.adaptive_tasks import CooperativeRead
    from app.ai_core.context_packet import DecisionObligation
    from app.ai_core.shadow_safety import ShadowRead

    _setup(subject, monkeypatch)

    def evaluate(facts):
        fact = facts.get(ShadowRead.ORDER)
        obligation = DecisionObligation(
            "identity_only",
            "SATISFIED" if fact else "MISSING",
            (fact.shared_attempt_id,) if fact and fact.shared_attempt_id else (),
            required_for="DIAGNOSIS",
        )
        return Evaluation(
            (obligation,),
            "NO_ACTION" if fact else "WAITING_EVIDENCE",
            diagnosis_ready=fact is not None,
        )

    registration = Objective(
        "AC01_TEST",
        1,
        "D01",
        "IDENTITY_REVIEW",
        "LOW",
        recovery_skill=None,
        evaluator=evaluate,
        capabilities=(
            Capability(
                "identity_lookup",
                "identity_only",
                CooperativeRead(name="identity_lookup", role="lead", tool="get_order"),
            ),
        ),
    )
    monkeypatch.setattr(
        adaptive_integration,
        "DEFAULT_OBJECTIVES",
        ObjectiveRegistry(
            (ObjectiveRule(registration, lambda case, _: case.type == "PAYMENT_DISPUTE"),)
        ),
    )
    with get_sessionmaker().begin() as db:
        enqueue_case_investigation_job(db, session_id=subject, case_id="CASE-G2")
    _advance(subject)
    _advance(subject)
    with get_sessionmaker()() as db:
        root = _root(db)
        assert root.adaptive_receipt["stop_reason"] == "NO_ACTION"
        assert set(root.handoff_json["children"]) == {"identity_lookup"}
        assert not db.scalars(select(ActionProposal)).all()


def test_competing_incident_routes_only_enqueue_once(subject, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app.incidents.adaptive_routing import incident_route

    _setup(subject, monkeypatch)
    barrier = Barrier(2, timeout=10)

    def race():
        with get_sessionmaker().begin() as db:
            barrier.wait()
            return incident_route(db, "INC-G2", subject)

    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(race)
        second = workers.submit(race)
        left, right = first.result(timeout=15), second.result(timeout=15)
    assert left.owner == right.owner == "ADAPTIVE"
    assert left.jobs == right.jobs and len(left.jobs) == 1
    with get_sessionmaker()() as db:
        assert db.scalars(select(SupervisorJob)).one().status == "QUEUED"


def test_parallel_receipts_append_one_new_frontier(subject, monkeypatch):
    import multiprocessing

    from tests.test_adaptive_base import _parallel_read_worker

    _setup(subject, monkeypatch)
    monkeypatch.setenv("ADAPTIVE_COORDINATOR_ENABLED", "true")
    monkeypatch.setenv("AGENT_SPECIALIST_B1_ENABLED", "true")
    with get_sessionmaker().begin() as db:
        enqueue_case_investigation_job(db, session_id=subject, case_id="CASE-G2")
    _advance(subject)
    spawn = multiprocessing.get_context("spawn")
    barrier, results = spawn.Barrier(2), spawn.Queue()
    workers = [
        spawn.Process(
            target=_parallel_read_worker, args=(subject, f"ac01-{i}", barrier, results, False)
        )
        for i in range(2)
    ]
    try:
        for worker in workers:
            worker.start()
        jobs = [results.get(timeout=35) for _ in workers]
        assert all(job and job["status"] == "COMPLETED" for job in jobs), jobs
        assert len({job["job_id"] for job in jobs}) == 2
        for worker in workers:
            worker.join(timeout=5)
            assert worker.exitcode == 0
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
                worker.join(timeout=5)
        results.close()
        results.join_thread()
    with get_sessionmaker()() as db:
        root = _root(db)
        assert set(root.handoff_json["children"]) == {"order", "payment", "exposure"}
        queued = list(db.scalars(select(SupervisorJob).where(SupervisorJob.status == "QUEUED")))
        assert len(queued) == 1 and queued[0].job_type == "ADAPTIVE_TASK"
    _advance(subject)
    with get_sessionmaker()() as db:
        receipt = _root(db).adaptive_receipt
        assert receipt["stop_reason"] == "WAITING_APPROVAL"
        assert receipt["physical_reads"] == 3 and receipt["llm_calls"] == 0


@pytest.mark.parametrize(
    "read_slots",
    [
        pytest.param(slots, id=f"{mode}-{trial + 1}")
        for trial in range(int(os.getenv("FINRESOLVE_AC01_BENCHMARK_REPEATS", "1")))
        for slots, mode in ((1, "sequential"), (2, "parallel"))
    ],
)
def test_read_frontier_preserves_verified_recovery(
    client, active_session, subject, monkeypatch, record_property, read_slots
):
    _setup(subject, monkeypatch)
    monkeypatch.setattr(get_settings(), "adaptive_parallel_read_slots", read_slots)
    auth = headers(active_session)
    with ThreadPoolExecutor(max_workers=2) as workers:
        started = time.perf_counter()
        accepted = client.post("/api/v1/incidents/INC-G2/taskforce", headers=auth)
        assert accepted.status_code == 202 and accepted.headers["X-Incident-Route"] == "ADAPTIVE"
        _advance(subject)
        with get_sessionmaker()() as db:
            first_frontier = set(_root(db).handoff_json["children"])
        expected_frontier = {"order"} if read_slots == 1 else {"order", "payment"}
        assert first_frontier == expected_frontier
        if read_slots == 2:
            futures = [workers.submit(_advance, subject) for _ in range(2)]
            assert len({future.result(timeout=15)["job_id"] for future in futures}) == 2
        else:
            _advance(subject)
            _advance(subject)
        _advance(subject)
        with get_sessionmaker()() as db:
            waiting = _root(db).adaptive_receipt
            assert waiting["stop_reason"] == "WAITING_APPROVAL"
            assert not db.scalars(select(ActionExecution)).all()
            assert db.get(SimOrder, g2.ORDER_ID).status == "PENDING"
        approved = client.post(
            f"/api/v1/actions/{waiting['proposal_id']}/simulate-demo-approval",
            headers=auth,
            json={"reason": "Synthetic benchmark fixture approval"},
        )
        assert approved.status_code == 200
        _advance(subject)
        with get_sessionmaker()() as db:
            receipt = _root(db).adaptive_receipt
            verdict = db.scalars(select(Verification)).one().verdict
            executions = len(list(db.scalars(select(ActionExecution))))
            assert db.get(SimOrder, g2.ORDER_ID).status == "PAID"
        elapsed_ms = (time.perf_counter() - started) * 1000
    assert receipt["stop_reason"] == "VERIFIED_RECOVERY"
    assert waiting["physical_reads"] == 3 and waiting["llm_calls"] == 0
    assert verdict == "PASSED" and executions == 1
    record_property("wall_ms", elapsed_ms)
    record_property("physical_reads", waiting["physical_reads"])
    record_property("llm_calls", waiting["llm_calls"])


def test_material_change_resumes_once_with_existing_budget(subject, monkeypatch):
    _setup(subject, monkeypatch)
    with get_sessionmaker().begin() as db:
        db.get(SimPayment, g2.PAYMENT_ID).status = "PENDING"
        enqueue_case_investigation_job(db, session_id=subject, case_id="CASE-G2")
    for _ in range(3):
        _advance(subject)
    with get_sessionmaker()() as db:
        root = _root(db)
        assert root.adaptive_receipt["stop_reason"] == "WAITING_EVIDENCE"
        assert root.adaptive_receipt["physical_reads"] == 2
    assert process_next_supervisor_job(session_id=subject) is None
    with get_sessionmaker().begin() as db:
        db.get(SimPayment, g2.PAYMENT_ID).status = "SUCCESS"
    assert process_next_supervisor_job(session_id=subject) is None
    for _ in range(4):
        _advance(subject)
    assert process_next_supervisor_job(session_id=subject) is None
    with get_sessionmaker()() as db:
        roots = list(db.scalars(select(AgentTask).where(AgentTask.role == "COORDINATOR")))
        assert sorted(r.adaptive_receipt["stop_reason"] for r in roots) == [
            "WAITING_APPROVAL",
            "WAITING_EVIDENCE",
        ]
        assert sum(r.adaptive_receipt["physical_reads"] for r in roots) == 5
        assert len(list(db.scalars(select(ActionProposal)))) == 1


def test_recorrelation_unlink_keeps_case_in_adaptive_ownership(subject, monkeypatch):
    from app.incidents.adaptive_routing import case_incident_route, incident_route

    _setup(subject, monkeypatch)
    with get_sessionmaker().begin() as db:
        enqueue_case_investigation_job(db, session_id=subject, case_id="CASE-G2")
    _advance(subject)
    with get_sessionmaker().begin() as db:
        db.delete(db.get(IncidentCase, "link-CASE-G2"))
    with get_sessionmaker().begin() as db:
        assert case_incident_route(db, "CASE-G2", subject).owner == "HOLD"
        db.add(
            Incident(
                id="INC-AC01-NEW",
                session_id=subject,
                title="Re-correlated",
                hypothesis="Synthetic re-correlation",
                correlation_key="ac01",
                correlation_trace="synthetic association",
            )
        )
        db.flush()
        db.add(
            IncidentCase(
                id="LINK-AC01-FOLLOWUP",
                incident_id="INC-AC01-NEW",
                case_id="CASE-G2",
                session_id=subject,
                link_reason="Re-correlated",
                causal_factors_json={"order_id": g2.ORDER_ID, "payment_id": g2.PAYMENT_ID},
            )
        )
        db.flush()
        assert incident_route(db, "INC-AC01-NEW", subject).owner == "HOLD"
        assert case_incident_route(db, "CASE-G2", subject).owner == "HOLD"
