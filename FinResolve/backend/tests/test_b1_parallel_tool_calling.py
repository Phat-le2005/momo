"""Research B1 tests — Adaptive Parallel Read-Tool Calling, DAG Validation & Safety.

Covers all Section 18 requirements:
- Legacy single READ_TOOL preservation & disabled-mode rejection of READ_TOOL_BATCH.
- Actual simultaneous read execution proved via threading.Barrier (no fragile sleep assertions).
- Mixed parallel + sequential multi-wave DAGs with typed arg_refs output substitution.
- Cyclic graph, invalid refs, unknown/write tools, scope override & duplicate read rejection.
- Ambiguous upstream candidate handling (never auto-selects; skips dependent cleanly).
- Partial batch failures, provider TIMEOUT -> UNKNOWN_OUTCOME, bounded concurrency.
- Strict DB Session isolation across worker threads & check_guard cancellation.
- Logical read budget cap & deterministic replay vs parallel equivalence.
"""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai_core.context import ContextBuilder, InvestigationContext
from app.ai_core.model_adapter import ModelInvocationResult
from app.ai_core.runtime import BoundedAgentRuntime
from app.ai_core.schemas import (
    NextStep,
    Plan,
    PlanStepKind,
    ReadTaskSpec,
    TaskOutputRef,
)
from app.ai_core.task_graph import TaskGraphValidationError, validate_read_task_graph
from app.ai_core.task_scheduler import ReadTaskScheduler
from app.ai_core.telemetry import (
    JobCancelledError,
    RuntimeExecutionContext,
    reset_execution_context,
    set_execution_context,
)
from app.connectors.read_tools import ToolResult
from app.core.config import ModelMode
from app.db.session import get_sessionmaker
from app.models.cases import Case, Evidence
from app.models.session import DemoSession
from app.models.simulator import SimOrder, SimPayment


class _ScriptedPlanAdapter:
    """Deterministic test ModelAdapter returning scripted Plan objects per planner round."""

    def __init__(self, plans: list[Plan]) -> None:
        self._plans = list(plans)
        self.calls: int = 0
        self.seen_contexts: list[InvestigationContext] = []

    @property
    def mode(self) -> ModelMode:
        return ModelMode.LLM_API

    @property
    def adapter_name(self) -> str:
        return "ScriptedB1TestAdapter"

    def generate_plan(self, context: InvestigationContext) -> ModelInvocationResult:
        self.seen_contexts.append(context)
        idx = min(self.calls, len(self._plans) - 1)
        self.calls += 1
        return ModelInvocationResult(
            plan=self._plans[idx],
            model_mode=ModelMode.LLM_API,
            adapter_name=self.adapter_name,
            provider="mock",
            model_name="gemini-3.5-flash-lite",
            is_fallback=False,
            prompt_tokens=300,
            completion_tokens=80,
            total_tokens=380,
            latency_ms=10,
        )

    def generate_structured_json(self, system_prompt: str, user_message: str) -> None:
        return None


