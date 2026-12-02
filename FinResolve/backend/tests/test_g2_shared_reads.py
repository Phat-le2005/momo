"""Offline G2 fixtures using the application dispatcher and PostgreSQL."""

import multiprocessing
import time
from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.ai_core import shared_reads
from app.ai_core.agents.registry import build_default_agent_registry
from app.ai_core.agents.runtime import PlannerTurnResult
from app.ai_core.agents.schemas import AgentStepDecision
from app.ai_core.context_packet import ContextPacketOverflowError, compile_packet, packet_fact
from app.ai_core.observation import (
    ObservationKind,
    classify_observation,
    commerce_scope_expectation,
)
from app.ai_core.shared_reads import SharedReadAdmission, SharedReadScope
from app.connectors.read_tools import ReadToolRegistry, ToolResult
from app.core.config import get_settings
from app.db.session import get_engine, get_sessionmaker
from app.models import (
    Case,
    Incident,
    IncidentCase,
    SharedReadAttempt,
    SharedReadConsumer,
    SimOrder,
    SimPayment,
)

ORDER_ID = "ORD-G2"
PAYMENT_ID = "PAY-G2"


@pytest.fixture
def subject(active_session):
    sid = active_session["id"]
    with get_sessionmaker().begin() as db:
        db.add(Case(id="CASE-G2", session_id=sid, goal="Verify isolated fixture"))
        db.add(Case(id="CASE-G2-OPS", session_id=sid, goal="Review fixture operations"))
        db.add(
            Incident(
                id="INC-G2",
                session_id=sid,
                title="Offline incident",
                hypothesis="Synthetic",
                correlation_key="offline",
                correlation_trace="fixture",
            )
        )
        db.flush()
        for case_id in ("CASE-G2", "CASE-G2-OPS"):
            db.add(
                IncidentCase(
                    id=f"link-{case_id}",
                    incident_id="INC-G2",
                    case_id=case_id,
                    session_id=sid,
                    link_reason="Controlled shared incident fixture",
                )
            )
        db.add(
            SimOrder(
                id=ORDER_ID,
                session_id=sid,
                customer_name="PRIVATE-FIXTURE-NAME",
                customer_phone="PRIVATE-FIXTURE-PHONE",
                amount=1000,
                grand_total=1000,
            )
        )
        db.add(
            SimPayment(
                id=PAYMENT_ID,
                session_id=sid,
                order_id=ORDER_ID,
                provider="LOCAL_MOCK",
                provider_ref="REF-G2",
                status="SUCCESS",
                amount=1000,
                verified_at=datetime.now(UTC),
            )
        )
    return sid


def _read_order(sid, case_id="CASE-G2"):
    with get_sessionmaker()() as db:
        return ReadToolRegistry(db, sid, case_id=case_id).execute(
            "get_order", {"order_id": ORDER_ID}
        )


def _process_read(sid, role, entered, release, ready, observations):
    case_id = "CASE-G2" if role == "finance" else "CASE-G2-OPS"
    service = SharedReadAdmission(
        get_engine(),
        SharedReadScope(sid, case_id, 1, role, frozenset({"get_order"})),
    )

    def perform():
        observations.put(("physical", role))
        if role == "finance":
            entered.set()
            if not release.wait(20):
                raise TimeoutError("fixture barrier")
        return _read_order(sid, case_id)

    try_lock = shared_reads._try_lock

    def observe_lock(conn, key):
        acquired = try_lock(conn, key)
        if role != "finance" and not acquired:
            ready.set()
        return acquired

    try:
        with patch.object(shared_reads, "_try_lock", observe_lock):
            result = service.read(
                "get_order",
                {"order_id": ORDER_ID},
                perform,
                deadline=time.monotonic() + 24,
                guard=None,
            )
        observations.put((result.shared_use, result.shared_attempt_id, result.observed_at))
    except Exception as exc:
        observations.put(("error", repr(exc)))


def test_postgres_single_flight_retains_physical_observation(subject):
    if get_engine().dialect.name != "postgresql":
        pytest.skip("Requires PostgreSQL advisory locks")
    ctx = multiprocessing.get_context("spawn")
    entered, release, leader_ready, follower_ready = (ctx.Event() for _ in range(4))
    observations = ctx.Queue()
    leader = ctx.Process(
        target=_process_read,
        args=(subject, "finance", entered, release, leader_ready, observations),
    )
    follower = ctx.Process(
        target=_process_read, args=(subject, "ops", entered, release, follower_ready, observations)
    )
    leader.start()
    try:
        assert entered.wait(18)
        follower.start()
        assert observations.get(timeout=3) == ("physical", "finance")
        if not follower_ready.wait(15):
            pytest.fail(f"Follower did not join: {observations.get(timeout=3)}")
        release.set()
        rows = [observations.get(timeout=16) for _ in range(2)]
        assert {row[0] for row in rows} == {"PHYSICAL", "FLIGHT_FOLLOWER"}
        assert rows[0][1:] == rows[1][1:]
    finally:
        release.set()
        for process in (leader, follower):
            if process.pid is not None:
                process.join(timeout=18)
                if process.is_alive():
                    process.terminate()
                    process.join()
    assert leader.exitcode == follower.exitcode == 0
    with get_sessionmaker()() as db:
        link_rows = db.scalars(select(SharedReadConsumer)).all()
        attempt = db.scalar(select(SharedReadAttempt))
        assert attempt is not None and attempt.result_json is not None
        assert len(link_rows) == 2 and {link.attempt_id for link in link_rows} == {attempt.id}
        assert {link.run_id for link in link_rows} == {"finance", "ops"}
        assert {link.case_id for link in link_rows} == {"CASE-G2", "CASE-G2-OPS"}
        assert "PRIVATE-FIXTURE" not in str(attempt.result_json)


