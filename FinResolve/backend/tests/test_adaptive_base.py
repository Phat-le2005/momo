"""G7 product path proofs using PostgreSQL and explicit synthetic routing."""

import json
from dataclasses import replace

import httpx
import pytest
from sqlalchemy import select

from app.ai_core import adaptive_integration
from app.ai_core.adaptive_objectives import Objective, ObjectiveRegistry, ObjectiveRule
from app.ai_core.agents.budget import DeadlineController
from app.ai_core.agents.registry import build_default_agent_registry
from app.ai_core.agents.runtime import ModelAgentPlannerAdapter
from app.ai_core.shadow_safety import ShadowAccess, ShadowRead, ShadowRole
from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.models import AgentTask, Case
from app.policy.recovery_skills import LOCAL_ORDER_SYNC, RecoverySkillRegistry
from app.supervisor.service import process_next_supervisor_job
from tests import test_g2_shared_reads as g2
from tests import test_gemini_gateway as gateway_fixtures
from tests.test_adaptive_integration import enqueue, finish
from tests.test_g0_characterization import adapter_for, gemini_fixture
from tests.test_shadow_safety import claim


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
gateway_env = gateway_fixtures.gateway_env


def test_objective_extension_persists_worker_receipt(subject, monkeypatch):
    monkeypatch.setattr(get_settings(), "adaptive_coordinator_enabled", True)
    registry = ObjectiveRegistry(
        (
            ObjectiveRule(
                Objective("SYNTHETIC_LEDGER_CHECK", 2, "D01", "PAYMENT_SYNC_MISMATCH", "HIGH"),
                lambda case, _: case.type == "PAYMENT_DISPUTE",
            ),
        )
    )
    investigate = adaptive_integration.investigate
    monkeypatch.setattr(
        adaptive_integration, "investigate", lambda *args: investigate(*args, objectives=registry)
    )
    enqueue(subject)
    assert process_next_supervisor_job(session_id=subject, force_when_paused=True)
    event = finish(subject)
    with get_sessionmaker()() as db:
        task = db.scalars(select(AgentTask).where(AgentTask.adaptive_contract.is_not(None))).one()
        assert task.state == "BLOCKED"
        assert task.adaptive_contract["objective_code"] == "SYNTHETIC_LEDGER_CHECK"
        assert task.adaptive_contract["objective_revision"] == 2
        assert task.adaptive_receipt["run_id"] == event.payload_json["run_id"]
        assert task.adaptive_receipt["proposal_id"] == event.payload_json["proposal_id"]
        assert task.evidence_refs


def test_same_material_checkpoint_does_not_repeat_reads(subject, monkeypatch):
    monkeypatch.setattr(get_settings(), "adaptive_coordinator_enabled", True)
    with claim(subject), get_sessionmaker()() as db:
        db.get(Case, "CASE-G2").type = "REFUND_REQUEST"
        db.commit()
        first = adaptive_integration.investigate(db, "CASE-G2", subject)
        second = adaptive_integration.investigate(db, "CASE-G2", subject)
    assert first.logical_reads == 3
    assert second.outcome == "PRIOR_TASK_REVIEW_REQUIRED"
    assert second.logical_reads == second.llm_calls == 0
    with get_sessionmaker()() as db:
        tasks = db.scalars(select(AgentTask).where(AgentTask.adaptive_contract.is_not(None))).all()
        assert len(tasks) == 1 and tasks[0].adaptive_receipt["run_id"] == first.run_id