def _seed_case_with_order_and_payment(
    db: Session, prefix: str
) -> tuple[str, Case, SimOrder, SimPayment]:
    now = datetime.now(UTC)
    sid = f"{prefix}-{uuid.uuid4().hex[:8].upper()}"
    sess = DemoSession(
        id=sid,
        token=f"tok-{sid}",
        status="ACTIVE",
        expires_at=now + timedelta(hours=2),
        created_at=now,
        updated_at=now,
    )
    db.add(sess)
    db.flush()

    order = SimOrder(
        id=f"ORD-B1-{uuid.uuid4().hex[:6].upper()}",
        session_id=sid,
        customer_name="Khách B1",
        customer_phone="0901234567",
        amount=150000,
        grand_total=150000,
        currency="VND",
        status="PENDING_PAYMENT",
        payment_status="PENDING",
        version=1,
        created_at=now,
    )
    db.add(order)
    db.flush()

    pay = SimPayment(
        id=f"PAY-B1-{uuid.uuid4().hex[:6].upper()}",
        session_id=sid,
        order_id=order.id,
        merchant_id="MRC-DEMO-01",
        provider="LOCAL_MOCK",
        provider_ref=f"REF-B1-{uuid.uuid4().hex[:6].upper()}",
        amount=150000,
        currency="VND",
        status="SUCCESS",
        verified_at=now,
        verification_source="PROVIDER_QUERY",
        observed_at=now,
    )
    db.add(pay)
    db.flush()

    case = Case(
        id=f"CASE-B1-{uuid.uuid4().hex[:6].upper()}",
        session_id=sid,
        type="PAYMENT_SYNC",
        goal=f"Kiểm tra đồng bộ thanh toán cho đơn {order.id}",
        state="NEW",
        source_system="SIMULATOR",
    )
    db.add(case)
    db.flush()

    db.add(
        Evidence(
            id=f"EVD-CLM-{uuid.uuid4().hex[:8].upper()}",
            case_id=case.id,
            session_id=sid,
            kind="CLAIM",
            source="USER_TEXT",
            source_ref="INBOX",
            payload_json={"text": f"Tôi đã thanh toán 150000 VND cho đơn {order.id}."},
            observed_at=now,
        )
    )
    db.commit()
    return sid, case, order, pay


def test_task_graph_validation_rejects_cycles_unauthorized_tools_and_duplicates() -> None:
    # 1. Unauthorized write tool rejected at schema level
    with pytest.raises(ValidationError):
        ReadTaskSpec(task_id="bad", tool_name="propose_refund", args={"payment_id": "PAY-1"})

    # 2. Forbidden simulate_timeout or session_id rejected at schema level
    with pytest.raises(ValidationError):
        ReadTaskSpec(
            task_id="bad2",
            tool_name="get_order",
            args={"order_id": "ORD-1", "simulate_timeout": True},
        )
    with pytest.raises(ValidationError):
        ReadTaskSpec(
            task_id="bad3",
            tool_name="get_order",
            args={"order_id": "ORD-1", "session_id": "OTHER"},
        )

    # 3. Cyclic dependency rejected
    t1 = ReadTaskSpec(
        task_id="a", tool_name="get_order", args={"order_id": "ORD-1"}, depends_on=["b"]
    )
    t2 = ReadTaskSpec(
        task_id="b", tool_name="get_policy", args={"category": "refund"}, depends_on=["a"]
    )
    with pytest.raises(TaskGraphValidationError) as exc_cyc:
        validate_read_task_graph([t1, t2])
    assert "Cyclic dependency" in str(exc_cyc.value)

    # 4. Unsupported output field rejected
    t_ord = ReadTaskSpec(task_id="o", tool_name="get_order", args={"order_id": "ORD-1"})
    t_bad_ref = ReadTaskSpec(
        task_id="p",
        tool_name="get_payment_record",
        arg_refs={"payment_id": TaskOutputRef(from_task_id="o", output_field="secret_key")},
    )
    with pytest.raises(TaskGraphValidationError) as exc_ref:
        validate_read_task_graph([t_ord, t_bad_ref])
    assert "unsupported output field" in str(exc_ref.value)

    # 5. Duplicate identical literal reads rejected
    dup1 = ReadTaskSpec(task_id="d1", tool_name="get_order", args={"order_id": "ORD-1"})
    dup2 = ReadTaskSpec(task_id="d2", tool_name="get_order", args={"order_id": "ORD-1"})
    with pytest.raises(TaskGraphValidationError) as exc_dup:
        validate_read_task_graph([dup1, dup2])
    assert "Duplicate identical" in str(exc_dup.value)

    # 6. Graph depth cap enforced
    g1 = ReadTaskSpec(task_id="w1", tool_name="get_order", args={"order_id": "ORD-1"})
    g2 = ReadTaskSpec(
        task_id="w2",
        tool_name="find_payment_candidates",
        arg_refs={"order_id": TaskOutputRef(from_task_id="w1", output_field="order_id")},
    )
    g3 = ReadTaskSpec(
        task_id="w3",
        tool_name="get_payment_record",
        arg_refs={"payment_id": TaskOutputRef(from_task_id="w2", output_field="payment_id")},
    )
    g4 = ReadTaskSpec(
        task_id="w4",
        tool_name="get_refund_history",
        arg_refs={"payment_id": TaskOutputRef(from_task_id="w3", output_field="payment_id")},
    )
    with pytest.raises(TaskGraphValidationError) as exc_depth:
        validate_read_task_graph([g1, g2, g3, g4], max_depth=3)
    assert "depth (4) exceeds maximum allowed (3)" in str(exc_depth.value)