def test_scope_version_and_durable_logical_budget(subject):
    if get_engine().dialect.name != "postgresql":
        pytest.skip("Requires PostgreSQL advisory locks")
    service = SharedReadAdmission(
        get_engine(),
        SharedReadScope(subject, "CASE-G2", 1, "run-a", frozenset({"get_order"})),
        logical_limit=3,
    )
    calls = []

    def perform():
        calls.append(True)
        return _read_order(subject)

    def read():
        return service.read(
            "get_order",
            {"order_id": ORDER_ID},
            perform,
            deadline=time.monotonic() + 3,
            guard=None,
        )

    first = read()
    with patch.object(
        shared_reads, "_flight_pool", side_effect=AssertionError("fresh hit opened a flight")
    ):
        second = read()
    assert (first.shared_use, second.shared_use) == ("PHYSICAL", "CACHE_HIT")
    assert first.shared_attempt_id == second.shared_attempt_id
    assert first.observed_at == second.observed_at
    with get_sessionmaker().begin() as db:
        order = db.get(SimOrder, ORDER_ID)
        assert order is not None
        order.version += 1
    assert read().shared_attempt_id != first.shared_attempt_id
    with pytest.raises(PermissionError, match="SHARED_LOGICAL_READ_LIMIT"):
        read()
    assert len(calls) == 2
    wrong_epoch = SharedReadAdmission(
        get_engine(),
        SharedReadScope(subject, "CASE-G2", 2, "run-a", frozenset({"get_order"})),
    )
    with pytest.raises(PermissionError, match="SHARED_READ_SCOPE_UNAVAILABLE"):
        wrong_epoch.read("get_order", {"order_id": ORDER_ID}, perform, deadline=None, guard=None)


def test_finance_runtime_executes_real_registry_dag(subject, monkeypatch):
    if get_engine().dialect.name != "postgresql":
        pytest.skip("Requires PostgreSQL advisory locks")
    settings = get_settings()
    monkeypatch.setattr(settings, "agent_specialist_b1_enabled", True)
    monkeypatch.setattr(settings, "agent_shared_reads_enabled", True)
    planner_turns = iter(
        [
            AgentStepDecision.model_validate(
                {
                    "action_kind": "PARALLEL_READ_TOOLS",
                    "read_tasks": [
                        {
                            "task_id": "order",
                            "tool_name": "get_order",
                            "args": {"order_id": ORDER_ID},
                        },
                        {
                            "task_id": "candidates",
                            "tool_name": "find_payment_candidates",
                            "arg_refs": {
                                "order_id": {"from_task_id": "order", "output_field": "order_id"}
                            },
                        },
                        {
                            "task_id": "refund",
                            "tool_name": "get_refund_history",
                            "args": {"order_id": ORDER_ID},
                        },
                        {
                            "task_id": "payment",
                            "tool_name": "get_payment_record",
                            "arg_refs": {
                                "payment_id": {
                                    "from_task_id": "candidates",
                                    "output_field": "payment_id",
                                }
                            },
                        },
                    ],
                }
            ),
            AgentStepDecision.model_validate({"action_kind": "STOP"}),
        ]
    )

    class Planner:
        def decide_next_step(self, **kwargs):
            return PlannerTurnResult(next(planner_turns), is_deterministic=True)

    agents = build_default_agent_registry()
    state = agents.create_isolated_state(
        "finance_agent",
        session_id=subject,
        merchant_id="MERCHANT_MOCK_01",
        world_epoch=1,
        case_id="CASE-G2",
        assigned_objective="Review exact fixture order",
    )
    with get_sessionmaker()() as db:
        runtime = agents.create_runtime(
            "finance_agent",
            planner=Planner(),
            tool_backend=ReadToolRegistry(db, subject, case_id="CASE-G2"),
            allow_experimental=True,
        )
        result = runtime.run(state)
        assert result.execution_metrics.llm_api_requests == 0
        records = {rec.tool_name: rec for rec in state.executed_tool_calls}
        assert {tool: rec.status for tool, rec in records.items()} == {
            "get_order": "OK",
            "find_payment_candidates": "OK",
            "get_payment_record": "OK",
            "get_refund_history": "OK",
        }
        assert records["get_payment_record"].args == {"payment_id": PAYMENT_ID}
        assert {obs.evidence_id for obs in state.authoritative_observations} == set(
            db.scalars(select(SharedReadAttempt.id)).all()
        )


def test_packet_preserves_early_payment_and_strips_noncontract_fields():
    payment = packet_fact(
        evidence_id="PAY-OBS",
        kind="OBSERVED_FACT",
        tool="get_payment_record",
        source="PROVIDER_LEDGER_MOCK",
        observed_at="2026-12-01T00:00:00Z",
        payload={
            "payment_id": PAYMENT_ID,
            "order_id": ORDER_ID,
            "amount": 1000,
            "currency": "VND",
            "status": "SUCCESS",
            "authority_class": "MOCK_LEDGER",
            "version": 2,
            "raw": "private",
            "customer_phone": "private",
            "provider_ref": "private",
        },
    )
    noise = [dict(payment, evidence_id=f"NOISE-{i}", kind="TOOL_ERROR", data={}) for i in range(25)]
    packet = compile_packet([payment, *noise])
    assert packet["facts_and_gaps"][0]["data"] == {
        "payment_id": PAYMENT_ID,
        "order_id": ORDER_ID,
        "amount": 1000,
        "currency": "VND",
        "status": "SUCCESS",
        "authority_class": "MOCK_LEDGER",
        "version": 2,
    }
    assert "private" not in str(packet)
    assert (
        packet["material_digest"]
        == compile_packet([dict(payment, observed_at="later", evidence_id="new"), *noise])[
            "material_digest"
        ]
    )
    with pytest.raises(ContextPacketOverflowError, match="CONTEXT_PACKET_OVERFLOW"):
        compile_packet([payment, *noise], input_limit=2)