@pytest.mark.parametrize("scenario", ["permitted", "foreign", "disabled", "unregistered"])
def test_model_typed_dag_uses_worker_admission(subject, monkeypatch, scenario):
    foreign = scenario == "foreign"
    eligible = scenario in {"permitted", "foreign"}
    agents = build_default_agent_registry()
    agent_id = "synthetic_ledger_specialist"
    if scenario != "unregistered":
        agents.register(
            agents.resolve("finance_agent").model_copy(update={"agent_id": agent_id}),
            validate_prompt=False,
        )
        if eligible:
            agents.enable(agent_id)
        else:
            agents.disable(agent_id)
    objectives = ObjectiveRegistry(
        (
            ObjectiveRule(
                Objective(
                    "SYNTHETIC_DELIVERY",
                    1,
                    "D08",
                    "OPERATIONAL_DEGRADATION",
                    "CRITICAL",
                    planner_agent=agent_id,
                ),
                lambda case, _: case.type == "PAYMENT_DISPUTE",
            ),
        )
    )
    monkeypatch.setattr(get_settings(), "adaptive_coordinator_enabled", True)
    enqueue(subject, cross_domain=True)
    requests = []

    def handler(request):
        requests.append(request.content)
        return gemini_fixture(
            json.dumps(
                {
                    "action_kind": "PARALLEL_READ_TOOLS",
                    "read_tasks": [
                        {
                            "task_id": "payment_lookup",
                            "tool_name": "get_payment_record",
                            "args": {"payment_id": "ungranted-target" if foreign else "payment"},
                        },
                        {
                            "task_id": "refund_lookup",
                            "tool_name": "get_refund_history",
                            "arg_refs": {
                                "payment_id": {
                                    "from_task_id": "payment_lookup",
                                    "output_field": "payment_id",
                                },
                            },
                        },
                    ],
                }
            ),
            usage={"promptTokenCount": 30, "candidatesTokenCount": 10, "totalTokenCount": 40},
        )

    investigate = adaptive_integration.investigate
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        planner = ModelAgentPlannerAdapter(adapter_for(http))
        monkeypatch.setattr(
            adaptive_integration,
            "investigate",
            lambda *args: investigate(*args, planner=planner, agents=agents, objectives=objectives),
        )
        assert process_next_supervisor_job(session_id=subject, force_when_paused=True)
    event = finish(subject)
    assert len(requests) == int(eligible)
    for request in requests:
        for raw_id in (subject, g2.ORDER_ID, g2.PAYMENT_ID):
            assert raw_id.encode() not in request
    assert event.payload_json["proposal_id"] is None
    assert event.payload_json["physical_reads"] == (4 if scenario == "permitted" else 2)
    assert event.payload_json["stop_reason"] == (
        "REVIEW_REQUIRED" if scenario == "permitted" else "FENCED_OR_UNAVAILABLE"
    )
    with get_sessionmaker()() as db:
        task = db.scalars(select(AgentTask).where(AgentTask.adaptive_contract.is_not(None))).one()
        steps = task.adaptive_receipt["steps"]
        if scenario != "permitted":
            assert task.handoff_json == {}
        if scenario == "permitted":
            assert task.handoff_json == {
                "kind": "B1_READ_PLAN",
                "version": 1,
                "nodes": [
                    {"id": "read_1", "tool": "get_payment_record", "depends_on": []},
                    {"id": "read_2", "tool": "get_refund_history", "depends_on": ["read_1"]},
                ],
            }
            ids = [step["task_id"] for step in steps if step["stage"] == "read"]
            assert ids.index("read_1") < ids.index("read_2")


def test_objective_change_fences_old_read_scope(subject):
    with claim(subject):
        old_access = ShadowAccess("CASE-G2", "INC-G2", DeadlineController(15))
        with get_sessionmaker().begin() as db:
            case = db.get(Case, "CASE-G2")
            case.type = "REFUND_REQUEST"
            assert case.version == old_access.scope.case_version
        with pytest.raises(PermissionError, match="SHADOW_CASE_CHANGED"):
            old_access.read(ShadowRole.FINANCE, ShadowRead.PAYMENT)


def test_recovery_skill_descriptor_extension_keeps_action_authority():
    extension = replace(LOCAL_ORDER_SYNC, version="SYNTHETIC_ORDER_SYNC_V1")
    registry = RecoverySkillRegistry((LOCAL_ORDER_SYNC, extension))
    assert (
        registry.resolve(extension.version, action_type="ORDER_SYNC", source_mode="MOCK")
        == extension
    )
    assert registry.resolve(extension.version, action_type="REFUND", source_mode="MOCK") is None
    assert registry.resolve(extension.version, action_type="ORDER_SYNC", source_mode="REAL") is None
    assert registry.resolve("UNREGISTERED", action_type="ORDER_SYNC", source_mode="MOCK") is None
    with pytest.raises(ValueError, match="INVALID_RECOVERY_SKILL"):
        RecoverySkillRegistry((replace(extension, required_preconditions=frozenset({"forged"})),))


def _parallel_read_worker(session_id, worker_id, barrier, output, before_admission):
    from app.connectors.read_tools import ReadToolRegistry

    execute = ReadToolRegistry.execute

    def synchronized(self, *args, **kwargs):
        barrier.wait(timeout=20)
        return execute(self, *args, **kwargs)

    if before_admission:
        read = ShadowAccess.read

        def enter_admission(self, *args, **kwargs):
            barrier.wait(timeout=20)
            return read(self, *args, **kwargs)

        ShadowAccess.read = enter_admission
    else:
        ReadToolRegistry.execute = synchronized
    job = process_next_supervisor_job(session_id=session_id, worker_id=worker_id)
    output.put(job)