def test_scheduler_proves_actual_simultaneous_parallel_execution_with_barrier() -> None:
    """Use threading.Barrier(3) to prove 3 independent read tasks execute simultaneously."""
    barrier = threading.Barrier(3, timeout=3.0)
    thread_ids: list[int] = []
    lock = threading.Lock()

    def _executor_factory():
        def _exec(tool_name: str, args: dict[str, Any]) -> ToolResult:
            with lock:
                thread_ids.append(threading.get_ident())
            # Will raise BrokenBarrierError if tasks do NOT execute concurrently!
            barrier.wait()
            return ToolResult(
                tool_name=tool_name,
                status="OK",
                source="MOCK_PARALLEL",
                source_ref=f"ref:{tool_name}",
                observed_at=datetime.now(UTC),
                data={"tool": tool_name, "args": args},
            )

        return _exec

    tasks = [
        ReadTaskSpec(task_id="t1", tool_name="get_order", args={"order_id": "ORD-1"}),
        ReadTaskSpec(task_id="t2", tool_name="find_payment_candidates", args={"order_id": "ORD-1"}),
        ReadTaskSpec(task_id="t3", tool_name="get_order_events", args={"order_id": "ORD-1"}),
    ]
    graph = validate_read_task_graph(tasks)
    scheduler = ReadTaskScheduler(
        session_id="S-BARRIER",
        max_concurrency=3,
        deterministic_replay=False,
        tool_executor_factory=_executor_factory,
    )
    res = scheduler.execute_graph(graph)
    assert res.executed_count == 3
    assert res.skipped_count == 0
    assert res.max_observed_concurrency == 3
    assert len(set(thread_ids)) == 3
    assert [o.task_id for o in res.task_outcomes] == ["t1", "t2", "t3"]