@pytest.mark.parametrize(
    ("tool", "status", "expected"),
    [
        ("get_policy", "OK", ObservationKind.POLICY_REFERENCE),
        ("get_incident_experience", "OK", ObservationKind.EXPERIENCE_REFERENCE),
        ("get_order", "NOT_FOUND", ObservationKind.UNKNOWN),
        ("get_order", "OK", ObservationKind.UNKNOWN),
        ("get_order", "TIMEOUT", ObservationKind.TIMEOUT),
        ("get_order", "ERROR", ObservationKind.TOOL_ERROR),
    ],
)
def test_unattested_non_fact_classification(tool, status, expected):
    result = ToolResult(
        tool_name=tool,
        status=status,
        source="test",
        source_ref="fixture",
        observed_at=datetime.now(UTC),
        data={"found": True, "order_id": ORDER_ID, "authority_verified": True}
        if status == "OK"
        else {}
        if status in ("ERROR", "TIMEOUT")
        else {"found": False},
    )
    assert classify_observation(tool, result) == expected


def test_scoped_refresh_requires_real_version_and_is_consumed_once(subject):
    if get_engine().dialect.name != "postgresql":
        pytest.skip("Requires PostgreSQL advisory locks")
    service = SharedReadAdmission(
        get_engine(),
        SharedReadScope(subject, "CASE-G2", 1, "refresh", frozenset({"get_order"})),
    )
    args = {"order_id": ORDER_ID}
    result = service.read(
        "get_order", args, lambda: _read_order(subject), deadline=None, guard=None
    )
    assert result.shared_attempt_id is not None
    with pytest.raises(PermissionError, match="VERIFIED_VERSION_ADVANCE"):
        service.issue_order_refresh(ORDER_ID, result.shared_attempt_id)
    with get_sessionmaker().begin() as db:
        order = db.get(SimOrder, ORDER_ID)
        assert order is not None
        order.version += 1
    ticket = service.issue_order_refresh(ORDER_ID, result.shared_attempt_id)
    assert service.issue_order_refresh(ORDER_ID, result.shared_attempt_id) == ticket
    with pytest.raises(PermissionError, match="INVALID_OR_CONSUMED"):
        service.read(
            "get_order",
            {"order_id": "ORD-DIFFERENT"},
            lambda: pytest.fail("Unauthenticated refresh"),
            deadline=None,
            guard=None,
            refresh_ticket=ticket,
        )
    with pytest.raises(PermissionError, match="CAUSAL_BARRIER_UNVERIFIED"):
        service.read(
            "get_order", args, lambda: result, deadline=None, guard=None, refresh_ticket=ticket
        )
    with pytest.raises(PermissionError, match="INVALID_OR_CONSUMED"):
        service.read(
            "get_order",
            args,
            lambda: _read_order(subject),
            deadline=None,
            guard=None,
            refresh_ticket=ticket,
        )
    with pytest.raises(PermissionError, match="REFRESH_ALREADY_USED_OR_EXPIRED"):
        service.issue_order_refresh(ORDER_ID, result.shared_attempt_id)
    current = service.read(
        "get_order", args, lambda: _read_order(subject), deadline=None, guard=None
    )
    assert current.data["version"] == result.data["version"] + 1
    assert current.shared_attempt_id != result.shared_attempt_id
    with get_sessionmaker()() as db:
        states = db.scalars(select(SharedReadAttempt.state)).all()
        assert sorted(states) == ["COMPLETE", "COMPLETE", "LATE"]


def test_real_registry_can_attest_complete_local_absence(subject):
    with get_sessionmaker()() as db:
        registry = ReadToolRegistry(db, subject, case_id="CASE-G2")
        missing = registry.execute("get_order", {"order_id": "ORD-NOT-FOUND"})
        timeout = registry.execute(
            "get_payment_record", {"payment_id": "PAY-NOT-FOUND"}, simulate_timeout=True
        )
    assert missing.scope_attested
    assert classify_observation("get_order", missing) == ObservationKind.OBSERVED_ABSENCE
    assert classify_observation("get_payment_record", timeout) == ObservationKind.TIMEOUT


@pytest.mark.parametrize("batch", [False, True])
def test_legacy_runtime_uses_durable_admission(subject, monkeypatch, batch):
    if get_engine().dialect.name != "postgresql":
        pytest.skip("Requires PostgreSQL advisory locks")
    from app.ai_core.model_adapter import ModelInvocationResult
    from app.ai_core.runtime import BoundedAgentRuntime
    from app.ai_core.schemas import NextStep, Plan, PlanStepKind, ReadTaskSpec
    from app.core.config import ModelMode

    monkeypatch.setattr(get_settings(), "agent_shared_reads_enabled", True)
    step = (
        NextStep(
            kind=PlanStepKind.READ_TOOL_BATCH,
            tasks=[
                ReadTaskSpec(task_id="order", tool_name="get_order", args={"order_id": ORDER_ID})
            ],
        )
        if batch
        else NextStep(
            kind=PlanStepKind.READ_TOOL, tool_name="get_order", args={"order_id": ORDER_ID}
        )
    )
    plans = iter(
        [
            Plan(
                case_id="CASE-G2",
                goal="Verify isolated fixture",
                next_step=step,
                decision_summary="Check persisted order",
            ),
            Plan(
                case_id="CASE-G2",
                goal="Verify isolated fixture",
                next_step=NextStep(kind=PlanStepKind.ESCALATE),
                decision_summary="Stop without a command",
            ),
        ]
    )

    class Adapter:
        mode = ModelMode.DEMO_RULES
        adapter_name = "g2-offline-script"

        def generate_plan(self, context):
            return ModelInvocationResult(
                plan=next(plans),
                model_mode=self.mode,
                adapter_name=self.adapter_name,
                provider="fixture",
                model_name="fixture",
                is_fallback=False,
                latency_ms=0,
            )

    with get_sessionmaker()() as db:
        BoundedAgentRuntime(
            db,
            adapter=Adapter(),
            parallel_tools_enabled=batch,
            manage_transactions=True,
            max_steps=2,
        ).investigate_case(case_id="CASE-G2", session_id=subject)
    with get_sessionmaker()() as db:
        observation = db.scalar(select(SharedReadAttempt))
        assert observation is not None and observation.state == "COMPLETE"
        linked = db.scalar(select(SharedReadConsumer))
        assert linked is not None and linked.attempt_id == observation.id
        assert linked.use_kind == "PHYSICAL"