@pytest.mark.parametrize("limit", [2, 1], ids=["physical-overlap", "last-slot"])
def test_cooperative_refund_workers_overlap_and_share_read_cap(subject, monkeypatch, limit):
    import multiprocessing

    from app.models import SharedReadConsumer, SupervisorJob, SupervisorState

    monkeypatch.setattr(get_settings(), "adaptive_coordinator_enabled", True)
    monkeypatch.setattr(get_settings(), "agent_specialist_b1_enabled", True)
    monkeypatch.setattr(get_settings(), "agent_max_total_read_tools", limit)
    monkeypatch.setenv("ADAPTIVE_COORDINATOR_ENABLED", "true")
    monkeypatch.setenv("AGENT_SPECIALIST_B1_ENABLED", "true")
    monkeypatch.setenv("AGENT_MAX_TOTAL_READ_TOOLS", str(limit))
    enqueue(subject)
    with get_sessionmaker().begin() as db:
        db.get(Case, "CASE-G2").type = "REFUND_REQUEST"
    first_job = process_next_supervisor_job(session_id=subject)
    assert first_job["status"] == "COMPLETED"
    with get_sessionmaker()() as db:
        pending = list(db.scalars(select(SupervisorJob).where(SupervisorJob.status == "QUEUED")))
        assert len(pending) == 2 and all(job.job_type == "ADAPTIVE_TASK" for job in pending)
    spawn = multiprocessing.get_context("spawn")
    barrier = spawn.Barrier(2)
    output = spawn.Queue()
    workers = [
        spawn.Process(
            target=_parallel_read_worker,
            args=(subject, f"g7-child-{i}", barrier, output, limit == 1),
        )
        for i in range(2)
    ]
    try:
        for worker in workers:
            worker.start()
        jobs = [output.get(timeout=30), output.get(timeout=30)]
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
        output.close()
    with get_sessionmaker()() as db:
        children = list(
            db.scalars(select(SupervisorJob).where(SupervisorJob.job_type == "ADAPTIVE_TASK"))
        )
        assert {job.worker_id for job in children if job.status == "COMPLETED"} == {
            "g7-child-0",
            "g7-child-1",
        }
        queued = sum(job.status == "QUEUED" for job in children)
        assert bool(db.get(SupervisorState, subject).active_job_id) == bool(queued)
        if limit == 2:
            assert queued == 1
    if queued:
        result = process_next_supervisor_job(session_id=subject, worker_id="g7-dependent")
        assert result["status"] == "COMPLETED"
    assert finish(subject).payload_json["stop_reason"] == "WAITING_EVIDENCE"
    with get_sessionmaker()() as db:
        receipts = list(
            db.scalars(select(SharedReadConsumer).where(SharedReadConsumer.use_kind == "PHYSICAL"))
        )
        assert len(receipts) == limit and len({x.subject_key for x in receipts}) == 1
        children = list(db.scalars(select(AgentTask).where(AgentTask.role != "COORDINATOR")))
        outcomes = {item.role: item.adaptive_receipt["stop_reason"] for item in children}
        assert "BUDGET_EXHAUSTED" in outcomes.values()
        if limit == 1:
            assert sorted(outcomes[role] for role in ("finance_agent", "lead")) == [
                "BUDGET_EXHAUSTED",
                "OBSERVED",
            ]
        assert db.get(SupervisorState, subject).active_job_id is None


def test_material_update_reopens_wait_and_duplicate_input_is_deduplicated(subject, monkeypatch):
    from app.models import SimPayment
    from app.supervisor.service import enqueue_case_investigation_job

    monkeypatch.setattr(get_settings(), "adaptive_coordinator_enabled", True)
    enqueue(subject, cross_domain=True)
    with get_sessionmaker().begin() as db:
        db.get(SimPayment, g2.PAYMENT_ID).status = "PENDING"
    assert process_next_supervisor_job(session_id=subject)["status"] == "COMPLETED"
    assert finish(subject).payload_json["stop_reason"] == "WAITING_EVIDENCE"
    with get_sessionmaker().begin() as db:
        db.get(SimPayment, g2.PAYMENT_ID).status = "SUCCESS"
        first = enqueue_case_investigation_job(db, session_id=subject, case_id="CASE-G2")
        duplicate = enqueue_case_investigation_job(db, session_id=subject, case_id="CASE-G2")
        assert first.id == duplicate.id
    assert process_next_supervisor_job(session_id=subject)["status"] == "COMPLETED"
    with get_sessionmaker()() as db:
        tasks = list(db.scalars(select(AgentTask).where(AgentTask.role == "COORDINATOR")))
        assert len(tasks) == 2
        assert len({task.adaptive_contract["source_revision"] for task in tasks}) == 2
        assert {task.adaptive_receipt["stop_reason"] for task in tasks} == {
            "WAITING_EVIDENCE",
            "WAITING_APPROVAL",
        }