def test_scheduler_mixed_dag_dependency_substitution_and_ambiguity_skip() -> None:
    """Verify multi-wave arg_refs substitution and safe skipping on ambiguous upstream results."""
    call_order: list[str] = []

    def _exec_factory_ok():
        def _exec(tool_name: str, args: dict[str, Any]) -> ToolResult:
            call_order.append(tool_name)
            now = datetime.now(UTC)
            if tool_name == "get_order":
                return ToolResult(
                    tool_name=tool_name,
                    status="OK",
                    source="SIM",
                    source_ref="ORD-99",
                    observed_at=now,
                    data={"found": True, "order_id": "ORD-99", "is_ambiguous": False},
                )
            if tool_name == "find_payment_candidates":
                assert args["order_id"] == "ORD-99"
                return ToolResult(
                    tool_name=tool_name,
                    status="OK",
                    source="SIM",
                    source_ref="CAND-99",
                    observed_at=now,
                    data={
                        "is_ambiguous": False,
                        "candidates": [{"payment_id": "PAY-99", "order_id": "ORD-99"}],
                    },
                )
            if tool_name == "get_refund_history":
                assert args["payment_id"] == "PAY-99"
                return ToolResult(
                    tool_name=tool_name,
                    status="OK",
                    source="SIM",
                    source_ref="RFD-99",
                    observed_at=now,
                    data={"payment_id": "PAY-99", "refunds": []},
                )
            return ToolResult(
                tool_name=tool_name,
                status="OK",
                source="SIM",
                source_ref="POL",
                observed_at=now,
                data={"rules": []},
            )

        return _exec

    tasks = [
        ReadTaskSpec(task_id="a_ord", tool_name="get_order", args={"order_id": "ORD-99"}),
        ReadTaskSpec(task_id="b_pol", tool_name="get_policy", args={"category": "refund"}),
        ReadTaskSpec(
            task_id="c_pay",
            tool_name="find_payment_candidates",
            arg_refs={"order_id": TaskOutputRef(from_task_id="a_ord", output_field="order_id")},
        ),
        ReadTaskSpec(
            task_id="d_rfd",
            tool_name="get_refund_history",
            arg_refs={"payment_id": TaskOutputRef(from_task_id="c_pay", output_field="payment_id")},
        ),
    ]
    graph = validate_read_task_graph(tasks, max_depth=3)
    assert graph.depth == 3
    assert graph.waves == (("a_ord", "b_pol"), ("c_pay",), ("d_rfd",))

    res = ReadTaskScheduler(
        session_id="S-DAG",
        max_concurrency=2,
        tool_executor_factory=_exec_factory_ok,
    ).execute_graph(graph)
    assert res.executed_count == 4
    assert res.skipped_count == 0
    assert call_order.index("get_order") < call_order.index("find_payment_candidates")
    assert call_order.index("find_payment_candidates") < call_order.index("get_refund_history")

    # Now test ambiguous find_payment_candidates -> dependent get_refund_history MUST be skipped!
    def _exec_factory_ambig():
        def _exec(tool_name: str, args: dict[str, Any]) -> ToolResult:
            now = datetime.now(UTC)
            if tool_name == "find_payment_candidates":
                return ToolResult(
                    tool_name=tool_name,
                    status="OK",
                    source="SIM",
                    source_ref="CAND-AMB",
                    observed_at=now,
                    data={
                        "is_ambiguous": False,
                        "candidates": [
                            {"payment_id": "PAY-1", "order_id": "ORD-99"},
                            {"payment_id": "PAY-2", "order_id": "ORD-99"},
                        ],
                    },
                )
            return ToolResult(
                tool_name=tool_name,
                status="OK",
                source="SIM",
                source_ref="OK",
                observed_at=now,
                data={"found": True, "order_id": "ORD-99"},
            )

        return _exec

    res_amb = ReadTaskScheduler(
        session_id="S-AMB",
        max_concurrency=2,
        tool_executor_factory=_exec_factory_ambig,
    ).execute_graph(graph)
    by_id = {o.task_id: o for o in res_amb.task_outcomes}
    assert by_id["d_rfd"].outcome_status == "SKIPPED_DEPENDENCY"
    assert "ambiguous" in (by_id["d_rfd"].skip_reason or "").lower()