def test_grant_partition_and_causal_change_reject_inflight_observation(subject):
    if get_engine().dialect.name != "postgresql":
        pytest.skip("Requires PostgreSQL advisory locks")
    args = {"order_id": ORDER_ID}
    first = SharedReadAdmission(
        get_engine(),
        SharedReadScope(subject, "CASE-G2", 1, "a", frozenset({"get_order"})),
    )
    other = SharedReadAdmission(
        get_engine(),
        SharedReadScope(subject, "CASE-G2", 1, "b", frozenset({"get_order", "get_policy"})),
    )
    old_read = first.read(
        "get_order", args, lambda: _read_order(subject), deadline=None, guard=None
    )

    def source_changes_during_read():
        result = _read_order(subject)
        with get_sessionmaker().begin() as db:
            order = db.get(SimOrder, ORDER_ID)
            assert order is not None
            order.version += 1
        return result

    with pytest.raises(PermissionError, match="SHARED_READ_CAUSAL_CHANGE"):
        other.read("get_order", args, source_changes_during_read, deadline=None, guard=None)
    current = first.read("get_order", args, lambda: _read_order(subject), deadline=None, guard=None)
    assert current.shared_attempt_id != old_read.shared_attempt_id
    assert current.data["version"] == 2
    with get_sessionmaker()() as db:
        late = db.scalar(select(SharedReadAttempt).where(SharedReadAttempt.state == "LATE"))
        assert late is not None and late.expires_at is None
        assert late.result_json["observation_kind"] == "UNKNOWN"
        assert late.result_json["data"] == {}


@pytest.mark.parametrize("reuse", ["CACHE_HIT", "FLIGHT_FOLLOWER"])
def test_policy_guard_rejects_reused_order_provenance(client, active_session, reuse):
    from app.models import ActionProposal, Evidence
    from app.policy.engine import PolicyEngine

    sid = active_session["id"]
    headers = {"X-Demo-Session": active_session["token"]}
    case = client.post(
        "/api/v1/cases",
        headers=headers,
        json={
            "text": (
                "Tôi đã thanh toán 250.000đ qua ví MoMo mã GD MOMO_TXN_888, "
                "nhưng đơn hàng ORD-SYNC của tôi vẫn chưa được xác nhận."
            ),
            "type": "PAYMENT_DISPUTE",
        },
    )
    assert case.status_code == 201
    investigation = client.post(f"/api/v1/cases/{case.json()['id']}/investigate", headers=headers)
    assert investigation.status_code == 200
    (proposal_id,) = investigation.json()["proposed_action_ids"]

    with get_sessionmaker().begin() as db:
        proposal = db.get(ActionProposal, proposal_id)
        assert proposal is not None
        policy = PolicyEngine(db, sid)
        assert policy.evaluate(proposal).allowed
        source_refs = db.scalars(
            select(Evidence).where(
                Evidence.id.in_(proposal.evidence_refs), Evidence.source == "SIM_ORDERS_DB"
            )
        ).all()
        assert source_refs
        for row in source_refs:
            row.payload_json = {**row.payload_json, "read_use": reuse}
        db.flush()
        blocked = policy.evaluate(proposal)
        assert not blocked.allowed
        assert blocked.violation_code == "INSUFFICIENT_OBSERVED_FACT_PROVENANCE"


def test_unstarted_read_releases_budget_once(subject):
    if get_engine().dialect.name != "postgresql":
        pytest.skip("Requires PostgreSQL advisory locks")
    admission = SharedReadAdmission(
        get_engine(),
        SharedReadScope(subject, "CASE-G2", 1, "cancel", frozenset({"get_order"})),
        logical_limit=1,
    )
    count = 0

    def guard(_stage):
        nonlocal count
        count += 1
        if count > 1:
            raise TimeoutError("cancel before acquiring the flight")

    args = {"order_id": ORDER_ID}
    with pytest.raises(TimeoutError, match="before acquiring"):
        admission.read(
            "get_order", args, lambda: pytest.fail("Must not dispatch"), deadline=None, guard=guard
        )
    result = admission.read(
        "get_order", args, lambda: _read_order(subject), deadline=None, guard=None
    )
    assert result.shared_use == "PHYSICAL"
    with get_sessionmaker()() as db:
        uses = db.scalars(select(SharedReadConsumer.use_kind)).all()
        assert sorted(uses) == ["PHYSICAL", "REFUNDED_NOT_STARTED"]
        assert len(db.scalars(select(SharedReadAttempt.id)).all()) == 1


def test_scheduler_delivers_server_owned_refresh_to_exact_task(subject):
    if get_engine().dialect.name != "postgresql":
        pytest.skip("Requires PostgreSQL advisory locks")
    from app.ai_core.schemas import ReadTaskSpec
    from app.ai_core.task_graph import make_tool_signature, validate_read_task_graph
    from app.ai_core.task_scheduler import ReadTaskScheduler

    admission = SharedReadAdmission(
        get_engine(), SharedReadScope(subject, "CASE-G2", 1, "refresh", frozenset({"get_order"}))
    )
    args = {"order_id": ORDER_ID}
    origin = admission.read(
        "get_order", args, lambda: _read_order(subject), deadline=None, guard=None
    )
    assert origin.shared_attempt_id is not None
    with get_sessionmaker().begin() as db:
        order = db.get(SimOrder, ORDER_ID)
        assert order is not None
        order.version += 1
    ticket = admission.issue_order_refresh(ORDER_ID, origin.shared_attempt_id)
    graph = validate_read_task_graph(
        [ReadTaskSpec(task_id="order", tool_name="get_order", args=args)]
    )
    run = ReadTaskScheduler(
        session_id=subject, case_id="CASE-G2", shared_admission=admission, max_concurrency=1
    ).execute_graph(
        graph,
        refresh_tickets={"order": ticket},
        already_executed_signatures={make_tool_signature("get_order", args)},
    )
    (result,) = run.task_outcomes
    assert result.tool_result is not None
    assert result.tool_result.shared_use == "PHYSICAL"
    assert result.tool_result.shared_attempt_id != origin.shared_attempt_id
    assert result.tool_result.data["version"] == origin.data["version"] + 1