def test_registered_recovery_variant_reaches_independent_verification(
    client, active_session, subject, monkeypatch
):
    from app.models import ActionProposal, SimOrder, Verification
    from app.policy import recovery_skills
    from app.policy.engine import PolicyEngine
    from tests.test_prompt27_agent_console import headers

    monkeypatch.setattr(get_settings(), "adaptive_coordinator_enabled", True)
    extension = replace(LOCAL_ORDER_SYNC, version="SYNTHETIC_ORDER_SYNC_V1")
    monkeypatch.setattr(
        recovery_skills,
        "DEFAULT_RECOVERY_SKILLS",
        RecoverySkillRegistry((LOCAL_ORDER_SYNC, extension)),
    )
    objective = Objective(
        "SKILL_EXTENSION",
        2,
        "D01",
        "PAYMENT_SYNC_MISMATCH",
        "HIGH",
        recovery_skill=extension.version,
    )
    monkeypatch.setattr(
        adaptive_integration,
        "DEFAULT_OBJECTIVES",
        ObjectiveRegistry(
            (ObjectiveRule(objective, lambda case, _: case.type == "PAYMENT_DISPUTE"),)
        ),
    )
    enqueue(subject)
    assert process_next_supervisor_job(session_id=subject)["status"] == "COMPLETED"
    proposal_id = finish(subject).payload_json["proposal_id"]
    with get_sessionmaker()() as db:
        proposal = db.get(ActionProposal, proposal_id)
        assert proposal.params_json["recovery_skill"]["version"] == extension.version
        proposal.params_json = {
            **proposal.params_json,
            "recovery_skill": {**proposal.params_json["recovery_skill"], "version": "UNREGISTERED"},
        }
        assert not PolicyEngine(db, subject).evaluate(proposal).allowed
        db.rollback()
    approval = client.post(
        f"/api/v1/actions/{proposal_id}/simulate-demo-approval",
        headers=headers(active_session),
        json={"reason": "Approve synthetic extension"},
    )
    assert approval.status_code == 200
    assert process_next_supervisor_job(session_id=subject)["status"] == "COMPLETED"
    with get_sessionmaker()() as db:
        assert db.get(SimOrder, g2.ORDER_ID).status == "PAID"
        assert (
            db.scalars(select(Verification).where(Verification.case_id == "CASE-G2")).one().verdict
            == "PASSED"
        )


def test_registered_task_generator_and_evaluator_drive_unrelated_case(subject, monkeypatch):
    from app.ai_core.adaptive_tasks import CooperativeRead

    settings = get_settings()
    monkeypatch.setattr(settings, "adaptive_coordinator_enabled", True)
    monkeypatch.setattr(settings, "agent_specialist_b1_enabled", True)
    observed = []

    def evaluate(results):
        observed.append(results)
        return "NO_ACTION" if results == {"identity": "OBSERVED"} else "WAITING_EVIDENCE"

    objective = Objective(
        "SYNTHETIC_IDENTITY",
        1,
        "EXTENSION",
        "IDENTITY_REVIEW",
        "LOW",
        recovery_skill=None,
        task_generator=lambda _case, _targets: (
            CooperativeRead(name="identity", role="lead", tool="get_order"),
        ),
        evaluate_tasks=evaluate,
    )
    monkeypatch.setattr(
        adaptive_integration,
        "DEFAULT_OBJECTIVES",
        ObjectiveRegistry(
            (ObjectiveRule(objective, lambda case, _: case.type == "IDENTITY_REVIEW"),)
        ),
    )
    enqueue(subject)
    with get_sessionmaker().begin() as db:
        db.get(Case, "CASE-G2").type = "IDENTITY_REVIEW"
    assert process_next_supervisor_job(session_id=subject)["status"] == "COMPLETED"
    assert not observed
    assert process_next_supervisor_job(session_id=subject)["status"] == "COMPLETED"
    assert observed == [{"identity": "OBSERVED"}]
    assert finish(subject).payload_json["stop_reason"] == "NO_ACTION"