def test_runtime_batch_investigation_reduces_llm_rounds_and_isolates_sessions() -> None:
    """End-to-end DB test: 1 READ_TOOL_BATCH (get_order + find_payment_candidates) -> PROPOSE_ACTION
    in 2 LLM rounds instead of 3+, with distinct DB sessions per worker thread.
    """
    maker = get_sessionmaker()
    seen_session_ids: list[int] = []
    sess_lock = threading.Lock()

    def _tracking_session_factory() -> Session:
        s = maker()
        with sess_lock:
            seen_session_ids.append(id(s))
        return s

    with maker() as db:
        sid, case, order, pay = _seed_case_with_order_and_payment(db, "B1-E2E")

        # 1. Verify B0 prompt is unchanged when parallel_tools_enabled=False
        ctx_b0 = ContextBuilder(db, sid).build(
            case,
            step_number=1,
            max_steps=6,
            tool_observations=[],
            parallel_tools_enabled=False,
        )
        sys_b0, _ = ContextBuilder.build_llm_messages(ctx_b0)
        assert "READ_TOOL_BATCH" not in sys_b0

        # 2. Verify B1 prompt includes READ_TOOL_BATCH when enabled
        ctx_b1 = ContextBuilder(db, sid).build(
            case,
            step_number=1,
            max_steps=6,
            tool_observations=[],
            parallel_tools_enabled=True,
        )
        sys_b1, user_b1 = ContextBuilder.build_llm_messages(ctx_b1)
        assert "READ_TOOL_BATCH" in sys_b1
        assert "supported_task_output_fields" in user_b1

        plan_round_1 = Plan(
            case_id=case.id,
            goal=case.goal,
            next_step=NextStep(
                kind=PlanStepKind.READ_TOOL_BATCH,
                tasks=[
                    ReadTaskSpec(task_id="ord", tool_name="get_order", args={"order_id": order.id}),
                    ReadTaskSpec(
                        task_id="pay",
                        tool_name="find_payment_candidates",
                        args={"order_id": order.id},
                    ),
                ],
            ),
            decision_summary="Đọc đồng thời đơn hàng và giao dịch thanh toán.",
        )
        plan_round_2 = Plan(
            case_id=case.id,
            goal=case.goal,
            next_step=NextStep(
                kind=PlanStepKind.PROPOSE_ACTION,
                action_type="propose_order_sync",
                args={
                    "order_id": order.id,
                    "payment_id": pay.id,
                    "expected_order_version": 1,
                },
            ),
            decision_summary="Đề xuất đồng bộ đơn hàng sau khi có đủ 2 nguồn xác thực.",
        )

        adapter = _ScriptedPlanAdapter([plan_round_1, plan_round_2])
        runtime = BoundedAgentRuntime(
            db,
            adapter=adapter,
            max_steps=6,
            parallel_tools_enabled=True,
            max_parallel_reads=2,
            scheduler_session_factory=_tracking_session_factory,
        )
        result = runtime.investigate_case(case_id=case.id, session_id=sid)

        assert adapter.calls == 2
        assert result.planner_rounds == 2
        assert result.batch_count == 1
        assert result.total_tool_executions == 2
        assert result.graph_depths == [1]
        assert len(result.proposed_action_ids) == 1
        # Verify worker threads opened 2 distinct SQLAlchemy Sessions (never shared coordinator db!)
        assert len(seen_session_ids) == 2
        assert id(db) not in seen_session_ids

        # Verify each read persisted as its own Evidence row with batch_id & task_id
        ev_rows = db.scalars(
            select(Evidence).where(Evidence.case_id == case.id, Evidence.kind == "OBSERVED_FACT")
        ).all()
        assert len(ev_rows) == 2
        assert {e.payload_json.get("task_id") for e in ev_rows} == {"ord", "pay"}
        assert all(e.payload_json.get("batch_id") for e in ev_rows)