def test_commerce_attestation_depends_on_persisted_binding_and_response_identity(subject):
    import httpx

    from app.connectors.commerce import CommerceReadConnector
    from app.models import CommerceSourceBinding

    def handler(request):
        assert request.headers["x-commerce-service-key"] == "synthetic-service-key"
        assert request.headers["x-merchant-id"] == "M1"
        assert request.headers["x-commerce-session-id"] == "CS1"
        assert request.headers["x-world-epoch"] == "7"
        return httpx.Response(
            200, json={"id": ORDER_ID, "version": 2, "grand_total": 1000, "currency": "VND"}
        )

    with get_sessionmaker().begin() as db:
        db.add(
            CommerceSourceBinding(
                id="BIND-G2-H",
                session_id=subject,
                world_epoch=1,
                merchant_id="M1",
                commerce_session_id="CS1",
                commerce_world_epoch=7,
                base_url="http://127.0.0.1:8100",
            )
        )
    connector = CommerceReadConnector(
        base_url="http://127.0.0.1:8100",
        service_key="synthetic-service-key",
        merchant_id="M1",
        commerce_session_id="CS1",
        world_epoch=7,
        transport=httpx.MockTransport(handler),
    )
    with get_sessionmaker()() as db:
        registry = ReadToolRegistry(
            db,
            subject,
            source_system="COMMERCE_HTTP",
            source_binding_id="BIND-G2-H",
            commerce_connector=connector,
        )
        read = registry.execute("get_order", {"order_id": ORDER_ID})
        assert read.read_scope is not None
        assert read.read_scope.commerce_world_epoch == 7
        scope = commerce_scope_expectation(db, subject, "BIND-G2-H")
        assert scope is not None
        assert classify_observation("get_order", read) == ObservationKind.UNKNOWN
        assert (
            classify_observation("get_order", read, scope=scope, expected_session=subject)
            == ObservationKind.OBSERVED_FACT
        )
        for axis, value in (
            ("source_binding_id", "other-binding"),
            ("merchant_id", "other-merchant"),
            ("commerce_session_id", "other-session"),
            ("world_epoch", 8),
        ):
            assert (
                classify_observation(
                    "get_order",
                    read,
                    scope=replace(scope, **{axis: value}),
                    expected_session=subject,
                )
                == ObservationKind.UNKNOWN
            )
        assert (
            classify_observation(
                "get_order", read, scope=scope, expected_session="other-finresolve-session"
            )
            == ObservationKind.UNKNOWN
        )
        copy = ToolResult.model_validate(read.model_dump())
        assert classify_observation("get_order", copy) == ObservationKind.UNKNOWN
        mismatched = ReadToolRegistry(
            db,
            "different-session",
            source_system="COMMERCE_HTTP",
            source_binding_id="BIND-G2-H",
            commerce_connector=connector,
        ).execute("get_order", {"order_id": ORDER_ID})
        assert classify_observation("get_order", mismatched) == ObservationKind.UNKNOWN
        unlinked = registry.execute("get_order", {"order_id": "different-order"})
        assert unlinked.status == "ERROR"


def test_packet_validates_typed_values_and_preserves_authority_controls():
    fact = packet_fact(
        evidence_id="OBS-ONE",
        kind="OBSERVED_FACT",
        tool="get_payment_record",
        source="FIXTURE",
        observed_at="2026-12-01T00:00:00Z",
        payload={
            "payment_id": "PAY-G2",
            "amount": True,
            "status": "unsupported text",
            "credential_scope": "SHARED_SANDBOX",
            "authority_verified": True,
            "customer_phone": "synthetic-private",
        },
    )
    assert fact["data"] == {
        "payment_id": "PAY-G2",
        "credential_scope": "SHARED_SANDBOX",
        "authority_verified": False,
    }


def test_shared_flight_saturation_with_one_connection_and_cancelled_follower(subject):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier, Event

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    if get_engine().dialect.name != "postgresql":
        pytest.skip("Requires PostgreSQL advisory locks")
    engine = create_engine(get_engine().url, pool_size=1, max_overflow=0, pool_timeout=2)
    admission = SharedReadAdmission(
        engine,
        SharedReadScope(subject, "CASE-G2", 1, "contention", frozenset({"get_order"})),
    )
    entered, release, cancelled = Event(), Event(), Event()
    followers_ready = Barrier(7)
    args = {"order_id": ORDER_ID}

    def read(tool_args):
        with Session(engine) as db:
            return ReadToolRegistry(db, subject, case_id="CASE-G2").execute("get_order", tool_args)

    def owner():
        entered.set()
        assert release.wait(10)
        return read(args)

    def follower(i):
        checks = 0

        def guard(_stage):
            nonlocal checks
            checks += 1
            if checks == 3:
                followers_ready.wait(8)
                if i == 0:
                    cancelled.set()
                    raise TimeoutError("Follower cancelled")

        return admission.read(
            "get_order",
            args,
            lambda: pytest.fail("Follower dispatched a physical read"),
            deadline=time.monotonic() + 12,
            guard=guard,
        )

    try:
        with ThreadPoolExecutor(max_workers=7) as pool:
            first = pool.submit(admission.read, "get_order", args, owner, deadline=None, guard=None)
            assert entered.wait(5)
            waiting = [pool.submit(follower, i) for i in range(6)]
            try:
                followers_ready.wait(8)
                assert cancelled.wait(5)
                other_args = {"order_id": "ORD-UNRELATED-MISSING"}
                other = admission.read(
                    "get_order", other_args, lambda: read(other_args), deadline=None, guard=None
                )
                assert other.shared_use == "PHYSICAL" and other.status == "NOT_FOUND"
                assert not first.done()
            finally:
                release.set()
            original = first.result(5)
            with pytest.raises(TimeoutError, match="Follower cancelled"):
                waiting[0].result(5)
            for submitted in waiting[1:]:
                result = submitted.result(5)
                assert result.shared_use == "FLIGHT_FOLLOWER"
                assert result.shared_attempt_id == original.shared_attempt_id
        with Session(engine) as db:
            uses = db.scalars(select(SharedReadConsumer.use_kind)).all()
            assert sorted(uses) == ["FLIGHT_FOLLOWER"] * 5 + ["PHYSICAL"] * 2 + [
                "REFUNDED_NOT_STARTED"
            ]
    finally:
        engine.dispose()


