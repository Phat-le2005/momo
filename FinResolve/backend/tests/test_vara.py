"""Actual PostgreSQL workers, G2/G1 ledgers and paired VARA diagnosis."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from app.ai_core import adaptive_integration, egcr_reasoning
from app.ai_core.adaptive_objectives import Objective, ObjectiveRegistry, ObjectiveRule
from app.ai_core.adaptive_obligations import evaluate_payment, payment_capabilities
from app.ai_core.adaptive_tasks import append_tasks
from app.ai_core.egcr_contracts import ResidualQuestion
from app.ai_core.gemini_gateway import ManagedGeminiAdapter
from app.ai_core.reasoning_admission import resource_counts
from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.models import (
    ActionProposal,
    AgentTask,
    Case,
    SimOrder,
    SimPayment,
    SupervisorJob,
)
from app.supervisor.service import process_next_supervisor_job, recover_stale_supervisor_jobs
from tests import test_egcr as eg
from tests import test_g2_shared_reads as g2
from tests.test_adaptive_coordinator_ac01 import _advance, _root
from tests.test_prompt27_agent_console import headers

subject = g2.subject
gateway_env = eg.gateway_env


def _enable(monkeypatch, enabled=True):
    monkeypatch.setattr(get_settings(), "agent_reasoning_admission_enabled", enabled)


def _children(db, root):
    return {
        name: db.get(AgentTask, identifier)
        for name, identifier in root.handoff_json["children"].items()
    }


@pytest.mark.parametrize("vara", [False, True], ids=["egcr", "vara"])
@pytest.mark.parametrize("callback", [False, True], ids=["covered-absent", "present"])
def test_paired_d08_preserves_semantic_output(
    client, subject, gateway_env, monkeypatch, vara, callback
):
    eg._gateway(client, gateway_env)
    eg._configure(subject, monkeypatch, delivery=True, mismatch=True, receipt=callback)
    _enable(monkeypatch, vara)
    monkeypatch.setattr(gateway_env, "gemini_gateway_count_strategy", "PROVIDER_COUNT")
    wire = []

    def handler(request):
        if request.url.path.endswith(":countTokens"):
            wire.append("COUNT")
            return httpx.Response(200, json={"totalTokens": 220})
        wire.append("GENERATE")
        packet = json.loads(json.loads(request.content)["contents"][0]["parts"][0]["text"])
        refs = {x["tool"]: x["ref"] for x in packet["facts"]}
        pair = (
            [refs[k] for k in ("get_order", "get_payment_record")]
            if packet["role"] != "operations_agent"
            else []
        )
        if packet["role"] == "lead":
            payload = eg._reply(
                "REQUEST_HANDOFF",
                hypotheses=[
                    {"code": code, "target": "payment", "refs": pair}
                    for code in ("CALLBACK_RECORDED", "CALLBACK_NOT_RECORDED")
                ],
                requests=[
                    {"capability": "INSPECT_DELIVERY_HISTORY", "target": "order", "refs": pair}
                ],
            )
        elif packet["role"] == "operations_agent":
            event = next(x["value"] for x in packet["facts"] if x["tool"] == "get_order_events")
            recorded = any(x["event_type"] == "WEBHOOK_RECEIVED" for x in event["timeline"])
            ops_refs = [refs["get_order_events"]]
            payload = eg._reply(
                "REQUEST_HANDOFF" if recorded else "COMPLETE",
                findings=[
                    {
                        "code": "CALLBACK_RECEIVED"
                        if recorded
                        else "CALLBACK_ABSENT_IN_COVERED_HISTORY",
                        "refs": ops_refs,
                    }
                ],
                requests=[
                    {
                        "capability": "CHECK_FINANCIAL_CONFLICT",
                        "target": "payment",
                        "refs": ops_refs,
                    }
                ]
                if recorded
                else [],
            )
        else:
            assert packet["role"] == "critic_agent"
            payload = eg._reply(findings=[{"code": "AMOUNT_OR_CURRENCY_CONFLICT", "refs": pair}])
        return eg._model_response(payload)

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        adapter = ManagedGeminiAdapter(gateway_env, http)
        monkeypatch.setattr(egcr_reasoning, "get_model_adapter", lambda: adapter)
        eg._drive(subject)
    with get_sessionmaker()() as db:
        root = _root(db)
        children = _children(db, root)
        receipt = root.adaptive_receipt
        knowledge = receipt["knowledge"]
        counts = resource_counts(db, root, children)
        calls = 0 if vara else 3 if callback else 2
        assert (
            counts["physical_reads"]
            == counts["logical_admissions"]
            == counts["logical_charged"]
            == 3
        )
        assert counts["logical_denials"] == counts["logical_refunded"] == 0
        assert counts["generate_attempts"] == counts["count_tokens_attempts"] == calls
        assert wire == ["COUNT", "GENERATE"] * calls
        assert counts["usage_tokens"] == 268 * calls
        assert set(counts["gateway_statuses"].values()) == ({calls} if calls else set())
        assert root.adaptive_contract["reasoning_strategy"] == ("VARA_V1" if vara else None)
        assert knowledge["finance"]["amount_equal"] is False
        assert knowledge["processing"] == "UNKNOWN"
        assert knowledge["delivery_outcome"] == (
            "RECEIVED" if callback else "ABSENT_IN_COVERED_HISTORY"
        )
        assert len(knowledge["facts"]) == 3
        assert {item["tool"] for item in knowledge["facts"]} == {
            "get_order",
            "get_payment_record",
            "get_order_events",
        }
        hypotheses = knowledge["hypotheses"]
        assert hypotheses["CALLBACK_RECORDED"]["state"] == ("SUPPORTED" if callback else "REFUTED")
        assert hypotheses["CALLBACK_NOT_RECORDED"]["state"] == (
            "REFUTED" if callback else "SUPPORTED"
        )
        findings = knowledge["findings"]
        note = findings["CALLBACK_RECEIVED" if callback else "CALLBACK_ABSENT_IN_COVERED_HISTORY"]
        assert note["refs"] == children["history_check"].evidence_refs
        assert any(
            q["predicate"] == "payment_consistency" and q["state"] == "CONFLICT"
            for q in receipt["obligations"]
        )
        assert not receipt["action_ready"] and receipt["stop_reason"] == "REVIEW_REQUIRED"
        assert not db.scalars(select(ActionProposal)).all()
        if vara:
            assert receipt["resources"] == counts
            assert set(children) == {"order", "payment", "history_check"}
            assert note["method"] == "DETERMINISTIC" and note["rule_id"] == "CALLBACK_COVERAGE"
            finance = findings["AMOUNT_OR_CURRENCY_CONFLICT"]
            assert finance["rule_version"] == 1 and finance["rule_id"] == "FINANCE_CONSISTENCY"
            assert set(finance["refs"]) == set(
                children["order"].evidence_refs + children["payment"].evidence_refs
            )
            assert receipt["resolution"]["action_readiness"] == "BLOCKED_CONFLICT_OR_POLICY"
            reason = next(
                row["resolution"]
                for row in receipt["selection_trace"]
                if row["selected"] == ["history_check"]
            )
            assert reason["reason"] == "KNOWN_TEST_FOR_CALLBACK_QUESTION"
            assert reason["discrimination_score"] == 1
    assert process_next_supervisor_job(session_id=subject) is None


@pytest.mark.parametrize(
    "kind", ["currency", "non-delivery", "overflow", "already-paid", "refund-review"]
)
def test_deterministic_paths_keep_exact_scope_and_coverage(subject, monkeypatch, kind):
    _enable(monkeypatch)
    eg._configure(subject, monkeypatch, delivery=kind in {"currency", "overflow"})
    with get_sessionmaker().begin() as db:
        if kind == "currency":
            db.get(SimPayment, g2.PAYMENT_ID).currency = "USD"
        if kind == "non-delivery":
            db.get(SimPayment, g2.PAYMENT_ID).amount += 271
        if kind == "overflow":
            for count in range(13):
                event = eg._event("QUERY_ATTEMPTED", f"VARA-TIMELINE-{count}")
                event.session_id = subject
                db.add(event)
        if kind == "already-paid":
            order = db.get(SimOrder, g2.ORDER_ID)
            order.status = order.payment_status = "PAID"
        if kind == "refund-review":
            db.get(Case, "CASE-G2").type = "REFUND_REQUEST"
    eg._drive(subject)
    with get_sessionmaker()() as db:
        root = _root(db)
        proof = root.adaptive_receipt
        knowledge = proof["knowledge"]
        assert (
            proof["resources"]["generate_attempts"]
            == proof["resources"]["count_tokens_attempts"]
            == 0
        )
        assert not db.scalars(select(ActionProposal)).all()
        assert (
            proof["physical_reads"]
            == {
                "currency": 3,
                "non-delivery": 2,
                "overflow": 4,
                "already-paid": 2,
                "refund-review": 3,
            }[kind]
        )
        if kind == "currency":
            assert knowledge["finance"]["currency_equal"] is False
            assert knowledge["delivery_outcome"] == "ABSENT_IN_COVERED_HISTORY"
        if kind == "non-delivery":
            assert "history_check" not in root.handoff_json["children"]
        if kind == "overflow":
            assert knowledge["delivery_outcome"] == "UNKNOWN"
            assert "CALLBACK_ABSENT_IN_COVERED_HISTORY" not in knowledge["findings"]
            assert all(h["state"] == "OPEN" for h in knowledge["hypotheses"].values())
        if kind == "already-paid":
            assert proof["stop_reason"] == "NO_ACTION"
        if kind == "refund-review":
            assert proof["stop_reason"] == "REVIEW_REQUIRED"


@pytest.mark.parametrize("delivery,refund_race", [(False, False), (True, False), (False, True)])
def test_vara_preserves_independent_recovery(
    client, active_session, subject, monkeypatch, delivery, refund_race
):
    _enable(monkeypatch)
    eg.test_egcr_zero_model_skill_and_projection_authority(
        client, active_session, subject, monkeypatch, delivery, refund_race
    )


def _register_residual(monkeypatch):
    extension = Objective(
        code="SYNTHETIC_DIAGNOSTIC_PRIORITY",
        version=1,
        detector="D01",
        kind="DIAGNOSTIC_PRIORITY",
        severity="HIGH",
        recovery_skill=None,
        evaluator=evaluate_payment,
        capabilities=payment_capabilities(),
        residual_question=ResidualQuestion("prioritize_followup"),
    )
    registry = ObjectiveRegistry((ObjectiveRule(extension, lambda _case, _targets: True),))
    monkeypatch.setattr(adaptive_integration, "DEFAULT_OBJECTIVES", registry)


@pytest.mark.parametrize(
    "outcome",
    [
        "delivery",
        "refund",
        "no-progress",
        "invalid",
        "suppressed",
        "gateway-off",
        "no-read-budget",
        "cancelled",
        "stale",
        "lost-lease",
    ],
)
def test_vara_residual_admission_through_worker(client, subject, gateway_env, monkeypatch, outcome):
    _register_residual(monkeypatch)
    eg._gateway(client, gateway_env)
    eg._configure(subject, monkeypatch, delivery=True, mismatch=True, receipt=True)
    _enable(monkeypatch)
    if outcome == "gateway-off":
        monkeypatch.setattr(gateway_env, "gemini_gateway_enabled", False)
    if outcome == "no-read-budget":
        monkeypatch.setattr(gateway_env, "agent_max_total_read_tools", 2)
    for _ in range(3):
        _advance(subject)
    with get_sessionmaker().begin() as db:
        root = db.get(AgentTask, _root(db).id, with_for_update=True)
        if outcome not in {"gateway-off", "no-read-budget"}:
            lead = _children(db, root)["prioritize_followup"]
            assert lead.adaptive_contract["node"]["admission_id"]
            assert (
                root.adaptive_receipt["resolution"]["reason"]
                == "UNRANKED_AUTHORIZED_DIAGNOSTIC_CHOICE"
            )
        if outcome == "suppressed":
            # The serialized normal path cannot create this interleaving by itself.
            # Put an already-authorized sibling on the real queue ahead of the reason job.
            read = egcr_reasoning.diagnostic_capability("INSPECT_DELIVERY_HISTORY").task
            append_tasks(db, root, (read,))
            history = _children(db, root)["history_check"]
            db.get(SupervisorJob, history.adaptive_contract["job_id"]).priority = 1
            db.get(SupervisorJob, lead.adaptive_contract["job_id"]).priority = 999
    generated = 0

    def handler(request):
        nonlocal generated
        if request.url.path.endswith(":countTokens"):
            return httpx.Response(200, json={"totalTokens": 220})
        generated += 1
        body = json.loads(request.content)
        packet = json.loads(body["contents"][0]["parts"][0]["text"])
        assert packet["question"] == "prioritize_followup"
        assert packet["contribution"] == "SELECT_ONE_DIAGNOSTIC_TEST"
        assert {x["capability"] for x in packet["offers"]} == {
            "INSPECT_DELIVERY_HISTORY",
            "INSPECT_REFUND_EXPOSURE",
        }
        if outcome == "cancelled":
            with get_sessionmaker().begin() as db:
                job = db.scalars(
                    select(SupervisorJob).where(SupervisorJob.status == "RUNNING")
                ).one()
                job.cancel_requested_at = datetime.now(UTC)
        if outcome == "stale":
            with get_sessionmaker().begin() as db:
                event = eg._event("QUERY_ATTEMPTED", "VARA-AFTER-ADMISSION")
                event.session_id = subject
                db.add(event)
        if outcome in {"no-progress", "lost-lease"}:
            return eg._model_response(eg._reply())
        capability = {"refund": "INSPECT_REFUND_EXPOSURE", "invalid": "INTERPRET_DELIVERY"}.get(
            outcome, "INSPECT_DELIVERY_HISTORY"
        )
        target = "payment" if outcome == "refund" else "order"
        refs = [item["ref"] for item in packet["facts"]]
        return eg._model_response(
            eg._reply(
                "REQUEST_HANDOFF",
                requests=[
                    {
                        "capability": capability,
                        "target": target,
                        "refs": refs,
                    }
                ],
            )
        )

    def lose_lease(*args):
        egcr_reasoning.reason(*args)
        raise SystemExit("synthetic settled turn interrupted")

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        adapter = ManagedGeminiAdapter(gateway_env, http)
        monkeypatch.setattr(egcr_reasoning, "get_model_adapter", lambda: adapter)
        if outcome == "lost-lease":
            with monkeypatch.context() as patch:
                patch.setattr(adaptive_integration, "reason_egcr", lose_lease)
                with pytest.raises(SystemExit, match="synthetic settled"):
                    process_next_supervisor_job(session_id=subject)
            with get_sessionmaker().begin() as db:
                job = db.scalars(
                    select(SupervisorJob).where(SupervisorJob.status == "RUNNING")
                ).one()
                job_id = job.id
                job.locked_until = datetime.now(UTC) - timedelta(seconds=1)
            with get_sessionmaker()() as db:
                assert recover_stale_supervisor_jobs(db, session_id=subject) == [job_id]
            with get_sessionmaker().begin() as db:
                db.get(SupervisorJob, job_id).next_retry_at = None
        eg._drive(subject, cancelled=outcome == "cancelled")
    with get_sessionmaker()() as db:
        root = _root(db)
        children = _children(db, root)
        receipt = root.adaptive_receipt
        assert not db.scalars(select(ActionProposal)).all()
        assert (
            receipt["resources"]["generate_attempts"]
            == generated
            == int(outcome not in {"suppressed", "gateway-off", "no-read-budget"})
        )
        assert receipt["resources"]["physical_reads"] == (
            3 if outcome in {"delivery", "refund", "suppressed"} else 2
        )
        if outcome == "delivery":
            assert (
                receipt["knowledge"]["findings"]["CALLBACK_RECEIVED"]["refs"]
                == children["history_check"].evidence_refs
            )
            assert receipt["knowledge"]["requests"]["INSPECT_DELIVERY_HISTORY"]["author"] == "lead"
        if outcome == "refund":
            assert receipt["knowledge"]["refund_exposure"]["state"] == "EMPTY"
            assert (
                receipt["knowledge"]["refund_exposure"]["refs"]
                == children["exposure_check"].evidence_refs
            )
        if outcome == "suppressed":
            assert receipt["reasoning_suppressed_tasks"] == 1
            assert receipt["resources"]["count_tokens_attempts"] == 0
        if outcome == "lost-lease":
            assert receipt["stop_reason"] == "DISPATCH_UNKNOWN"
        if outcome == "no-read-budget":
            assert receipt["resolution"]["reason"] == "NO_G2_CAPACITY_FOR_FOLLOWUP"
        if outcome == "no-progress":
            assert children["prioritize_followup"].adaptive_receipt["stop_reason"] == "NO_PROGRESS"
        if outcome == "invalid":
            assert (
                children["prioritize_followup"].adaptive_receipt["stop_reason"]
                == "EGCR_DELTA_REJECTED"
            )
        if outcome in {"cancelled", "stale"}:
            assert receipt["stop_reason"] == (
                "CANCELLED" if outcome == "cancelled" else "SUPERSEDED"
            )
            assert receipt["knowledge"]["validity"] == "STALE"
        if outcome in {"no-progress", "invalid", "lost-lease", "cancelled", "stale", "gateway-off"}:
            assert not receipt["knowledge"]["requests"]
    assert process_next_supervisor_job(session_id=subject) is None


def test_vara_off_holds_pinned_root(client, active_session, subject, monkeypatch):
    _enable(monkeypatch)
    eg._configure(subject, monkeypatch)
    _advance(subject)
    _enable(monkeypatch, False)
    reply = client.post("/api/v1/incidents/INC-G2/taskforce", headers=headers(active_session))
    assert reply.status_code == 200 and reply.headers["X-Incident-Route"] == "HOLD"
    eg._drive(subject)
    with get_sessionmaker()() as db:
        root = _root(db)
        assert root.adaptive_contract["reasoning_strategy"] == "VARA_V1"
        assert root.adaptive_receipt["stop_reason"] == "VARA_DISABLED_HOLD"
        assert root.adaptive_receipt["resources"]["physical_reads"] == 0


@pytest.mark.parametrize("cap", [3, 1])
def test_vara_parallel_workers_share_ledger(subject, monkeypatch, cap):
    _enable(monkeypatch)
    monkeypatch.setenv("AGENT_REASONING_ADMISSION_ENABLED", "true")
    eg.test_egcr_parallel_receipts_share_cap_and_append_once(subject, monkeypatch, cap)
    with get_sessionmaker()() as db:
        root = _root(db)
        counts = root.adaptive_receipt["resources"]
        assert (
            counts["physical_reads"]
            == counts["logical_admissions"]
            == counts["logical_charged"]
            == cap
        )
        assert counts["logical_denials"] == int(cap == 1)


def test_enabling_vara_keeps_existing_egcr_generation(subject, monkeypatch):
    eg._configure(subject, monkeypatch)
    _advance(subject)
    _enable(monkeypatch)
    eg._drive(subject)
    with get_sessionmaker()() as db:
        root = _root(db)
        assert root.adaptive_contract["reasoning_strategy"] is None
        assert root.adaptive_receipt["stop_reason"] == "WAITING_APPROVAL"
        assert len(list(db.scalars(select(ActionProposal)))) == 1


def test_material_continuation_keeps_same_incident_budget(subject, monkeypatch):
    from app.models import SharedReadConsumer

    _enable(monkeypatch)
    monkeypatch.setattr(get_settings(), "agent_max_total_read_tools", 6)
    eg._configure(subject, monkeypatch, delivery=True)
    eg._drive(subject)
    with get_sessionmaker().begin() as db:
        first = _root(db)
        assert first.adaptive_receipt["stop_reason"] == "WAITING_EVIDENCE"
        assert first.adaptive_receipt["resources"]["physical_reads"] == 4
        event = eg._event()
        event.session_id = subject
        db.add(event)
    # Idle Supervisor poll records the authorized material-change continuation.
    assert process_next_supervisor_job(session_id=subject) is None
    eg._drive(subject)
    assert process_next_supervisor_job(session_id=subject) is None
    with get_sessionmaker()() as db:
        roots = list(db.scalars(select(AgentTask).where(AgentTask.role == "COORDINATOR")))
        assert len(roots) == 2
        assert {task.adaptive_receipt["stop_reason"] for task in roots} == {
            "WAITING_EVIDENCE",
            "BUDGET_EXHAUSTED",
        }
        history = list(
            db.scalars(select(SharedReadConsumer).where(SharedReadConsumer.case_id == "CASE-G2"))
        )
        assert len({row.subject_key for row in history}) == 1
        assert sum(row.use_kind == "PHYSICAL" for row in history) == 6
        assert not db.scalars(select(ActionProposal)).all()


def test_vara_comparable_conflict_cannot_be_resolved_by_model(subject, monkeypatch):
    _enable(monkeypatch)
    eg.test_comparable_physical_conflict_preserves_both_lineages(subject, monkeypatch)
    with get_sessionmaker()() as db:
        root = _root(db)
        assert root.adaptive_receipt["resources"]["generate_attempts"] == 0
        assert root.adaptive_receipt["resolution"]["reason"] == "COMPARABLE_OBSERVATIONS_CONFLICT"
