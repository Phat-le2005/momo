"""Offline G2 fixtures using the application dispatcher and PostgreSQL."""

import multiprocessing
import time
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.ai_core.agents.registry import build_default_agent_registry
from app.ai_core.agents.runtime import PlannerTurnResult
from app.ai_core.agents.schemas import AgentStepDecision
from app.ai_core.context_packet import ContextPacketOverflowError, compile_packet, packet_fact
from app.ai_core.observation import ObservationKind, classify_observation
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

    checks = 0

    def guard(_stage):
        nonlocal checks
        checks += 1
        if checks >= 2:
            ready.set()

    try:
        result = service.read(
            "get_order",
            {"order_id": ORDER_ID},
            perform,
            deadline=time.monotonic() + 24,
            guard=guard,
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
        data={} if status in ("ERROR", "TIMEOUT") else {"found": False},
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
        assert late is not None and late.result_json is None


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