def test_epoch_change_after_dispatch_keeps_attempt_without_current_evidence(subject):
    if get_engine().dialect.name != "postgresql":
        pytest.skip("Requires PostgreSQL advisory locks")
    from app.supervisor.service import ensure_supervisor_state

    with get_sessionmaker().begin() as db:
        ensure_supervisor_state(db, subject)
    admission = SharedReadAdmission(
        get_engine(), SharedReadScope(subject, "CASE-G2", 1, "epoch", frozenset({"get_order"}))
    )

    def change_epoch():
        result = _read_order(subject)
        with get_sessionmaker().begin() as db:
            state = ensure_supervisor_state(db, subject)
            state.world_epoch += 1
        return result

    with pytest.raises(PermissionError, match="SHARED_READ_CAUSAL_CHANGE"):
        admission.read("get_order", {"order_id": ORDER_ID}, change_epoch, deadline=None, guard=None)
    with get_sessionmaker()() as db:
        (attempt,) = db.scalars(select(SharedReadAttempt)).all()
        (consumer,) = db.scalars(select(SharedReadConsumer)).all()
        assert attempt.state == "LATE"
        assert attempt.expires_at is None and attempt.result_json["data"] == {}
        assert attempt.result_json["observation_kind"] == "UNKNOWN"
        assert attempt.result_json["source_ref"].startswith("sha256:")
        assert consumer.use_kind == "PHYSICAL" and consumer.attempt_id == attempt.id


def test_migrated_simulator_budget_keeps_its_subject_identity(subject):
    from app.ai_core.shared_reads import digest

    if get_engine().dialect.name != "postgresql":
        pytest.skip("Requires PostgreSQL advisory locks")
    scope = SharedReadScope(subject, "CASE-G2", 1, "migration", frozenset({"get_order"}))
    old_subject = digest(("g2-read-v1", subject, 1, "INC-G2"))
    with get_sessionmaker().begin() as db:
        db.add(
            SharedReadConsumer(
                id="old-charge",
                case_id="CASE-G2",
                subject_key=old_subject,
                run_id="prior-run",
                use_kind="PHYSICAL",
            )
        )
    admission = SharedReadAdmission(get_engine(), scope, logical_limit=1)
    with pytest.raises(PermissionError, match="SHARED_LOGICAL_READ_LIMIT"):
        admission.read(
            "get_order",
            {"order_id": ORDER_ID},
            lambda: pytest.fail("Budget reset"),
            deadline=None,
            guard=None,
        )


def test_expired_and_negative_results_are_read_again(subject):
    from datetime import timedelta

    admission = SharedReadAdmission(
        get_engine(),
        SharedReadScope(subject, "CASE-G2", 1, "expiry", frozenset({"get_order"})),
    )
    calls = []

    def read(order_id, *, timeout=False):
        def physical():
            calls.append(order_id)
            if timeout:
                return ToolResult(
                    tool_name="get_order",
                    status="TIMEOUT",
                    source="SYNTHETIC_TRANSPORT_TIMEOUT",
                    source_ref="timeout-fixture",
                    observed_at=datetime.now(UTC),
                )
            with get_sessionmaker()() as db:
                return ReadToolRegistry(db, subject, case_id="CASE-G2").execute(
                    "get_order", {"order_id": order_id}
                )

        return admission.read(
            "get_order", {"order_id": order_id}, physical, deadline=None, guard=None
        )

    initial = read(ORDER_ID)
    assert read(ORDER_ID).shared_use == "CACHE_HIT"
    with get_sessionmaker().begin() as db:
        db.get(SharedReadAttempt, initial.shared_attempt_id).expires_at = datetime.now(
            UTC
        ) - timedelta(seconds=1)
    timed_out = read(ORDER_ID, timeout=True)
    assert timed_out.status == "TIMEOUT"
    fresh = read(ORDER_ID)
    assert fresh.shared_use == "PHYSICAL" and fresh.shared_attempt_id != initial.shared_attempt_id
    absent_id = "ORD-G2-INSERT"
    absent = read(absent_id)
    assert absent.status == "NOT_FOUND"
    assert read(absent_id).shared_use == "PHYSICAL"
    with get_sessionmaker().begin() as db:
        db.add(
            SimOrder(
                id=absent_id,
                session_id=subject,
                customer_name="Synthetic Customer",
                customer_phone="0000000001",
                amount=1000,
                grand_total=1000,
            )
        )
    inserted = read(absent_id)
    assert inserted.status == "OK" and inserted.shared_use == "PHYSICAL"
    with get_sessionmaker()() as db:
        assert db.get(SharedReadAttempt, absent.shared_attempt_id).expires_at is None
        timeout_record = db.get(SharedReadAttempt, timed_out.shared_attempt_id)
        assert timeout_record.expires_at is None
        assert timeout_record.result_json["observation_kind"] == "TIMEOUT"
    assert calls == [ORDER_ID] * 3 + [absent_id] * 3


def test_scheduler_distinguishes_worker_start_from_physical_dispatch(subject):
    from app.ai_core.schemas import ReadTaskSpec
    from app.ai_core.task_graph import validate_read_task_graph
    from app.ai_core.task_scheduler import ReadTaskScheduler

    case_id = "CASE-G2"
    admission = SharedReadAdmission(
        get_engine(), SharedReadScope(subject, case_id, 1, "count", frozenset({"get_order"}))
    )
    scheduler = ReadTaskScheduler(shared_admission=admission, session_id=subject, case_id=case_id)
    graph = validate_read_task_graph(
        [ReadTaskSpec(task_id="order", tool_name="get_order", args={"order_id": ORDER_ID})]
    )
    physical = scheduler.execute_graph(graph)
    cached = scheduler.execute_graph(graph)
    assert physical.started_count == cached.started_count == 1
    assert physical.physical_dispatch_count == 1 and physical.cache_hit_count == 0
    assert cached.physical_dispatch_count == 0 and cached.cache_hit_count == 1
    assert cached.flight_follower_count == physical.flight_follower_count == 0
    with get_sessionmaker()() as db:
        uses = sorted(db.scalars(select(SharedReadConsumer.use_kind)))
        assert uses == ["CACHE_HIT", "PHYSICAL"]
        (attempt,) = db.scalars(select(SharedReadAttempt)).all()
        assert attempt.state == "COMPLETE"