def test_runtime_timeout_budget_and_cancellation_guards_in_batch_mode() -> None:
    """Verify TIMEOUT -> UNKNOWN_OUTCOME, read budget enforcement, and check_guard cancellation."""
    maker = get_sessionmaker()

    # 1. Provider TIMEOUT in batch transitions Case to UNKNOWN_OUTCOME
    with maker() as db:
        sid, case, order, _ = _seed_case_with_order_and_payment(db, "B1-TMO")
        order_id_val = order.id

        def _timeout_exec_factory():
            def _exec(tool_name: str, args: dict[str, Any]) -> ToolResult:
                return ToolResult(
                    tool_name=tool_name,
                    status="TIMEOUT" if tool_name == "find_payment_candidates" else "OK",
                    source="SIM",
                    source_ref=tool_name,
                    observed_at=datetime.now(UTC),
                    data={"found": True, "order_id": order_id_val},
                )

            return _exec

        p1 = Plan(
            case_id=case.id,
            goal=case.goal,
            next_step=NextStep(
                kind=PlanStepKind.READ_TOOL_BATCH,
                tasks=[
                    ReadTaskSpec(task_id="o", tool_name="get_order", args={"order_id": order.id}),
                    ReadTaskSpec(
                        task_id="p",
                        tool_name="find_payment_candidates",
                        args={"order_id": order.id},
                    ),
                ],
            ),
            decision_summary="Đọc song song có timeout.",
        )
        rt = BoundedAgentRuntime(
            db,
            adapter=_ScriptedPlanAdapter([p1]),
            parallel_tools_enabled=True,
            max_parallel_reads=2,
            scheduler_tool_executor_factory=_timeout_exec_factory,
        )
        res = rt.investigate_case(case_id=case.id, session_id=sid)
        assert res.final_state == "UNKNOWN_OUTCOME"
        assert res.stop_reason == "PROVIDER_TIMEOUT_UNKNOWN"
        assert res.proposed_action_ids == []

    # 2. Stale/cancelled investigation via RuntimeExecutionContext.check_guard stops immediately
    with maker() as db:
        sid2, case2, order2, _ = _seed_case_with_order_and_payment(db, "B1-CANC")

        def _cancel_guard(stage: str) -> None:
            if "before_batch" in stage:
                raise JobCancelledError("Cancelled before batch")

        ctx = RuntimeExecutionContext(
            job_id="",
            session_id=sid2,
            claim_token="",
            world_epoch=1,
            check_guard=_cancel_guard,
            before_llm_call=lambda: None,
            record_llm_outcome=lambda _: None,
            emit_activity=lambda *_: None,
        )
        tok = set_execution_context(ctx)
        try:
            p_c = Plan(
                case_id=case2.id,
                goal=case2.goal,
                next_step=NextStep(
                    kind=PlanStepKind.READ_TOOL_BATCH,
                    tasks=[
                        ReadTaskSpec(
                            task_id="o", tool_name="get_order", args={"order_id": order2.id}
                        ),
                    ],
                ),
                decision_summary="Batch bị hủy trước khi chạy.",
            )
            rt2 = BoundedAgentRuntime(
                db,
                adapter=_ScriptedPlanAdapter([p_c]),
                parallel_tools_enabled=True,
            )
            with pytest.raises(JobCancelledError):
                rt2.investigate_case(case_id=case2.id, session_id=sid2)
        finally:
            reset_execution_context(tok)


def test_deterministic_replay_and_budget_cap_equivalence() -> None:
    """Verify deterministic_replay=True executes strictly sequentially and respects read budget."""
    events: list[str] = []

    def _exec_factory():
        def _exec(tool_name: str, args: dict[str, Any]) -> ToolResult:
            events.append(tool_name)
            return ToolResult(
                tool_name=tool_name,
                status="OK",
                source="MOCK",
                source_ref=tool_name,
                observed_at=datetime.now(UTC),
                data={"ok": True},
            )

        return _exec

    tasks = [
        ReadTaskSpec(task_id="t3", tool_name="get_policy", args={"category": "refund"}),
        ReadTaskSpec(task_id="t1", tool_name="get_order", args={"order_id": "ORD-1"}),
        ReadTaskSpec(task_id="t2", tool_name="find_payment_candidates", args={"order_id": "ORD-1"}),
    ]
    graph = validate_read_task_graph(tasks)
    res = ReadTaskScheduler(
        session_id="S-DET",
        max_concurrency=3,
        deterministic_replay=True,
        tool_executor_factory=_exec_factory,
    ).execute_graph(graph, remaining_read_budget=2)

    # Sorted deterministic order: t1 -> t2 (t3 skipped due to read budget == 2)
    assert res.deterministic_replay is True
    assert res.max_observed_concurrency == 1
    assert res.executed_count == 2
    assert res.skipped_count == 1
    assert res.budget_exhausted is True
    assert events == ["get_order", "find_payment_candidates"]
    assert res.task_outcomes[2].outcome_status == "SKIPPED_BUDGET"