def test_supervisor_poll_wakes_once_after_scoped_material_change(subject, monkeypatch):
    from app.models import SimPayment, SupervisorJob

    monkeypatch.setattr(get_settings(), "adaptive_coordinator_enabled", True)
    enqueue(subject)
    with get_sessionmaker().begin() as db:
        db.get(SimPayment, g2.PAYMENT_ID).status = "PENDING"
    assert process_next_supervisor_job(session_id=subject)["status"] == "COMPLETED"
    assert process_next_supervisor_job(session_id=subject) is None
    with get_sessionmaker().begin() as db:
        db.get(SimPayment, g2.PAYMENT_ID).status = "SUCCESS"
    # No manual re-enqueue: the normal idle worker detects the normalized revision.
    assert process_next_supervisor_job(session_id=subject) is None
    assert process_next_supervisor_job(session_id=subject)["status"] == "COMPLETED"
    assert process_next_supervisor_job(session_id=subject) is None
    with get_sessionmaker()() as db:
        assert len(list(db.scalars(select(SupervisorJob)))) == 2
        roots = list(db.scalars(select(AgentTask).where(AgentTask.role == "COORDINATOR")))
        assert sorted(task.adaptive_receipt["stop_reason"] for task in roots) == [
            "WAITING_APPROVAL",
            "WAITING_EVIDENCE",
        ]