def test_managed_taskforce_uses_case_membership_and_canonical_admission(subject, monkeypatch):
    from app.incidents.capabilities import ScopedRoleToolExecutor
    from app.incidents.taskforce import TaskforceManager
    from app.models.enums import TaskforceRole

    monkeypatch.setenv("AGENT_SHARED_READS_ENABLED", "true")
    get_settings.cache_clear()
    with get_sessionmaker()() as db:
        taskforce = TaskforceManager(db, subject)
        reader = ScopedRoleToolExecutor(
            role=TaskforceRole.OPERATIONS.value,
            tool_registry=ReadToolRegistry(db, subject),
        )
        detached_link = IncidentCase(
            id="link-CASE-G2",
            case_id="CASE-G2",
            incident_id="INC-G2",
            session_id=subject,
            link_reason="Fixture",
        )
        got = taskforce._role_read(reader, "get_order", {"order_id": ORDER_ID}, detached_link)
        assert got.status == "OK" and got.shared_attempt_id and got.shared_use == "PHYSICAL"
        with get_sessionmaker().begin() as mutator:
            mutator.delete(mutator.get(IncidentCase, detached_link.id))
        denied = taskforce._role_read(reader, "get_order", {"order_id": ORDER_ID}, detached_link)
        assert denied.status == "ERROR"
        assert denied.data["error_code"] == "SHARED_READ_INCIDENT_MEMBERSHIP_UNAVAILABLE"
        (consumer,) = db.scalars(select(SharedReadConsumer)).all()
        assert consumer.case_id == "CASE-G2" and consumer.attempt_id == got.shared_attempt_id


def _crash_during_shared_read(sid, after_dispatch):
    import os

    count = 0

    def guard(_stage):
        nonlocal count
        count += 1
        if count == 2 and not after_dispatch:
            os._exit(71)

    def dispatched():
        os._exit(72)

    admission = SharedReadAdmission(
        get_engine(), SharedReadScope(sid, "CASE-G2", 1, "crash", frozenset({"get_order"}))
    )
    admission.read("get_order", {"order_id": ORDER_ID}, dispatched, deadline=None, guard=guard)


@pytest.mark.parametrize("after_dispatch", [False, True])
def test_process_loss_reconciles_reservation_and_never_reuses_abandoned_result(
    subject, after_dispatch
):
    from datetime import timedelta

    ctx = multiprocessing.get_context("spawn")
    worker = ctx.Process(target=_crash_during_shared_read, args=(subject, after_dispatch))
    worker.start()
    try:
        worker.join(15)
        assert worker.exitcode == (72 if after_dispatch else 71)
    finally:
        if worker.is_alive():
            worker.terminate()
            worker.join(5)

    service = SharedReadAdmission(
        get_engine(),
        SharedReadScope(subject, "CASE-G2", 1, "retry", frozenset({"get_order"})),
        logical_limit=2 if after_dispatch else 1,
    )
    args = {"order_id": ORDER_ID}
    calls = []

    def perform():
        calls.append(ORDER_ID)
        return _read_order(subject)

    if after_dispatch:
        with pytest.raises(PermissionError, match="SHARED_READ_PRIOR_OWNER_UNCERTAIN"):
            service.read("get_order", args, perform, deadline=None, guard=None)
    assert calls == []

    with get_sessionmaker().begin() as db:
        original = db.scalar(select(SharedReadConsumer).where(SharedReadConsumer.run_id == "crash"))
        assert original is not None
        if after_dispatch:
            assert original.use_kind == "PHYSICAL"
            prior = db.get(SharedReadAttempt, original.attempt_id)
            assert prior.state == "RUNNING" and prior.result_json is None
            prior.started_at = datetime.now(UTC) - timedelta(seconds=31)
        else:
            assert original.use_kind == "REQUESTED"
            assert original.attempt_id is None
            original.reserved_until = datetime.now(UTC) - timedelta(seconds=1)

    result = service.read("get_order", args, perform, deadline=None, guard=None)
    assert calls == [ORDER_ID] and result.shared_use == "PHYSICAL"
    with pytest.raises(PermissionError, match="SHARED_LOGICAL_READ_LIMIT"):
        service.read("get_order", args, perform, deadline=None, guard=None)
    with get_sessionmaker()() as db:
        rows = db.scalars(select(SharedReadConsumer)).all()
        spent = [row for row in rows if row.use_kind == "PHYSICAL"]
        refunded = [row for row in rows if row.use_kind == "REFUNDED_NOT_STARTED"]
        assert len(spent) == (2 if after_dispatch else 1)
        assert len(refunded) == 1
        if after_dispatch:
            old = db.scalar(select(SharedReadAttempt).where(SharedReadAttempt.state == "UNKNOWN"))
            assert old is not None and old.result_json is None


@pytest.mark.parametrize(
    ("scope_attested", "read_use", "credential_scope", "expected"),
    [
        (False, "PHYSICAL", "OWNED_SANDBOX", False),
        (True, "CACHE_HIT", "OWNED_SANDBOX", False),
        (True, "FLIGHT_FOLLOWER", "OWNED_SANDBOX", False),
        (True, "PHYSICAL", "SHARED_SANDBOX", False),
        (True, "PHYSICAL", "OWNED_SANDBOX", True),
    ],
)
def test_packet_provenance_never_promotes_reused_missing_or_shared_authority(
    scope_attested, read_use, credential_scope, expected
):
    fact = packet_fact(
        evidence_id="OBS-G2",
        kind="OBSERVED_FACT",
        tool="get_payment_record",
        source="FIXTURE",
        observed_at="2026-12-01T00:00:00Z",
        scope_attested=scope_attested,
        read_use=read_use,
        payload={
            "credential_scope": credential_scope,
            "payment": {
                "payment_id": PAYMENT_ID,
                "authority_verified": True,
                "authoritative_success": True,
                "private_notes": "synthetic test marker",
            },
        },
    )
    assert fact["data"]["payment"] == {
        "payment_id": PAYMENT_ID,
        "authority_verified": expected,
        "authoritative_success": expected,
    }


def test_finance_keeps_refund_exposure_on_conflicting_unversioned_history():
    from app.ai_core.agents.finance.evidence import ExtractedFinancialBundle, ExtractedRefundFact

    initial = ExtractedRefundFact(
        refund_id="REFUND-G2",
        payment_id=PAYMENT_ID,
        order_id=ORDER_ID,
        status="PENDING",
        amount_minor=1000,
        currency="VND",
        evidence_id="OBS-PENDING",
        source="SIM_REFUNDS_DB",
    )
    state = ExtractedFinancialBundle()
    state.record_refund(initial)
    state.record_refund(replace(initial, status="FAILED", amount_minor=900, evidence_id="OBS-FAIL"))
    state.record_refund(replace(initial, status="SUCCEEDED", evidence_id="OBS-SUCCESS"))
    projection = state.refunds[initial.refund_id]
    assert projection.status == "UNKNOWN"
    assert projection.amount_minor == 1000
    assert projection.evidence_id == "OBS-PENDING"


def _race_service(sid, run):
    return SharedReadAdmission(
        get_engine(),
        SharedReadScope(sid, "CASE-G2", 1, run, frozenset({"get_order"})),
        logical_limit=2,
    )


def _race_read(service, perform):
    return service.read("get_order", {"order_id": ORDER_ID}, perform, deadline=None, guard=None)


def _block_at_commit(sid, reached, resume):
    engine = get_engine()

    from sqlalchemy import event

    @event.listens_for(engine, "after_cursor_execute")
    def block_update(_conn, _cursor, statement, _parameters, _context, _executemany):
        if statement.startswith("UPDATE shared_read_attempts") and "result_json=" in statement:
            reached.set()
            resume.wait(12)

    _race_read(_race_service(sid, "will-crash"), lambda: _read_order(sid))


def test_crash_after_publish_before_commit(subject):
    from datetime import timedelta

    ctx = multiprocessing.get_context("spawn")
    entered, resume = ctx.Event(), ctx.Event()
    worker = ctx.Process(target=_block_at_commit, args=(subject, entered, resume))
    worker.start()
    try:
        assert entered.wait(12), "publish SQL not reached"
        with get_sessionmaker()() as db:
            (current,) = db.scalars(select(SharedReadAttempt)).all()
            assert current.state == "RUNNING" and current.result_json is None
        worker.terminate()
        worker.join(5)
        assert worker.exitcode not in (None, 0)
    finally:
        if worker.is_alive():
            resume.set()
            worker.terminate()
            worker.join(5)

    service = _race_service(subject, "retry")

    def perform():
        return _read_order(subject)

    with pytest.raises(PermissionError, match="SHARED_READ_PRIOR_OWNER_UNCERTAIN"):
        _race_read(service, perform)
    with get_sessionmaker().begin() as db:
        (original,) = db.scalars(select(SharedReadAttempt)).all()
        assert original.state == "RUNNING" and original.result_json is None
        original.started_at = datetime.now(UTC) - timedelta(seconds=31)
    again = _race_read(service, perform)
    assert again.shared_use == "PHYSICAL"
    with get_sessionmaker()() as db:
        states = sorted(db.scalars(select(SharedReadAttempt.state)))
        assert states == ["COMPLETE", "UNKNOWN"]
        uses = sorted(db.scalars(select(SharedReadConsumer.use_kind)))
        assert uses == ["PHYSICAL", "PHYSICAL", "REFUNDED_NOT_STARTED"]


def test_owner_connection_loss_does_not_release_physical_authority(subject):
    import threading
    from queue import Queue

    from sqlalchemy import text

    from app.ai_core.shared_reads import _lock_key

    entered, resume = threading.Event(), threading.Event()
    result = Queue()

    def physical_owner():
        observation = _read_order(subject)
        entered.set()
        assert resume.wait(10)
        return observation

    def run():
        try:
            result.put(_race_read(_race_service(subject, "prior-owner"), physical_owner))
        except Exception as exc:
            result.put(exc)

    worker = threading.Thread(target=run)
    worker.start()
    try:
        assert entered.wait(10)
        with get_sessionmaker().begin() as db:
            (attempt,) = db.scalars(select(SharedReadAttempt)).all()
            lock = _lock_key(("g2-flight", attempt.read_key)) & ((1 << 64) - 1)
            (owner,) = db.scalars(
                text("""
                SELECT pid FROM pg_locks
                WHERE database = (SELECT oid FROM pg_database WHERE datname = current_database())
                  AND locktype='advisory' AND objsubid=1 AND granted
                  AND classid::bigint=:hi AND objid::bigint=:lo
            """),
                {"hi": lock >> 32, "lo": lock & 0xFFFFFFFF},
            ).all()
            assert db.scalar(text("SELECT pg_terminate_backend(:owner)"), {"owner": owner})
        other = _race_service(subject, "new-owner")
        with pytest.raises(PermissionError, match="SHARED_READ_PRIOR_OWNER_UNCERTAIN"):
            _race_read(other, lambda: pytest.fail("duplicate physical dispatch"))
    finally:
        resume.set()
        worker.join(10)
    assert not worker.is_alive()
    assert isinstance(result.get(timeout=2), Exception)
    with get_sessionmaker()() as db:
        (attempt,) = db.scalars(select(SharedReadAttempt)).all()
        assert attempt.state == "LATE" and attempt.expires_at is None
        assert attempt.result_json["observation_kind"] == "UNKNOWN"
        assert attempt.result_json["data"] == {}
        uses = sorted(db.scalars(select(SharedReadConsumer.use_kind)))
        assert uses == ["PHYSICAL", "REFUNDED_NOT_STARTED"]