def test_cooperative_claim_restart_keeps_ambiguous_dispatch_unknown(subject, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from app.models import SharedReadConsumer, SupervisorJob
    from app.supervisor.service import recover_stale_supervisor_jobs

    monkeypatch.setattr(get_settings(), "adaptive_coordinator_enabled", True)
    monkeypatch.setattr(get_settings(), "agent_specialist_b1_enabled", True)
    enqueue(subject)
    with get_sessionmaker().begin() as db:
        db.get(Case, "CASE-G2").type = "REFUND_REQUEST"
    assert process_next_supervisor_job(session_id=subject)["status"] == "COMPLETED"

    def interrupt(*args, **kwargs):
        raise SystemExit("synthetic worker death after checkpoint")

    with monkeypatch.context() as mp:
        mp.setattr(ShadowAccess, "read", interrupt)
        with pytest.raises(SystemExit, match="synthetic worker death"):
            process_next_supervisor_job(session_id=subject, worker_id="g7-before-restart")
    with get_sessionmaker().begin() as db:
        job = db.scalar(select(SupervisorJob).where(SupervisorJob.status == "RUNNING"))
        original_claim = job.claim_token
        job_id = job.id
        job.locked_until = datetime.now(UTC) - timedelta(seconds=1)
    with get_sessionmaker()() as db:
        assert recover_stale_supervisor_jobs(db, session_id=subject) == [job_id]
    with get_sessionmaker().begin() as db:
        job = db.get(SupervisorJob, job_id)
        job.priority = 1
        job.next_retry_at = None
    result = process_next_supervisor_job(session_id=subject, worker_id="g7-after-restart")
    assert result["status"] == "COMPLETED"
    with get_sessionmaker()() as db:
        child = db.scalar(
            select(AgentTask).where(
                AgentTask.adaptive_receipt["stop_reason"].as_string() == "DISPATCH_UNKNOWN"
            )
        )
        assert child is not None and child.state == "BLOCKED"
        assert child.adaptive_contract["dispatch_claim"] == original_claim
        assert list(db.scalars(select(SharedReadConsumer))) == []


@pytest.mark.parametrize("ambiguous", [False, True])
def test_order_only_discovery_uses_typed_b1_candidate_link(subject, monkeypatch, ambiguous):
    from app.models import IncidentCase, SimPayment

    monkeypatch.setattr(get_settings(), "adaptive_coordinator_enabled", True)
    enqueue(subject)
    with get_sessionmaker().begin() as db:
        db.get(IncidentCase, "link-CASE-G2").causal_factors_json = {"order_id": g2.ORDER_ID}
        if ambiguous:
            db.add(
                SimPayment(
                    id="SECOND-FIXTURE",
                    provider_ref="second-fixture-ref",
                    session_id=subject,
                    order_id=g2.ORDER_ID,
                    provider="LOCAL_MOCK",
                    amount=1000,
                    status="PENDING",
                )
            )
    assert process_next_supervisor_job(session_id=subject)["status"] == "COMPLETED"
    event = finish(subject).payload_json
    assert event["proposal_id"] is None
    assert event["physical_reads"] == (1 if ambiguous else 2)
    assert event["stop_reason"] == ("WAITING_EVIDENCE" if ambiguous else "REVIEW_REQUIRED")
    assert any(
        item["state"] == ("AMBIGUOUS" if ambiguous else "MISSING") for item in event["obligations"]
    )


def test_dependency_rejects_cross_case_receipt_without_dispatch(subject, monkeypatch):
    from app.models import SharedReadConsumer

    monkeypatch.setattr(get_settings(), "adaptive_coordinator_enabled", True)
    monkeypatch.setattr(get_settings(), "agent_specialist_b1_enabled", True)
    enqueue(subject)
    with get_sessionmaker().begin() as db:
        db.get(Case, "CASE-G2").type = "REFUND_REQUEST"
    for _ in range(3):
        assert process_next_supervisor_job(session_id=subject)["status"] == "COMPLETED"
    with get_sessionmaker().begin() as db:
        payment_step = db.scalar(select(AgentTask).where(AgentTask.role == "finance_agent"))
        ref = payment_step.evidence_refs[0]
        consumer = db.scalar(select(SharedReadConsumer).where(SharedReadConsumer.attempt_id == ref))
        consumer.case_id = "CASE-G2-OPS"
    assert process_next_supervisor_job(session_id=subject)["status"] == "COMPLETED"
    with get_sessionmaker()() as db:
        risk = db.scalar(select(AgentTask).where(AgentTask.role == "risk_agent"))
        assert risk.adaptive_receipt["stop_reason"] == "DEPENDENCY_UNAVAILABLE"
        assert not risk.evidence_refs
        assert len(list(db.scalars(select(SharedReadConsumer)))) == 2


@pytest.mark.parametrize(
    "scenario", ["finance", "conflict", "dynamic-conflict", "resume", "stale", "cancel"]
)
def test_managed_reasoning_handoff_runs_through_supervisor(
    client, gateway_env, subject, monkeypatch, scenario
):
    dynamic = scenario == "dynamic-conflict"
    conflict = scenario in ("conflict", "dynamic-conflict")
    from app.ai_core.gemini_gateway import ManagedGeminiAdapter
    from app.models import ActionProposal, GeminiAttempt, SimPayment, SimPaymentEvent, SupervisorJob
    from tests.test_gemini_gateway import FAST, KEY_A, PROJECT, STRONG, add, enable, quota

    monkeypatch.setattr(get_settings(), "adaptive_coordinator_enabled", True)
    monkeypatch.setattr(get_settings(), "agent_specialist_b1_enabled", True)
    monkeypatch.setattr(get_settings(), "gemini_dynamic_routing_enabled", dynamic)
    account = add(client, PROJECT, KEY_A, [FAST, STRONG] if dynamic else [FAST])
    assert quota(client, PROJECT, FAST, max_difficulty=2 if dynamic else 1).is_success
    if dynamic:
        assert quota(client, PROJECT, STRONG, max_difficulty=3, input_rate="1.5").is_success
    assert enable(client, account).is_success
    enqueue(subject, cross_domain=True)
    with get_sessionmaker().begin() as db:
        db.delete(db.get(SimPaymentEvent, "EV-SYNTH"))
        if conflict:
            db.get(SimPayment, g2.PAYMENT_ID).amount += 100

    seen = []

    def handler(request):
        if request.url.path.endswith(":countTokens"):
            return httpx.Response(200, json={"totalTokens": 90})
        assert request.url.path.endswith(":generateContent")
        for marker in (subject, g2.ORDER_ID, g2.PAYMENT_ID, "CASE-G2", "INC-G2"):
            assert marker.encode() not in request.content
        projection = json.loads(json.loads(request.content)["contents"][0]["parts"][0]["text"])
        seen.append(projection)
        if scenario == "stale":
            with get_sessionmaker().begin() as db:
                db.get(SimPayment, g2.PAYMENT_ID).amount += 50
        if scenario == "cancel":
            from datetime import UTC, datetime

            with get_sessionmaker().begin() as db:
                job = db.scalar(select(SupervisorJob).where(SupervisorJob.status == "RUNNING"))
                job.cancel_requested_at = datetime.now(UTC)
        if projection["role"] == "lead":
            plan = {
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
            plan = {"action_kind": "READ_TOOL", "tool_calls": projection["offered_tool_calls"][:1]}
        return gemini_fixture(
            json.dumps(plan),
            usage={"promptTokenCount": 90, "candidatesTokenCount": 10, "totalTokenCount": 100},
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        adapter = ManagedGeminiAdapter(gateway_env, http)
        monkeypatch.setattr(adaptive_integration, "get_model_adapter", lambda: adapter)
        assert process_next_supervisor_job(session_id=subject)["status"] == "COMPLETED"
        assert not seen
        if scenario == "resume":
            from datetime import UTC, datetime, timedelta

            from app.ai_core.task_graph import validate_read_task_graph
            from app.supervisor.service import recover_stale_supervisor_jobs

            original = ShadowAccess._execute_tasks

            def interrupt_after_checkpoint(self, tasks, *, on_plan=None):
                if on_plan is not None:
                    on_plan(validate_read_task_graph(tasks))
                    raise SystemExit("synthetic interruption after validated reasoning")
                return original(self, tasks, on_plan=on_plan)

            with monkeypatch.context() as mp:
                mp.setattr(ShadowAccess, "_execute_tasks", interrupt_after_checkpoint)
                with pytest.raises(SystemExit, match="after validated reasoning"):
                    process_next_supervisor_job(session_id=subject, worker_id="g7-before")
            with get_sessionmaker().begin() as db:
                job = db.scalar(select(SupervisorJob).where(SupervisorJob.status == "RUNNING"))
                job_id = job.id
                job.locked_until = datetime.now(UTC) - timedelta(seconds=1)
            with get_sessionmaker()() as db:
                assert recover_stale_supervisor_jobs(db, session_id=subject) == [job_id]
            with get_sessionmaker().begin() as db:
                db.get(SupervisorJob, job_id).next_retry_at = None
            assert [item["role"] for item in seen] == ["lead"]
        lead = process_next_supervisor_job(session_id=subject, worker_id="g7-lead")
        if scenario == "cancel":
            assert lead["status"] == "CANCELLED"
            assert process_next_supervisor_job(session_id=subject) is None
            with get_sessionmaker()() as db:
                root = db.scalar(select(AgentTask).where(AgentTask.role == "COORDINATOR"))
                assert root.adaptive_receipt["stop_reason"] == "CANCELLED"
                assert not db.scalars(select(ActionProposal)).all()
            assert [item["role"] for item in seen] == ["lead"]
            return
        assert lead["status"] == "COMPLETED"
        if scenario == "stale":
            report = finish(subject).payload_json
            assert [item["role"] for item in seen] == ["lead"]
            assert report["stop_reason"] == "WAITING_EVIDENCE"
            assert report["physical_reads"] == 4 and report["llm_calls"] == 1
            return
        assert (
            process_next_supervisor_job(session_id=subject, worker_id="g7-handoff")["status"]
            == "COMPLETED"
        )
    assert [row["role"] for row in seen] == [
        "lead",
        "critic_agent" if conflict else "finance_agent",
    ]
    assert seen[1]["conflicting_evidence"] is conflict
    assert seen[1]["payment_verified"] is True
    report = finish(subject).payload_json
    assert report["stop_reason"] == "REVIEW_REQUIRED"
    assert report["llm_calls"] == 2 and report["proposal_id"] is None
    with get_sessionmaker()() as db:
        settled = list(db.scalars(select(GeminiAttempt).where(GeminiAttempt.kind == "GENERATE")))
        assert {row.task for row in settled} == {
            "PLANNER",
            "ROLE_SYNTHESIS" if conflict else "ROLE_SELECTION",
        }
        assert len({row.job_id for row in settled}) == 2
        assert {row.budget_subject for row in settled} == {"INC-G2"}
        if dynamic:
            assert {row.task: row.model for row in settled} == {
                "PLANNER": FAST,
                "ROLE_SYNTHESIS": STRONG,
            }
            assert {row.budget_case_id for row in settled} == {"CASE-G2"}
            assert all(row.agent_id for row in settled)
        assert not db.scalars(select(ActionProposal)).all()


def _managed_task_worker(session_id, worker_id, barrier, output, last_slot):
    from app.ai_core.gemini_gateway import ManagedGeminiAdapter

    calls = 0

    def handler(request):
        nonlocal calls
        if request.url.path.endswith(":countTokens"):
            return httpx.Response(200, json={"totalTokens": 90})
        calls += 1
        if not last_slot:
            barrier.wait(timeout=15)
        projection = json.loads(json.loads(request.content)["contents"][0]["parts"][0]["text"])
        return gemini_fixture(
            json.dumps(
                {"action_kind": "READ_TOOL", "tool_calls": projection["offered_tool_calls"]}
            ),
            usage={"promptTokenCount": 90, "candidatesTokenCount": 10, "totalTokenCount": 100},
        )

    if last_slot:
        original_reason = ShadowAccess.reason

        def enter(self, **kwargs):
            barrier.wait(timeout=15)
            return original_reason(self, **kwargs)

        ShadowAccess.reason = enter
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        adapter = ManagedGeminiAdapter(get_settings(), http)
        adaptive_integration.get_model_adapter = lambda: adapter
        output.put((process_next_supervisor_job(session_id=session_id, worker_id=worker_id), calls))


@pytest.mark.parametrize("limit", [2, 1], ids=["model-overlap", "model-last-slot"])
def test_two_supervisor_processes_share_g1_and_b1_admission(
    client, gateway_env, subject, monkeypatch, limit
):
    import multiprocessing

    from app.ai_core.adaptive_tasks import CooperativeRead
    from app.models import GeminiAttempt, SharedReadConsumer, SupervisorState
    from tests.test_gemini_gateway import FAST, KEY_A, PROJECT, add, enable, quota

    assert gateway_env.gemini_gateway_enabled
    account = add(client, PROJECT, KEY_A, [FAST])
    assert quota(client, PROJECT, FAST).is_success
    assert enable(client, account).is_success
    monkeypatch.setenv("ADAPTIVE_COORDINATOR_ENABLED", "true")
    monkeypatch.setenv("AGENT_SPECIALIST_B1_ENABLED", "true")
    monkeypatch.setattr(get_settings(), "adaptive_coordinator_enabled", True)
    monkeypatch.setattr(get_settings(), "agent_specialist_b1_enabled", True)
    objective = Objective(
        "REFUND_REVIEW",
        1,
        "D02",
        "REFUND_REVIEW",
        "HIGH",
        recovery_skill=None,
        task_generator=lambda *_: (
            CooperativeRead(name="lead", role="lead", kind="REASON", tool="get_order"),
            CooperativeRead(
                name="finance", role="finance_agent", kind="REASON", tool="get_payment_record"
            ),
        ),
        evaluate_tasks=lambda _: "REVIEW_REQUIRED",
    )
    monkeypatch.setattr(
        adaptive_integration,
        "DEFAULT_OBJECTIVES",
        ObjectiveRegistry(
            (ObjectiveRule(objective, lambda case, _: case.type == "REFUND_REQUEST"),)
        ),
    )
    enqueue(subject)
    with get_sessionmaker().begin() as db:
        db.get(Case, "CASE-G2").type = "REFUND_REQUEST"
        db.get(SupervisorState, subject).llm_budget_calls = limit
    assert process_next_supervisor_job(session_id=subject)["status"] == "COMPLETED"
    spawn = multiprocessing.get_context("spawn")
    barrier = spawn.Barrier(2)
    output = spawn.Queue()
    workers = [
        spawn.Process(
            target=_managed_task_worker,
            args=(subject, f"g7-model-{i}", barrier, output, limit == 1),
        )
        for i in range(2)
    ]
    try:
        for worker in workers:
            worker.start()
        results = [output.get(timeout=35), output.get(timeout=35)]
        assert all(job and job["status"] == "COMPLETED" for job, _ in results), results
        assert sum(calls for _, calls in results) == limit
        assert len({job["job_id"] for job, _ in results}) == 2
        for worker in workers:
            worker.join(timeout=5)
            assert worker.exitcode == 0
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
                worker.join(timeout=5)
        output.close()
    with get_sessionmaker()() as db:
        settled = list(
            db.scalars(
                select(GeminiAttempt).where(
                    GeminiAttempt.kind == "GENERATE", GeminiAttempt.status == "SUCCESS"
                )
            )
        )
        assert len(settled) == limit and {row.budget_subject for row in settled} == {"INC-G2"}
        reads = list(
            db.scalars(select(SharedReadConsumer).where(SharedReadConsumer.use_kind == "PHYSICAL"))
        )
        assert len(reads) == limit and len({row.subject_key for row in reads}) == 1
        state = db.get(SupervisorState, subject)
        assert state.llm_attempts_count == limit and state.llm_reserved_calls == 0
        assert state.active_job_id is None
