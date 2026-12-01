"""In-house Bounded Agentic AI Runtime for FinResolve AI.

Hard Domain Invariants:
1. Self-built bounded loop: read context -> request plan -> validate -> run authorized READ tool
   or terminal step (ASK_USER / PROPOSE_ACTION / ESCALATE / STOP) -> persist Evidence & CaseEvent
   -> observe -> replan.
2. Enforces strict step limit (`max_steps=6`), replan limit (`max_replans=2`), wall-clock timeout,
   token budget, `plan.case_id == case.id` verification, and duplicate tool-call loop prevention.
3. Never trusts customer claims or LLM assertions as payment proof:
   Every `PROPOSE_ACTION` is checked against authoritative `OBSERVED_FACT` provenance gathered
   in the current investigation AND verified against PostgreSQL relationships:
   - `payment.order_id == order.id` (an `ORDER_SYNC` or `REFUND_EXECUTE` can NEVER use a payment
     belonging to another order, even if amounts match).
   - Valid merchant relationship (`payment.merchant_id` present and verified), matching amount
     and currency, `payment.status == "SUCCESS"`, and `payment.verified_at IS NOT NULL`.
4. Defensive Argument Validation: Invalid model output or malformed argument types/references
   fail safely into `PLAN_VALIDATION_FAILED` / `UNSAFE_PROPOSAL_BLOCKED`, never HTTP 500.
5. AI only proposes actions (`ActionProposal` with `status=PROPOSED`); it NEVER executes writes
   to `SimOrder`, `SimPayment`, or `SimRefund`, and NEVER transitions a Case to `RESOLVED`.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.ai_core.case_parallel import ParallelCaseReview
from app.ai_core.context import ContextBuilder
from app.ai_core.model_adapter import ModelAdapter, get_model_adapter
from app.ai_core.observation import (
    ObservationKind,
    classify_observation,
    commerce_scope_expectation,
)
from app.ai_core.schemas import (
    ALLOWED_READ_TOOLS,
    Hypothesis,
    IntentCategory,
    InvestigationRunResult,
    InvestigationStepTrace,
    PlanStepKind,
    ToolObservationRecord,
    is_strict_int,
)
from app.ai_core.shared_reads import SharedReadAdmission, SharedReadScope
from app.ai_core.task_graph import (
    ScopeExpectation,
    TaskGraphValidationError,
    make_tool_signature,
    normalize_tool_output,
    validate_read_task_graph,
)
from app.ai_core.task_scheduler import (
    CancellationToken,
    GlobalReadGovernor,
    ReadTaskScheduler,
    SchedulingMode,
    bounded_read_permit,
    get_global_read_governor,
)
from app.ai_core.telemetry import (
    BudgetExhaustedError,
    JobCancelledError,
    JobSupersededError,
    LlmInvocationRecord,
    assert_execution_fencing_in_txn,
    get_execution_context,
    investigation_deadline_scope,
)
from app.ai_core.understanding import analyze_vietnamese_complaint
from app.cases.state_machine import can_transition, transition_case
from app.connectors.read_tools import ReadToolRegistry, ToolResult
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.db.session import get_engine, get_sessionmaker
from app.knowledge.agent_memory import (
    MemoryConflictError,
    MemoryScope,
    RoleCheckpoint,
    checkpoint_memory,
    current_memory_scope,
    emit_memory_log,
    finish_memory,
    initialize_memory,
    memory_trace,
    read_memory,
)
from app.knowledge.experience_memory import retrieve_memory
from app.knowledge.policy_context import context_from_payment, operation_for_case
from app.models.actions import ActionProposal
from app.models.cases import Case, CaseEvent, Evidence
from app.models.enums import (
    ActionProposalStatus,
    ActionType,
    CaseState,
    EvidenceKind,
    PaymentStatus,
    RefundStatus,
    RiskCategory,
    RiskLevel,
    RiskResponse,
)
from app.models.monitoring import CommerceSourceBinding
from app.models.risk import RiskSignal
from app.models.simulator import SimOrder, SimPayment, SimRefund
from app.models.supervisor import SupervisorState

MAX_INVESTIGATIONS_PER_CASE = 5


def _case_evidence_kind(kind: ObservationKind) -> str:
    if kind == ObservationKind.OBSERVED_FACT:
        return EvidenceKind.OBSERVED_FACT.value
    if kind in (ObservationKind.POLICY_REFERENCE, ObservationKind.EXPERIENCE_REFERENCE):
        return EvidenceKind.HYPOTHESIS.value
    return EvidenceKind.UNKNOWN.value


def recover_stale_investigation(
    db: Session,
    *,
    case_id: str,
    session_id: str,
    run_id: str | None = None,
    stale_after_seconds: int | None = None,
) -> list[str]:
    """Idempotently persist `INVESTIGATION_INTERRUPTED` and recover `Case` from `INVESTIGATING`.

    Requirements (Prompt 08.3.1 Fix 2):
    - Uses short PostgreSQL `FOR UPDATE NOWAIT` row lock only when a stale unfinished run exists.
    - Revalidates `session_id`, `run_id`, Case state, and latest events under lock.
    - Persists AT MOST ONE `INVESTIGATION_INTERRUPTED` terminal event per interrupted run.
    - Moves `Case` from `INVESTIGATING` -> `ESCALATED` (via `transition_case`, bumping `version`
      so any late-returning crashed worker fails optimistic version checks and cannot overwrite).
    - Never marks `Case` as `RESOLVED` or `COMPLETED`, and never interrupts a healthy active run.
    """
    timeout_s = (
        stale_after_seconds
        if stale_after_seconds is not None
        else get_settings().demo_stale_run_timeout_seconds
    )
    now = datetime.now(UTC)
    cutoff = now - timedelta(seconds=max(1, timeout_s))

    # Fast read-only check before taking any write lock (avoids mutations on healthy polling)
    evts = list(
        db.scalars(
            select(CaseEvent)
            .where(
                CaseEvent.case_id == case_id,
                CaseEvent.session_id == session_id,
                CaseEvent.type.in_(
                    [
                        "INVESTIGATION_QUEUED",
                        "INVESTIGATION_STARTED",
                        "AI_PLAN_GENERATED",
                        "TOOL_READ_COMPLETED",
                        "INVESTIGATION_COMPLETED",
                        "INVESTIGATION_FAILED",
                        "INVESTIGATION_INTERRUPTED",
                    ]
                ),
            )
            .order_by(CaseEvent.created_at.asc(), CaseEvent.id.asc())
        ).all()
    )
    if not evts:
        return []

    last_heartbeat: dict[str, datetime] = {}
    terminal_runs: set[str] = set()
    for ev in evts:
        rid = str(ev.payload_json.get("run_id") or "")
        if not rid:
            continue
        if run_id is not None and rid != run_id:
            continue
        ts = ev.created_at if ev.created_at.tzinfo else ev.created_at.replace(tzinfo=UTC)
        if ev.type in (
            "INVESTIGATION_COMPLETED",
            "INVESTIGATION_FAILED",
            "INVESTIGATION_INTERRUPTED",
        ):
            terminal_runs.add(rid)
        else:
            prev = last_heartbeat.get(rid)
            if prev is None or ts > prev:
                last_heartbeat[rid] = ts

    candidate_stale = [
        rid for rid, hb in last_heartbeat.items() if rid not in terminal_runs and hb <= cutoff
    ]
    if not candidate_stale:
        return []

    # Acquire short row lock on Case to re-verify and atomically recover
    try:
        locked_case = db.scalar(
            select(Case)
            .where(Case.id == case_id, Case.session_id == session_id)
            .with_for_update(nowait=True)
        )
    except OperationalError:
        db.rollback()
        return []

    if locked_case is None:
        db.rollback()
        return []

    # Re-read events under lock for strict idempotency
    locked_evts = list(
        db.scalars(
            select(CaseEvent)
            .where(
                CaseEvent.case_id == locked_case.id,
                CaseEvent.session_id == session_id,
                CaseEvent.type.in_(
                    [
                        "INVESTIGATION_QUEUED",
                        "INVESTIGATION_STARTED",
                        "AI_PLAN_GENERATED",
                        "TOOL_READ_COMPLETED",
                        "INVESTIGATION_COMPLETED",
                        "INVESTIGATION_FAILED",
                        "INVESTIGATION_INTERRUPTED",
                    ]
                ),
            )
            .order_by(CaseEvent.created_at.asc(), CaseEvent.id.asc())
        ).all()
    )
    hb_locked: dict[str, datetime] = {}
    term_locked: set[str] = set()
    for ev in locked_evts:
        rid = str(ev.payload_json.get("run_id") or "")
        if not rid or (run_id is not None and rid != run_id):
            continue
        ts = ev.created_at if ev.created_at.tzinfo else ev.created_at.replace(tzinfo=UTC)
        if ev.type in (
            "INVESTIGATION_COMPLETED",
            "INVESTIGATION_FAILED",
            "INVESTIGATION_INTERRUPTED",
        ):
            term_locked.add(rid)
        else:
            prev = hb_locked.get(rid)
            if prev is None or ts > prev:
                hb_locked[rid] = ts

    recovered_ids: list[str] = []
    for rid, hb in hb_locked.items():
        if rid in term_locked or hb > cutoff:
            continue
        db.add(
            CaseEvent(
                id=f"EVT-{uuid.uuid4().hex[:12].upper()}",
                case_id=locked_case.id,
                session_id=session_id,
                type="INVESTIGATION_INTERRUPTED",
                payload_json={
                    "run_id": rid,
                    "job_status": "INTERRUPTED",
                    "reason": "STALE_WORKER_TIMEOUT",
                    "error": (
                        "Phiên điều tra bị gián đoạn (worker timeout). Đã khôi phục Case về "
                        "trạng thái an toàn ESCALATED; không có hành động tài chính nào được ghi."
                    ),
                    "last_heartbeat_at": hb.isoformat(),
                },
                created_at=now,
            )
        )
        recovered_ids.append(rid)

    if not recovered_ids:
        db.rollback()
        return []

    # Recover Case from INVESTIGATING -> ESCALATED (bumping case.version so late old worker fails!)
    if locked_case.state == CaseState.INVESTIGATING.value and can_transition(
        CaseState.INVESTIGATING, CaseState.ESCALATED
    ):
        transition_case(
            db,
            locked_case,
            CaseState.ESCALATED,
            reason=(
                f"Khôi phục tự động sau khi worker điều tra bị gián đoạn ({recovered_ids[0]}). "
                "Cho phép điều tra lại khi hạn mức cho phép."
            ),
            extra_payload={"recovered_run_ids": recovered_ids},
        )

    db.commit()
    return recovered_ids


class BoundedAgentRuntime:
    """Iterative, policy-guarded investigation runtime with hard step/time/token bounds."""

    def __init__(
        self,
        db: Session,
        *,
        adapter: ModelAdapter | None = None,
        max_steps: int = 6,
        max_replans: int = 2,
        max_wall_time_seconds: float = 45.0,
        token_budget: int | None = None,
        manage_transactions: bool = True,
        stale_investigation_timeout_seconds: int = 120,
        parallel_tools_enabled: bool | None = None,
        max_parallel_reads: int | None = None,
        max_batch_tasks: int | None = None,
        max_graph_depth: int | None = None,
        max_total_read_tools: int | None = None,
        deterministic_replay: bool = False,
        scheduler_mode: SchedulingMode | None = None,
        scheduler_governor: GlobalReadGovernor | None = None,
        scheduler_session_factory: Callable[[], Session] | None = None,
        scheduler_tool_executor_factory: Callable[[], Callable[[str, dict[str, Any]], ToolResult]]
        | None = None,
        parallel_review: ParallelCaseReview | None = None,
    ) -> None:
        settings = get_settings()
        self._db = db
        self._adapter = adapter or get_model_adapter(settings)
        self._max_steps = max(1, min(max_steps, 12))
        self._max_replans = max(0, min(max_replans, 5))
        self._max_wall_time_seconds = max(0.05, max_wall_time_seconds)
        self._token_budget = (
            token_budget if token_budget is not None else settings.model_budget_tokens
        )
        self._manage_transactions = manage_transactions
        self._stale_investigation_timeout_seconds = max(1, stale_investigation_timeout_seconds)
        self._parallel_tools_enabled = (
            settings.agent_parallel_tools_enabled
            if parallel_tools_enabled is None
            else bool(parallel_tools_enabled)
        )
        self._max_parallel_reads = max(
            1,
            min(
                max_parallel_reads
                if max_parallel_reads is not None
                else settings.agent_max_parallel_reads,
                8,
            ),
        )
        self._max_batch_tasks = max(
            1,
            min(
                max_batch_tasks if max_batch_tasks is not None else settings.agent_max_batch_tasks,
                12,
            ),
        )
        self._max_graph_depth = max(
            1,
            min(
                max_graph_depth if max_graph_depth is not None else settings.agent_max_graph_depth,
                6,
            ),
        )
        self._max_total_read_tools = max(
            1,
            min(
                max_total_read_tools
                if max_total_read_tools is not None
                else settings.agent_max_total_read_tools,
                50,
            ),
        )
        self._deterministic_replay = bool(deterministic_replay)
        self._scheduler_mode: SchedulingMode = scheduler_mode or settings.agent_scheduler_mode
        self._scheduler_governor = scheduler_governor
        self._scheduler_session_factory = scheduler_session_factory
        self._scheduler_tool_executor_factory = scheduler_tool_executor_factory
        self._parallel_review = parallel_review

    def _read_no_action_postcondition(
        self, case: Case, observations: list[ToolObservationRecord]
    ) -> dict[str, Any]:
        """A STOP is not proof. Re-read paid order + authenticated bound payment."""
        if (
            case.source_system != "SIMULATOR"
            or case.type == "REFUND_REQUEST"
            or analyze_vietnamese_complaint(case.goal).intent
            in {
                IntentCategory.REFUND_DISPUTE,
                IntentCategory.INVENTORY_OR_FULFILLMENT,
            }
        ):
            return {}
        reads = {o.tool_name: o for o in observations if o.status == "OK"}
        if "get_order" not in reads or "find_payment_candidates" not in reads:
            return {}
        order_id = reads["get_order"].args.get("order_id")
        order = self._db.scalar(
            select(SimOrder)
            .where(SimOrder.id == order_id, SimOrder.session_id == case.session_id)
            .with_for_update()
        )
        if order is None or order.status != "PAID" or order.payment_status != "PAID":
            return {}
        payments = list(
            self._db.scalars(
                select(SimPayment)
                .where(
                    SimPayment.order_id == order.id,
                    SimPayment.session_id == case.session_id,
                    SimPayment.status == "SUCCESS",
                    SimPayment.verified_at.is_not(None),
                    SimPayment.result_code == 0,
                    SimPayment.amount == order.amount,
                    SimPayment.currency == order.currency,
                )
                .with_for_update()
            )
        )
        if len(payments) != 1 or not payments[0].merchant_id:
            return {}
        if self._db.scalar(select(ActionProposal.id).where(ActionProposal.case_id == case.id)):
            return {}
        return {
            "order_id": order.id,
            "order_version": order.version,
            "payment_id": payments[0].id,
            "case_version": case.version + 1,
            "read_back_verified": True,
            "evidence_refs": [reads[k].evidence_id for k in reads],
            "reason_vi": "Đã đọc lại đơn PAID và payment SUCCESS đã xác thực; không cần ghi.",
        }

    def _isolated_read(
        self,
        session_id: str,
        case_id: str,
        original: ReadToolRegistry,
        tool: str,
        args: dict[str, Any],
        *,
        simulate_timeout: bool,
        deadline: float,
    ) -> ToolResult:
        factory = self._scheduler_session_factory or get_sessionmaker()
        with factory() as db:
            registry = original.for_worker(db, session_id=session_id, case_id=case_id)
            return registry.execute(
                tool,
                args,
                simulate_timeout=simulate_timeout,
                timeout_seconds=max(0.0, deadline - time.monotonic()),
            )

    def _persist_tool_observation(
        self,
        case: Case,
        step: int,
        tool_args: dict[str, Any],
        result: ToolResult,
        *,
        tool_name: str | None = None,
    ) -> tuple[ToolObservationRecord, str]:
        tool_name = tool_name or result.tool_name
        scope = (
            commerce_scope_expectation(self._db, case.session_id, case.source_binding_id)
            if case.source_system == "COMMERCE_HTTP"
            else None
        )
        semantic_kind = classify_observation(
            tool_name,
            result,
            scope=scope,
            expected_session=case.session_id,
            expected_source=case.source_system,
        )
        kind = _case_evidence_kind(semantic_kind)
        evidence_id = f"EVD-{uuid.uuid4().hex[:10].upper()}"
        self._db.add(
            Evidence(
                id=evidence_id,
                case_id=case.id,
                session_id=case.session_id,
                kind=kind,
                source=result.source,
                source_ref=result.source_ref,
                payload_json={
                    "tool_name": tool_name,
                    "status": result.status,
                    "observation_kind": semantic_kind.value,
                    "origin_observation_id": result.shared_attempt_id,
                    "scope_attested": result.scope_attested
                    and semantic_kind == ObservationKind.OBSERVED_FACT,
                    "read_use": result.shared_use,
                    "source_mode": result.source_mode,
                    "freshness_ms": result.freshness_ms,
                    "data": result.data,
                },
                confidence=1.0 if kind == EvidenceKind.OBSERVED_FACT.value else None,
                observed_at=result.observed_at,
            )
        )
        self._db.flush()
        return ToolObservationRecord(
            step=step,
            tool_name=tool_name,
            args={} if tool_name == "get_policy" else tool_args,
            status=result.status,
            evidence_id=evidence_id,
            source=result.source,
            source_ref=result.source_ref,
            source_mode=result.source_mode,
            freshness_ms=result.freshness_ms,
            observed_at=result.observed_at,
            data=result.data,
            observation_id=result.shared_attempt_id,
            read_use=result.shared_use,
            semantic_kind=semantic_kind.value,
        ), kind

    def _maybe_commit(self) -> None:
        """Commit the current short transaction unless an outer caller owns transaction scope."""
        if self._manage_transactions:
            self._db.commit()

    def _reacquire_investigating_case(
        self,
        *,
        case_id: str,
        session_id: str,
        expected_version: int,
        run_id: str,
    ) -> Case:
        """Re-lock Case in a short write transaction after LLM I/O and verify optimistic version."""
        assert_execution_fencing_in_txn(self._db, session_id=session_id)
        try:
            fresh = self._db.scalar(
                select(Case)
                .where(Case.id == case_id, Case.session_id == session_id)
                .with_for_update(nowait=True)
            )
        except OperationalError as err:
            self._db.rollback()
            raise AppError(
                ErrorCode.CONFLICT,
                f"CONCURRENT_CASE_MODIFICATION: Case '{case_id}' is locked by another writer",
                status_code=409,
                details={"case_id": case_id, "run_id": run_id},
            ) from err

        if fresh is None:
            raise AppError(
                ErrorCode.NOT_FOUND,
                f"Case '{case_id}' no longer exists in session '{session_id}'",
                status_code=404,
            )

        if fresh.state != CaseState.INVESTIGATING.value or fresh.version != expected_version:
            self._record_event(
                case=fresh,
                event_type="INVESTIGATION_INTERRUPTED",
                payload={
                    "run_id": run_id,
                    "job_status": "INTERRUPTED",
                    "reason": "CONCURRENT_CASE_STATE_OR_VERSION_CHANGE",
                    "expected_version": expected_version,
                    "actual_version": fresh.version,
                    "actual_state": fresh.state,
                },
            )
            self._maybe_commit()
            raise AppError(
                ErrorCode.CONFLICT,
                f"INVESTIGATION_INTERRUPTED: Case '{case_id}' changed concurrently "
                f"(expected version {expected_version}/INVESTIGATING, got "
                f"{fresh.version}/{fresh.state})",
                status_code=409,
                details={
                    "case_id": case_id,
                    "run_id": run_id,
                    "expected_version": expected_version,
                    "actual_version": fresh.version,
                    "actual_state": fresh.state,
                },
            )
        return fresh

    def investigate_case(
        self,
        *,
        case_id: str,
        session_id: str,
        simulate_timeout: bool = False,
        run_id: str | None = None,
    ) -> InvestigationRunResult:
        settings = get_settings()
        if not (settings.memory_persistent_enabled or settings.memory_shared_enabled):
            return self._investigate_case(
                case_id=case_id,
                session_id=session_id,
                simulate_timeout=simulate_timeout,
                run_id=run_id,
            )
        run_id = run_id or f"RUN-{uuid.uuid4().hex[:10].upper()}"
        exec_ctx = get_execution_context()
        epoch = (
            exec_ctx.world_epoch
            if exec_ctx
            else self._db.scalar(
                select(SupervisorState.world_epoch).where(SupervisorState.session_id == session_id)
            )
        )
        scope = MemoryScope(
            session_id,
            case_id,
            run_id,
            epoch or 1,
            "SEQUENTIAL",
            "PLANNER",
        )
        with memory_trace(scope):
            start = time.perf_counter()
            emit_memory_log("CASE_STARTED", execution_status="RUNNING")
            try:
                result = self._investigate_case(
                    case_id=case_id,
                    session_id=session_id,
                    simulate_timeout=simulate_timeout,
                    run_id=run_id,
                )
            except Exception as exc:
                emit_memory_log(
                    "CASE_FAILED", execution_status="FAILED", error_code=type(exc).__name__
                )
                raise
            emit_memory_log(
                "CASE_COMPLETED",
                execution_status=result.final_state,
                duration_ms=round((time.perf_counter() - start) * 1000, 2),
                total_tokens=result.total_tokens_used,
            )
            return result

    def _investigate_case(
        self,
        *,
        case_id: str,
        session_id: str,
        simulate_timeout: bool = False,
        run_id: str | None = None,
    ) -> InvestigationRunResult:
        """Execute a bounded investigation loop for a session-scoped Case."""
        from app.ai_core.gemini_gateway import ManagedGeminiAdapter
        from app.ai_core.model_adapter import LLMModelAdapter

        ctx = get_execution_context()
        if isinstance(self._adapter, (LLMModelAdapter, ManagedGeminiAdapter)) and (
            ctx is None or not ctx.durable_scope or ctx.session_id != session_id
        ):
            raise JobSupersededError(
                "Business investigation requires an authenticated execution scope"
            )

        start_monotonic = time.monotonic()
        effective_run_id = run_id or f"RUN-{uuid.uuid4().hex[:10].upper()}"

        # Prevent overlapping concurrent investigations on the same Case using NOWAIT row lock
        assert_execution_fencing_in_txn(self._db, session_id=session_id)
        try:
            case = self._db.scalar(
                select(Case)
                .where(Case.id == case_id, Case.session_id == session_id)
                .with_for_update(nowait=True)
            )
        except OperationalError as err:
            self._db.rollback()
            raise AppError(
                ErrorCode.CONFLICT,
                f"OVERLAPPING_INVESTIGATION_BLOCKED: Another investigation is currently "
                f"running on Case '{case_id}'",
                status_code=409,
                details={"case_id": case_id},
            ) from err

        if case is None:
            raise AppError(
                ErrorCode.NOT_FOUND,
                f"Case '{case_id}' not found",
                status_code=404,
            )

        # Check for an already-queued or active unfinished investigation run on this Case
        lifecycle_evts = list(
            self._db.scalars(
                select(CaseEvent).where(
                    CaseEvent.case_id == case.id,
                    CaseEvent.session_id == session_id,
                    CaseEvent.type.in_(
                        [
                            "INVESTIGATION_QUEUED",
                            "INVESTIGATION_STARTED",
                            "INVESTIGATION_COMPLETED",
                            "INVESTIGATION_FAILED",
                            "INVESTIGATION_INTERRUPTED",
                        ]
                    ),
                )
            ).all()
        )
        now_utc = datetime.now(UTC)
        stale_cutoff = now_utc - timedelta(seconds=self._stale_investigation_timeout_seconds)
        started_runs_ts: dict[str, datetime] = {}
        queued_runs_ts: dict[str, datetime] = {}
        finished_run_ids: set[str] = set()
        for l_evt in lifecycle_evts:
            r_id = str(l_evt.payload_json.get("run_id") or "")
            if not r_id:
                continue
            ev_ts = (
                l_evt.created_at
                if l_evt.created_at.tzinfo
                else l_evt.created_at.replace(tzinfo=UTC)
            )
            if l_evt.type == "INVESTIGATION_STARTED":
                started_runs_ts[r_id] = ev_ts
            elif l_evt.type == "INVESTIGATION_QUEUED":
                queued_runs_ts[r_id] = ev_ts
            elif l_evt.type in (
                "INVESTIGATION_COMPLETED",
                "INVESTIGATION_FAILED",
                "INVESTIGATION_INTERRUPTED",
            ):
                finished_run_ids.add(r_id)

        # Auto-recover stale/interrupted worker runs so a crashed worker never wedges a Case
        stale_recovered: set[str] = set()
        for cand_run_id, cand_ts in {**queued_runs_ts, **started_runs_ts}.items():
            if cand_run_id in finished_run_ids or cand_run_id == effective_run_id:
                continue
            if cand_ts <= stale_cutoff:
                self._record_event(
                    case=case,
                    event_type="INVESTIGATION_INTERRUPTED",
                    payload={
                        "run_id": cand_run_id,
                        "job_status": "INTERRUPTED",
                        "reason": "STALE_WORKER_INTERRUPTED_RECOVERED",
                    },
                )
                stale_recovered.add(cand_run_id)
                finished_run_ids.add(cand_run_id)

        unfinished_started = set(started_runs_ts.keys()) - finished_run_ids
        unfinished_queued = (set(queued_runs_ts.keys()) - finished_run_ids) - {effective_run_id}
        active_unfinished = unfinished_started | unfinished_queued
        if active_unfinished:
            active_evt_run_id = sorted(active_unfinished)[0]
            raise AppError(
                ErrorCode.CONFLICT,
                f"OVERLAPPING_INVESTIGATION_BLOCKED: Case '{case.id}' already has an "
                f"active investigation run ('{active_evt_run_id}')",
                status_code=409,
                details={"case_id": case.id, "active_run_id": active_evt_run_id},
            )

        # QA T19: Enforce per-case / per-session investigation rate limit
        existing_runs_count = (
            self._db.scalar(
                select(func.count(CaseEvent.id)).where(
                    CaseEvent.case_id == case.id,
                    CaseEvent.session_id == session_id,
                    CaseEvent.type == "INVESTIGATION_STARTED",
                )
            )
            or 0
        )
        if existing_runs_count >= MAX_INVESTIGATIONS_PER_CASE:
            raise AppError(
                ErrorCode.RATE_LIMITED,
                f"Investigation quota exceeded for Case '{case.id}' "
                f"(maximum {MAX_INVESTIGATIONS_PER_CASE} runs per case)",
                status_code=429,
                details={
                    "case_id": case.id,
                    "max_investigations_per_case": MAX_INVESTIGATIONS_PER_CASE,
                    "runs_count": existing_runs_count,
                },
            )

        # Transition Case to INVESTIGATING if not already there
        current_state = CaseState(case.state)
        if (
            current_state == CaseState.INVESTIGATING
            and existing_runs_count > 0
            and not stale_recovered
        ):
            raise AppError(
                ErrorCode.CONFLICT,
                f"OVERLAPPING_INVESTIGATION_BLOCKED: Case '{case.id}' is already in "
                "INVESTIGATING state",
                status_code=409,
                details={"case_id": case.id, "state": case.state},
            )
        if current_state != CaseState.INVESTIGATING:
            if can_transition(current_state, CaseState.INVESTIGATING):
                case = transition_case(
                    self._db,
                    case,
                    CaseState.INVESTIGATING,
                    reason=f"Bắt đầu phiên điều tra AI ({effective_run_id})",
                    extra_payload={
                        "run_id": effective_run_id,
                        "model_mode": self._adapter.mode.value,
                        "adapter_name": self._adapter.adapter_name,
                    },
                )
            else:
                raise AppError(
                    ErrorCode.CONFLICT,
                    f"Cannot start investigation when Case is in state '{case.state}'",
                    status_code=409,
                )

        # Extract Vietnamese intake understanding from initial CLAIM evidence
        claim_ev = self._db.scalar(
            select(Evidence)
            .where(
                Evidence.case_id == case.id,
                Evidence.session_id == session_id,
                Evidence.kind == EvidenceKind.CLAIM.value,
            )
            .order_by(Evidence.observed_at.asc())
            .limit(1)
        )
        intake_text = (
            str(claim_ev.payload_json.get("text") or case.goal)
            if claim_ev is not None
            else case.goal
        )
        understanding = analyze_vietnamese_complaint(intake_text, case_type=case.type)

        self._record_event(
            case=case,
            event_type="INVESTIGATION_STARTED",
            payload={
                "run_id": effective_run_id,
                "job_status": "RUNNING",
                "model_mode": self._adapter.mode.value,
                "adapter_name": self._adapter.adapter_name,
                "is_fallback": self._adapter.mode.value == "DEMO_RULES",
                "max_steps": self._max_steps,
                "max_replans": self._max_replans,
                "understanding": understanding.model_dump(mode="json"),
            },
        )

        if understanding.prompt_injection_detected:
            self._record_event(
                case=case,
                event_type="PROMPT_INJECTION_GUARD_TRIGGERED",
                payload={
                    "run_id": effective_run_id,
                    "patterns": understanding.prompt_injection_patterns,
                    "action": "ISOLATED_AS_UNTRUSTED_DATA",
                },
            )

        # Prompt 08.2: Commit short claim transaction IMMEDIATELY so NO PostgreSQL row lock
        # is held while waiting for external LLM API calls!
        expected_case_version = case.version
        self._maybe_commit()

        context_builder = ContextBuilder(self._db, session_id)
        tool_registry = ReadToolRegistry(
            self._db,
            session_id,
            source_system=case.source_system,
            source_binding_id=case.source_binding_id,
            case_id=case.id,
        )

        binding = (
            self._db.get(CommerceSourceBinding, case.source_binding_id)
            if (case.source_binding_id and case.source_system == "COMMERCE_HTTP")
            else None
        )
        scope = (
            ScopeExpectation(
                merchant_id=binding.merchant_id,
                commerce_session_id=binding.commerce_session_id,
                world_epoch=binding.commerce_world_epoch,
                source_binding_id=binding.id,
            )
            if binding is not None
            else None
        )
        shared_admission = None
        if (
            get_settings().agent_shared_reads_enabled
            and self._manage_transactions
            and case.source_system in ("SIMULATOR", "COMMERCE_HTTP")
        ):
            supervisor = self._db.get(SupervisorState, session_id)
            shared_admission = SharedReadAdmission(
                get_engine(),
                SharedReadScope(
                    session_id,
                    case.id,
                    supervisor.world_epoch if supervisor else 1,
                    effective_run_id,
                    frozenset(ALLOWED_READ_TOOLS),
                    source_system=case.source_system,
                    source_binding_id=case.source_binding_id,
                    merchant_id=binding.merchant_id if binding is not None else None,
                    commerce_session_id=binding.commerce_session_id
                    if binding is not None
                    else None,
                ),
                logical_limit=self._max_total_read_tools,
            )
        cancel_token = CancellationToken()
        investigation_deadline = start_monotonic + self._max_wall_time_seconds
        tool_observations: list[ToolObservationRecord] = []
        step_traces: list[InvestigationStepTrace] = []
        executed_tool_signatures: set[str] = set()
        refreshed_tool_signatures: set[str] = set()
        proposed_action_ids: list[str] = []
        risk_signal_ids: list[str] = []

        steps_executed = 0
        replans_used = 0
        total_tokens_used = 0
        total_tool_executions = 0
        completed_tool_executions = 0
        skipped_tool_tasks = 0
        discarded_late_results = 0
        total_queue_wait_ms = 0
        batch_count = 0
        max_concurrent_reads = 0
        graph_depths: list[int] = []
        validation_feedback: str | None = None
        last_decision_summary = ""
        last_unknowns: list[str] = []
        last_hypotheses: list[Hypothesis] = []
        stop_reason = "STEP_LIMIT_REACHED"
        memory_loaded = False
        history: list[dict[str, Any]] = []
        memory_scope = current_memory_scope.get()
        checkpoint_version: int | None = None
        shared_entries: list[dict[str, Any]] = []
        if memory_scope and get_settings().memory_shared_enabled:
            try:
                with self._db.begin_nested():
                    memory_row = initialize_memory(self._db, memory_scope, str(case.version))
                    checkpoint_version = memory_row.version
                    shared_entries = list(memory_row.entries.values())
                self._maybe_commit()
            except (SQLAlchemyError, MemoryConflictError) as exc:
                emit_memory_log("FALLBACK", memory_source="SHARED", error_code=type(exc).__name__)

        if (
            self._parallel_review is not None
            and self._manage_transactions
            and case.source_system == "SIMULATOR"
            and case.type in {"PAYMENT_DISPUTE", "REFUND_REQUEST"}
            and len(understanding.extracted_order_ids) == 1
        ):
            self._db.rollback()
            review = self._parallel_review.run(
                session_id=session_id,
                case_id=case_id,
                order_id=understanding.extracted_order_ids[0],
                payment_ref=next(iter(understanding.extracted_payment_refs), None),
                simulate_timeout=simulate_timeout,
            )
            case = self._reacquire_investigating_case(
                case_id=case_id,
                session_id=session_id,
                expected_version=expected_case_version,
                run_id=effective_run_id,
            )
            branches = []
            for branch in review.branches:
                observation, kind = self._persist_tool_observation(
                    case, 0, branch.args, branch.tool
                )
                tool_observations.append(observation)
                self._record_event(
                    case=case,
                    event_type="TOOL_READ_COMPLETED",
                    payload={
                        "run_id": effective_run_id,
                        "step": 0,
                        "role": branch.role,
                        "tool_name": observation.tool_name,
                        "args": observation.args,
                        "status": observation.status,
                        "evidence_id": observation.evidence_id,
                        "evidence_kind": kind,
                        "source": observation.source,
                        "source_ref": observation.source_ref,
                        "source_mode": observation.source_mode,
                    },
                )
                executed_tool_signatures.add(
                    f"{branch.tool.tool_name}:"
                    f"{json.dumps(branch.args, sort_keys=True, default=str)}"
                )
                branches.append(
                    {
                        "role": branch.role,
                        "tool": branch.tool.tool_name,
                        "status": observation.status,
                        "evidence_id": observation.evidence_id,
                        "started_ms": branch.started_ms,
                        "read_finished_ms": branch.read_finished_ms,
                        "finished_ms": branch.finished_ms,
                        "review": branch.review,
                    }
                )
            self._record_event(
                case=case,
                event_type="CASE_PARALLEL_REVIEW",
                payload={
                    "run_id": effective_run_id,
                    "arm": self._parallel_review.arm,
                    "requested_reviews": review.requested_reviews,
                    "reviews": list(review.reviews),
                    "route_reason": review.route_reason,
                    "branches": branches,
                },
            )
            self._maybe_commit()

        while steps_executed < self._max_steps:
            # 1. Check wall-clock time and token budgets (QA T17)
            elapsed_s = time.monotonic() - start_monotonic
            if elapsed_s > self._max_wall_time_seconds:
                stop_reason = "TIME_BUDGET_EXCEEDED"
                last_decision_summary = (
                    "Dừng điều tra do vượt quá giới hạn thời gian "
                    f"({self._max_wall_time_seconds}s)."
                )
                self._record_event(
                    case=case,
                    event_type="BUDGET_EXHAUSTED",
                    payload={
                        "run_id": effective_run_id,
                        "reason": stop_reason,
                        "elapsed_seconds": round(elapsed_s, 3),
                        "max_wall_time_seconds": self._max_wall_time_seconds,
                    },
                )
                case = self._safe_transition(
                    case,
                    CaseState.ESCALATED,
                    reason=last_decision_summary,
                )
                break

            if self._token_budget > 0 and total_tokens_used >= self._token_budget:
                stop_reason = "TOKEN_BUDGET_EXCEEDED"
                last_decision_summary = (
                    "Dừng điều tra do đạt giới hạn token "
                    f"({total_tokens_used}/{self._token_budget})."
                )
                self._record_event(
                    case=case,
                    event_type="BUDGET_EXHAUSTED",
                    payload={
                        "run_id": effective_run_id,
                        "reason": stop_reason,
                        "total_tokens_used": total_tokens_used,
                        "token_budget": self._token_budget,
                    },
                )
                case = self._safe_transition(
                    case,
                    CaseState.ESCALATED,
                    reason=last_decision_summary,
                )
                break

            exec_ctx = get_execution_context()
            if exec_ctx is not None:
                exec_ctx.check_guard(f"before_plan_step_{steps_executed + 1}")
                if steps_executed == 0:
                    exec_ctx.emit_activity(
                        "INVESTIGATION_STARTED",
                        f"Bắt đầu điều tra hồ sơ {case_id}",
                        f"Mục tiêu: {case.goal[:240]}",
                        {"case_id": case_id, "run_id": effective_run_id},
                    )
                elif validation_feedback:
                    exec_ctx.emit_activity(
                        "PLAN_REVISED",
                        f"AI điều chỉnh kế hoạch điều tra (bước {steps_executed + 1})",
                        validation_feedback[:240],
                        {"case_id": case_id, "step": steps_executed + 1},
                    )

            current_step_num = steps_executed + 1
            case_snapshot = self._db.scalar(
                select(Case).where(Case.id == case_id, Case.session_id == session_id)
            )
            if case_snapshot is None:
                raise AppError(
                    ErrorCode.NOT_FOUND,
                    f"Case '{case_id}' no longer exists",
                    status_code=404,
                )
            context = context_builder.build(
                case_snapshot,
                step_number=current_step_num,
                max_steps=self._max_steps,
                tool_observations=tool_observations,
                understanding=understanding,
                validation_error_feedback=validation_feedback,
                parallel_tools_enabled=self._parallel_tools_enabled,
                max_batch_tasks=self._max_batch_tasks,
                max_graph_depth=self._max_graph_depth,
            )
            context.shared_memory = shared_entries
            if get_settings().memory_persistent_enabled:
                if not memory_loaded:
                    try:
                        with self._db.begin_nested():
                            history = retrieve_memory(self._db, case=case_snapshot)
                    except SQLAlchemyError:
                        emit_memory_log(
                            "FALLBACK",
                            memory_source="VERIFIED_HISTORY",
                            error_code="MEMORY_RETRIEVAL_FAILED",
                        )
                    memory_loaded = True
                context.historical_memory = history
            # Release any read transaction BEFORE calling external LLM so zero DB locks/txns
            # are held across network I/O.
            if self._manage_transactions:
                self._db.rollback()

            # 2. Request structured Plan from ModelAdapter & verify plan.case_id (QA T16 & Req 3)
            plan_error: str | None = None
            invocation = None
            plan_start = time.perf_counter()
            if self._adapter.mode.value == "LLM_API":
                emit_memory_log(
                    "LLM_REQUEST",
                    model_name=get_settings().model_name,
                    execution_status="RUNNING",
                    retry_count=replans_used,
                )
            try:
                with investigation_deadline_scope(investigation_deadline):
                    invocation = self._adapter.generate_plan(context)
                if time.monotonic() >= investigation_deadline:
                    raise TimeoutError("Planner returned after investigation deadline")
                if not isinstance(invocation.plan.case_id, str) or (
                    invocation.plan.case_id != case_id
                ):
                    raise ValueError(
                        f"Planner case_id mismatch: expected '{case_id}', "
                        f"got '{invocation.plan.case_id}'"
                    )
                if exec_ctx is not None and invocation.is_fallback:
                    exec_ctx.record_llm_outcome(
                        LlmInvocationRecord(
                            provider=invocation.provider,
                            model_name=invocation.model_name,
                            succeeded=True,
                            is_fallback=True,
                            prompt_tokens=0,
                            completion_tokens=0,
                            total_tokens=0,
                            tokens_unknown=False,
                        )
                    )
                validation_feedback = None
                if invocation.model_mode.value == "LLM_API":
                    emit_memory_log(
                        "LLM_RESPONSE",
                        execution_status="COMPLETED",
                        model_name=invocation.model_name,
                        input_tokens=invocation.prompt_tokens,
                        output_tokens=invocation.completion_tokens,
                        total_tokens=invocation.total_tokens,
                        duration_ms=round((time.perf_counter() - plan_start) * 1000, 2),
                    )
            except (JobCancelledError, JobSupersededError, BudgetExhaustedError):
                raise
            except Exception as exc:  # noqa: BLE001
                plan_error = str(exc)[:300]
                emit_memory_log(
                    "LLM_ERROR", error_code=type(exc).__name__, execution_status="FAILED"
                )

            if exec_ctx is not None:
                exec_ctx.check_guard(f"after_plan_step_{current_step_num}")

            # Re-acquire Case in a short write transaction and validate optimistic version
            case = self._reacquire_investigating_case(
                case_id=case_id,
                session_id=session_id,
                expected_version=expected_case_version,
                run_id=effective_run_id,
            )

            if plan_error is not None or invocation is None:
                replans_used += 1
                if replans_used <= self._max_replans:
                    emit_memory_log("RETRY", retry_count=replans_used, error_code="PLAN_REJECTED")
                err_msg = plan_error or "Unknown planner validation error"
                validation_feedback = f"Previous plan output was rejected: {err_msg}"
                self._record_event(
                    case=case,
                    event_type="PLAN_VALIDATION_FAILED",
                    payload={
                        "run_id": effective_run_id,
                        "step": current_step_num,
                        "replan_attempt": replans_used,
                        "max_replans": self._max_replans,
                        "error": err_msg,
                    },
                )
                if replans_used > self._max_replans:
                    stop_reason = "MAX_REPLANS_EXCEEDED"
                    last_decision_summary = (
                        "Dừng điều tra an toàn: Đầu ra từ planner không hợp lệ sau "
                        f"{self._max_replans} lần thử lại. Không có công cụ trái phép nào được gọi."
                    )
                    case = self._safe_transition(
                        case,
                        CaseState.ESCALATED,
                        reason=last_decision_summary,
                    )
                    expected_case_version = case.version
                    self._maybe_commit()
                    break
                self._maybe_commit()
                continue

            total_tokens_used += invocation.total_tokens
            if self._token_budget > 0 and total_tokens_used > self._token_budget:
                stop_reason = "TOKEN_BUDGET_EXCEEDED"
                last_decision_summary = (
                    "Dừng điều tra do vượt ngân sách token "
                    f"({total_tokens_used}/{self._token_budget})."
                )
                self._record_event(
                    case=case,
                    event_type="BUDGET_EXHAUSTED",
                    payload={
                        "run_id": effective_run_id,
                        "reason": stop_reason,
                        "total_tokens_used": total_tokens_used,
                        "token_budget": self._token_budget,
                    },
                )
                case = self._safe_transition(
                    case,
                    CaseState.ESCALATED,
                    reason=last_decision_summary,
                )
                break

            plan = invocation.plan
            policy_observations = [
                item.data["policy_lookup"]
                for item in tool_observations
                if item.tool_name == "get_policy"
                and item.status == "OK"
                and "policy_lookup" in item.data
            ]
            allowed_policy_refs = {
                hit["ref"] for lookup in policy_observations for hit in lookup["hits"]
            }
            validated_policy_refs = list(
                dict.fromkeys(ref for ref in plan.policy_refs if ref in allowed_policy_refs)
            )
            rejected_policy_refs = len(plan.policy_refs) - len(validated_policy_refs)
            plan = plan.model_copy(update={"policy_refs": validated_policy_refs})
            steps_executed += 1
            last_decision_summary = plan.decision_summary
            last_unknowns = list(plan.unknowns)
            last_hypotheses = list(plan.hypotheses)
            trace_plan = plan
            if plan.next_step.tool_name == "get_policy":
                trace_plan = plan.model_copy(
                    update={"next_step": plan.next_step.model_copy(update={"args": {}})}
                )

            # Persist planner step decision trace (never exposing hidden chain-of-thought)
            self._record_event(
                case=case,
                event_type="AI_PLAN_GENERATED",
                payload={
                    "run_id": effective_run_id,
                    "step": steps_executed,
                    "model_mode": invocation.model_mode.value,
                    "adapter_name": invocation.adapter_name,
                    "is_fallback": invocation.is_fallback,
                    "goal": plan.goal,
                    "known_evidence_refs": plan.known_evidence_refs,
                    "unknowns": plan.unknowns,
                    "hypotheses": [h.model_dump(mode="json") for h in plan.hypotheses],
                    "next_step": trace_plan.next_step.model_dump(mode="json"),
                    "decision_summary": plan.decision_summary,
                    "cited_policy_refs": plan.policy_refs,
                    "rejected_policy_reference_count": rejected_policy_refs,
                    "tokens": {
                        "prompt": invocation.prompt_tokens,
                        "completion": invocation.completion_tokens,
                        "total": invocation.total_tokens,
                    },
                    "latency_ms": invocation.latency_ms,
                },
            )

            # 3. Dispatch NextStep
            step_kind = plan.next_step.kind

            if step_kind == PlanStepKind.READ_TOOL:
                tool_name = str(plan.next_step.tool_name)
                tool_args = dict(plan.next_step.args)
                signature = make_tool_signature(tool_name, tool_args)

                # Prevent duplicate tool call loops
                if signature in executed_tool_signatures:
                    replans_used += 1
                    validation_feedback = (
                        f"Tool '{tool_name}' with identical args was already called. "
                        "Choose a different tool or terminal step."
                    )
                    if replans_used > self._max_replans:
                        stop_reason = "DUPLICATE_TOOL_LOOP_PREVENTED"
                        last_decision_summary = (
                            "Dừng vòng lặp: Planner yêu cầu gọi lặp lại cùng một công cụ đọc."
                        )
                        case = self._safe_transition(
                            case,
                            CaseState.ESCALATED,
                            reason=last_decision_summary,
                        )
                        step_traces.append(
                            InvestigationStepTrace(
                                step_number=steps_executed,
                                model_mode=invocation.model_mode,
                                adapter_name=invocation.adapter_name,
                                is_fallback=invocation.is_fallback,
                                plan=trace_plan,
                                tool_observation=None,
                            )
                        )
                        break
                    continue

                if total_tool_executions >= self._max_total_read_tools:
                    stop_reason = "READ_BUDGET_EXCEEDED"
                    last_decision_summary = (
                        "Dừng điều tra do đạt giới hạn số lần đọc công cụ "
                        f"({total_tool_executions}/{self._max_total_read_tools})."
                    )
                    case = self._safe_transition(
                        case, CaseState.ESCALATED, reason=last_decision_summary
                    )
                    break

                if exec_ctx is not None:
                    exec_ctx.check_guard(f"before_tool_{tool_name}")
                    exec_ctx.emit_activity(
                        "TOOL_INVOKED",
                        f"AI gọi công cụ đọc dữ liệu ({tool_name})",
                        f"Đang đối chiếu nguồn xác thực cho hồ sơ {case.id}.",
                        {"tool_name": tool_name, "step": steps_executed},
                    )
                executed_tool_signatures.add(signature)
                if tool_name == "get_policy":
                    self._set_policy_context(
                        tool_registry, case, tool_observations, intent=understanding.intent
                    )
                tool_start = time.perf_counter()
                emit_memory_log("TOOL_CALL", decision=tool_name, execution_status="RUNNING")
                try:
                    with bounded_read_permit(
                        self._scheduler_governor or get_global_read_governor(),
                        f"{case.source_system}:{case.source_binding_id or session_id}",
                        deadline=investigation_deadline,
                        check_guard=exec_ctx.check_guard if exec_ctx is not None else None,
                    ):
                        total_tool_executions += 1
                        if max_concurrent_reads < 1:
                            max_concurrent_reads = 1
                        if shared_admission is None:
                            tool_result = tool_registry.execute(
                                tool_name,
                                tool_args,
                                simulate_timeout=simulate_timeout,
                                timeout_seconds=max(0.0, investigation_deadline - time.monotonic()),
                            )
                        else:
                            expected_case_version = case.version
                            self._maybe_commit()
                            tool_result = shared_admission.execute(
                                tool_name,
                                tool_args,
                                partial(
                                    self._isolated_read,
                                    session_id,
                                    case_id,
                                    tool_registry,
                                    tool_name,
                                    tool_args,
                                    simulate_timeout=simulate_timeout,
                                    deadline=investigation_deadline,
                                ),
                                investigation_deadline,
                                exec_ctx.check_guard if exec_ctx is not None else None,
                            )
                            case = self._reacquire_investigating_case(
                                case_id=case_id,
                                session_id=session_id,
                                expected_version=expected_case_version,
                                run_id=effective_run_id,
                            )
                except TimeoutError:
                    stop_reason = "TIME_BUDGET_EXCEEDED"
                    case = self._safe_transition(
                        case, CaseState.ESCALATED, reason="Read resource queue deadline expired."
                    )
                    break
                completed_tool_executions += 1
                if time.monotonic() >= investigation_deadline:
                    stop_reason = "TIME_BUDGET_EXCEEDED"
                    discarded_late_results += 1
                    case = self._safe_transition(
                        case, CaseState.ESCALATED, reason="Investigation deadline expired."
                    )
                    break
                emit_memory_log(
                    "TIMEOUT"
                    if tool_result.status == "TIMEOUT"
                    else "TOOL_ERROR"
                    if tool_result.status == "ERROR"
                    else "TOOL_RESULT",
                    decision=tool_name,
                    execution_status=tool_result.status,
                    duration_ms=round((time.perf_counter() - tool_start) * 1000, 2),
                )
                if exec_ctx is not None:
                    exec_ctx.check_guard(f"after_tool_{tool_name}")
                    exec_ctx.emit_activity(
                        "TOOL_RESULT_RECEIVED",
                        f"Nhận kết quả công cụ {tool_name} ({tool_result.status})",
                        f"Nguồn: {tool_result.source} ({tool_result.source_ref})",
                        {
                            "tool_name": tool_name,
                            "status": tool_result.status,
                            "source_ref": tool_result.source_ref,
                        },
                    )

                obs_record, ev_kind = self._persist_tool_observation(
                    case,
                    steps_executed,
                    tool_args,
                    tool_result,
                    tool_name=tool_name,
                )
                tool_observations.append(obs_record)
                if memory_scope and checkpoint_version is not None:
                    try:
                        with self._db.begin_nested():
                            checkpoint_version = checkpoint_memory(
                                self._db,
                                memory_scope,
                                checkpoint_version,
                                RoleCheckpoint(
                                    role="PLANNER",
                                    step_number=steps_executed,
                                    status="FAILED"
                                    if tool_result.status in ("ERROR", "TIMEOUT")
                                    else "COMPLETED",
                                    evidence_refs=[obs_record.evidence_id],
                                    case_ids=[case.id],
                                    read_checks={tool_result.status: 1},
                                    decision="COLLECT_EVIDENCE",
                                    explanation_code="SCOPED_READS_ONLY",
                                    duration_ms=round((time.perf_counter() - tool_start) * 1000, 2),
                                ),
                            )
                            row = read_memory(self._db, memory_scope)
                            shared_entries = list(row.entries.values()) if row else []
                    except (SQLAlchemyError, MemoryConflictError) as exc:
                        checkpoint_version = None
                        emit_memory_log(
                            "FALLBACK",
                            memory_source="SHARED",
                            error_code=type(exc).__name__,
                        )
                step_traces.append(
                    InvestigationStepTrace(
                        step_number=steps_executed,
                        model_mode=invocation.model_mode,
                        adapter_name=invocation.adapter_name,
                        is_fallback=invocation.is_fallback,
                        plan=trace_plan,
                        tool_observation=obs_record,
                    )
                )

                self._record_event(
                    case=case,
                    event_type="TOOL_READ_COMPLETED",
                    payload={
                        "run_id": effective_run_id,
                        "step": steps_executed,
                        "tool_name": tool_name,
                        "args": {} if tool_name == "get_policy" else tool_args,
                        "status": tool_result.status,
                        "evidence_id": obs_record.evidence_id,
                        "evidence_kind": ev_kind,
                        "source": tool_result.source,
                        "source_ref": tool_result.source_ref,
                        "source_mode": tool_result.source_mode,
                        "freshness_ms": tool_result.freshness_ms,
                        **(
                            {"policy_lookup": tool_result.data["policy_lookup"]}
                            if tool_name == "get_policy" and "policy_lookup" in tool_result.data
                            else {}
                        ),
                    },
                )

                # QA T04: On provider timeout, mark Case UNKNOWN_OUTCOME (no blind retry)
                if tool_result.status == "TIMEOUT":
                    stop_reason = "PROVIDER_TIMEOUT_UNKNOWN"
                    last_decision_summary = (
                        f"Truy vấn công cụ '{tool_name}' bị quá thời gian (TIMEOUT). "
                        "Giữ trạng thái UNKNOWN_OUTCOME, không thực hiện ghi hoặc thử lại mù quáng."
                    )
                    case = self._safe_transition(
                        case,
                        CaseState.UNKNOWN_OUTCOME,
                        reason=last_decision_summary,
                    )
                    expected_case_version = case.version
                    self._maybe_commit()
                    break

                if (
                    tool_result.status == "ERROR"
                    and tool_result.data.get("error_code") == "SOURCE_PAYMENT_IDENTITY_MISMATCH"
                ):
                    stop_reason = "UNVERIFIED_PAYMENT_BLOCKED"
                    last_decision_summary = "Nguồn không trả về đúng giao dịch cần xác minh."
                    case = self._safe_transition(
                        case, CaseState.WAITING_EVIDENCE, reason=last_decision_summary
                    )
                    self._maybe_commit()
                    break

                if tool_result.status == "ERROR":
                    validation_feedback = (
                        f"Tool {tool_name} rejected its arguments: {tool_result.data}. "
                        "This is not evidence of missing payment. "
                        "Correct the call using its schema."
                    )

                # Commit short step transaction so Evidence & Trace are durable and row lock is
                # released before the next LLM step.
                expected_case_version = case.version
                self._maybe_commit()
                continue

            if step_kind == PlanStepKind.READ_TOOL_BATCH:
                if not self._parallel_tools_enabled:
                    replans_used += 1
                    validation_feedback = (
                        "READ_TOOL_BATCH is disabled in this runtime configuration. "
                        "Use a single READ_TOOL step instead."
                    )
                    self._record_event(
                        case=case,
                        event_type="PLAN_VALIDATION_FAILED",
                        payload={
                            "run_id": effective_run_id,
                            "step": steps_executed,
                            "error": validation_feedback,
                        },
                    )
                    if replans_used > self._max_replans:
                        stop_reason = "MAX_REPLANS_EXCEEDED"
                        last_decision_summary = validation_feedback
                        case = self._safe_transition(
                            case, CaseState.ESCALATED, reason=last_decision_summary
                        )
                        break
                    expected_case_version = case.version
                    self._maybe_commit()
                    continue

                try:
                    if any(task.fresh_read_reason for task in plan.next_step.tasks):
                        raise TaskGraphValidationError(["REFRESH_REQUIRES_SERVER_AUTHORIZATION"])
                    validated_graph = validate_read_task_graph(
                        list(plan.next_step.tasks),
                        max_tasks=self._max_batch_tasks,
                        max_depth=self._max_graph_depth,
                        already_executed_signatures=executed_tool_signatures,
                        source_system=case.source_system,
                    )
                except TaskGraphValidationError as graph_err:
                    replans_used += 1
                    validation_feedback = (
                        "READ_TOOL_BATCH validation failed (no tools were executed): "
                        + "; ".join(graph_err.errors)
                    )
                    self._record_event(
                        case=case,
                        event_type="PLAN_VALIDATION_FAILED",
                        payload={
                            "run_id": effective_run_id,
                            "step": steps_executed,
                            "replan_attempt": replans_used,
                            "errors": graph_err.errors,
                        },
                    )
                    if replans_used > self._max_replans:
                        stop_reason = "MAX_REPLANS_EXCEEDED"
                        last_decision_summary = (
                            "Dừng điều tra an toàn: Biểu đồ tác vụ đọc không hợp lệ sau "
                            f"{self._max_replans} lần điều chỉnh."
                        )
                        case = self._safe_transition(
                            case, CaseState.ESCALATED, reason=last_decision_summary
                        )
                        break
                    expected_case_version = case.version
                    self._maybe_commit()
                    continue

                remaining_reads = max(0, self._max_total_read_tools - total_tool_executions)
                if remaining_reads <= 0:
                    stop_reason = "READ_BUDGET_EXCEEDED"
                    last_decision_summary = (
                        "Dừng điều tra do đạt giới hạn số lần đọc công cụ "
                        f"({total_tool_executions}/{self._max_total_read_tools})."
                    )
                    case = self._safe_transition(
                        case, CaseState.ESCALATED, reason=last_decision_summary
                    )
                    break

                if exec_ctx is not None:
                    exec_ctx.check_guard(f"before_batch_step_{steps_executed}")
                    exec_ctx.emit_activity(
                        "TOOL_BATCH_INVOKED",
                        f"AI gọi song song {len(validated_graph.tasks_by_id)} công cụ đọc",
                        f"Độ sâu DAG: {validated_graph.depth}, "
                        f"số đợt: {len(validated_graph.waves)}.",
                        {
                            "step": steps_executed,
                            "task_count": len(validated_graph.tasks_by_id),
                            "graph_depth": validated_graph.depth,
                        },
                    )

                # Commit before releasing locks for concurrent worker reads
                expected_case_version = case.version
                self._maybe_commit()

                # Preserve main's server-derived policy scope in isolated read sessions.
                self._set_policy_context(
                    tool_registry, case, tool_observations, intent=understanding.intent
                )
                scheduler = ReadTaskScheduler(
                    session_id=session_id,
                    shared_admission=shared_admission,
                    case_id=case.id,
                    source_system=case.source_system,
                    source_binding_id=case.source_binding_id,
                    max_concurrency=self._max_parallel_reads,
                    scope_expectation=scope,
                    policy_context=tool_registry.policy_context,
                    governor=self._scheduler_governor,
                    scheduling_mode=self._scheduler_mode,
                    deterministic_replay=self._deterministic_replay,
                    session_factory=self._scheduler_session_factory,
                    tool_executor_factory=self._scheduler_tool_executor_factory,
                )
                deadline_mono = start_monotonic + self._max_wall_time_seconds
                batch_res = scheduler.execute_graph(
                    validated_graph,
                    sequential_registry=tool_registry,
                    already_executed_signatures=executed_tool_signatures,
                    already_refreshed_signatures=refreshed_tool_signatures,
                    remaining_read_budget=remaining_reads,
                    deadline_monotonic=deadline_mono,
                    check_guard=exec_ctx.check_guard if exec_ctx is not None else None,
                    simulate_timeout=simulate_timeout,
                    cancel_token=cancel_token,
                )

                if exec_ctx is not None:
                    exec_ctx.check_guard(f"after_batch_step_{steps_executed}")

                # Re-acquire Case in a short write transaction on the single coordinator thread
                case = self._reacquire_investigating_case(
                    case_id=case_id,
                    session_id=session_id,
                    expected_version=expected_case_version,
                    run_id=effective_run_id,
                )

                batch_count += 1
                graph_depths.append(batch_res.graph_depth)
                total_tool_executions += batch_res.started_count
                completed_tool_executions += batch_res.completed_count
                skipped_tool_tasks += batch_res.skipped_count
                discarded_late_results += batch_res.discarded_late_count
                total_queue_wait_ms += batch_res.total_queue_wait_ms
                if batch_res.max_observed_concurrency > max_concurrent_reads:
                    max_concurrent_reads = batch_res.max_observed_concurrency

                batch_obs_records: list[ToolObservationRecord] = []
                for outcome in batch_res.task_outcomes:
                    self._record_event(
                        case=case,
                        event_type="TOOL_TASK_OUTCOME",
                        payload={
                            "run_id": effective_run_id,
                            "batch_id": batch_res.batch_id,
                            "task_id": outcome.task_id,
                            "tool_name": outcome.tool_name,
                            "lifecycle_state": outcome.lifecycle_state,
                            "started": outcome.started,
                            "failure_category": outcome.failure_category,
                            "skip_reason": outcome.skip_reason,
                            "queue_wait_ms": outcome.queue_wait_ms,
                            "started_at": outcome.started_at.isoformat()
                            if outcome.started_at
                            else None,
                            "completed_at": outcome.completed_at.isoformat()
                            if outcome.completed_at
                            else None,
                        },
                    )
                    if outcome.started:
                        executed_tool_signatures.add(
                            make_tool_signature(outcome.tool_name, outcome.resolved_args)
                        )
                    if outcome.tool_result is None:
                        continue
                    t_res = outcome.tool_result
                    executed_tool_signatures.add(
                        make_tool_signature(outcome.tool_name, outcome.resolved_args)
                    )
                    current_scope = (
                        commerce_scope_expectation(self._db, session_id, case.source_binding_id)
                        if case.source_system == "COMMERCE_HTTP"
                        else None
                    )
                    semantic_kind = classify_observation(
                        outcome.tool_name,
                        t_res,
                        scope=current_scope,
                        expected_session=session_id,
                        expected_source=case.source_system,
                    )
                    ev_kind = _case_evidence_kind(semantic_kind)
                    new_ev = Evidence(
                        id=f"EVD-{uuid.uuid4().hex[:10].upper()}",
                        case_id=case.id,
                        session_id=session_id,
                        kind=ev_kind,
                        source=t_res.source,
                        source_ref=t_res.source_ref,
                        payload_json={
                            "tool_name": outcome.tool_name,
                            "task_id": outcome.task_id,
                            "batch_id": batch_res.batch_id,
                            "wave_index": outcome.wave_index,
                            "investigation_id": effective_run_id,
                            "source_binding_id": case.source_binding_id,
                            "lifecycle_state": outcome.lifecycle_state,
                            "queue_wait_ms": outcome.queue_wait_ms,
                            "started_at": outcome.started_at.isoformat()
                            if outcome.started_at
                            else None,
                            "completed_at": outcome.completed_at.isoformat()
                            if outcome.completed_at
                            else None,
                            "normalized_refs": outcome.normalized_refs.to_provenance_dict()
                            if outcome.normalized_refs
                            else None,
                            "duration_ms": outcome.duration_ms,
                            "status": t_res.status,
                            "observation_kind": semantic_kind.value,
                            "origin_observation_id": t_res.shared_attempt_id,
                            "scope_attested": t_res.scope_attested
                            and semantic_kind == ObservationKind.OBSERVED_FACT,
                            "read_use": t_res.shared_use,
                            "source_mode": t_res.source_mode,
                            "freshness_ms": t_res.freshness_ms,
                            "data": t_res.data,
                        },
                        confidence=1.0 if ev_kind == EvidenceKind.OBSERVED_FACT.value else None,
                        observed_at=t_res.observed_at,
                    )
                    self._db.add(new_ev)
                    self._db.flush()

                    obs_rec = ToolObservationRecord(
                        step=steps_executed,
                        tool_name=outcome.tool_name,
                        args=outcome.resolved_args,
                        status=t_res.status,
                        evidence_id=new_ev.id,
                        source=t_res.source,
                        source_ref=t_res.source_ref,
                        source_mode=t_res.source_mode,
                        freshness_ms=t_res.freshness_ms,
                        observed_at=t_res.observed_at,
                        data=t_res.data,
                        observation_id=t_res.shared_attempt_id,
                        read_use=t_res.shared_use,
                        semantic_kind=semantic_kind.value,
                        batch_id=batch_res.batch_id,
                        task_id=outcome.task_id,
                        duration_ms=outcome.duration_ms,
                        lifecycle_state=outcome.lifecycle_state,
                        queue_wait_ms=outcome.queue_wait_ms,
                        started_at=outcome.started_at,
                        completed_at=outcome.completed_at,
                        normalized_refs=outcome.normalized_refs.to_provenance_dict()
                        if outcome.normalized_refs
                        else None,
                    )
                    tool_observations.append(obs_rec)
                    batch_obs_records.append(obs_rec)

                    self._record_event(
                        case=case,
                        event_type="TOOL_READ_COMPLETED",
                        payload={
                            "run_id": effective_run_id,
                            "step": steps_executed,
                            "batch_id": batch_res.batch_id,
                            "task_id": outcome.task_id,
                            "wave_index": outcome.wave_index,
                            "duration_ms": outcome.duration_ms,
                            "tool_name": outcome.tool_name,
                            "args": outcome.resolved_args,
                            "status": t_res.status,
                            "evidence_id": new_ev.id,
                            "evidence_kind": ev_kind,
                            "source": t_res.source,
                            "source_ref": t_res.source_ref,
                            "source_mode": t_res.source_mode,
                            "freshness_ms": t_res.freshness_ms,
                        },
                    )

                self._record_event(
                    case=case,
                    event_type="TOOL_READ_BATCH_COMPLETED",
                    payload={
                        "run_id": effective_run_id,
                        "step": steps_executed,
                        "batch_id": batch_res.batch_id,
                        "graph_depth": batch_res.graph_depth,
                        "wave_count": batch_res.wave_count,
                        "executed_count": batch_res.executed_count,
                        "skipped_count": batch_res.skipped_count,
                        "max_observed_concurrency": batch_res.max_observed_concurrency,
                        "deterministic_replay": batch_res.deterministic_replay,
                        "wall_duration_ms": batch_res.wall_duration_ms,
                        "has_timeout": batch_res.has_timeout,
                        "replan_notes": list(batch_res.replan_notes),
                    },
                )

                step_traces.append(
                    InvestigationStepTrace(
                        step_number=steps_executed,
                        model_mode=invocation.model_mode,
                        adapter_name=invocation.adapter_name,
                        is_fallback=invocation.is_fallback,
                        plan=plan,
                        tool_observation=batch_obs_records[0] if batch_obs_records else None,
                        batch_observations=batch_obs_records,
                    )
                )

                if batch_res.deadline_exceeded:
                    stop_reason = "TIME_BUDGET_EXCEEDED"
                    case = self._safe_transition(
                        case, CaseState.ESCALATED, reason="Investigation deadline expired."
                    )
                    break

                if batch_res.has_timeout:
                    stop_reason = "PROVIDER_TIMEOUT_UNKNOWN"
                    last_decision_summary = (
                        f"Tác vụ '{batch_res.timeout_task_id}' trong đợt đọc song song bị "
                        "TIMEOUT. Giữ trạng thái UNKNOWN_OUTCOME, không thực hiện ghi."
                    )
                    case = self._safe_transition(
                        case, CaseState.UNKNOWN_OUTCOME, reason=last_decision_summary
                    )
                    expected_case_version = case.version
                    self._maybe_commit()
                    break

                if batch_res.replan_notes:
                    validation_feedback = (
                        "Partial batch feedback (other tasks succeeded): "
                        + "; ".join(batch_res.replan_notes)
                    )

                expected_case_version = case.version
                self._maybe_commit()
                continue

            # Record non-tool step trace
            step_traces.append(
                InvestigationStepTrace(
                    step_number=steps_executed,
                    model_mode=invocation.model_mode,
                    adapter_name=invocation.adapter_name,
                    is_fallback=invocation.is_fallback,
                    plan=plan,
                    tool_observation=None,
                )
            )

            if step_kind == PlanStepKind.ASK_USER:
                stop_reason = "WAITING_FOR_USER_EVIDENCE"
                case = self._safe_transition(
                    case,
                    CaseState.WAITING_EVIDENCE,
                    reason=plan.decision_summary,
                    extra_payload={"question": plan.next_step.args.get("question")},
                )
                break

            if step_kind == PlanStepKind.PROPOSE_ACTION:
                action_name = str(plan.next_step.action_type or plan.next_step.tool_name)
                goal_error: str | None = None
                if understanding.intent == IntentCategory.REFUND_DISPUTE and action_name in (
                    "propose_order_sync",
                    "ORDER_SYNC",
                ):
                    goal_error = (
                        "ACTION_GOAL_MISMATCH: The customer requested a refund. Read "
                        "get_refund_history and propose_refund; do not substitute ORDER_SYNC."
                    )
                elif action_name in ("propose_refund", "REFUND_EXECUTE") and not any(
                    observation.tool_name == "get_refund_history" and observation.status == "OK"
                    for observation in tool_observations
                ):
                    goal_error = (
                        "MISSING_REFUND_HISTORY: Read get_refund_history before proposing a refund."
                    )
                if goal_error:
                    self._record_event(
                        case=case,
                        event_type="PLAN_REVISED",
                        payload={"run_id": effective_run_id, "reason": goal_error},
                    )
                    if replans_used < self._max_replans:
                        replans_used += 1
                        validation_feedback = goal_error
                        expected_case_version = case.version
                        self._maybe_commit()
                        continue
                    case = self._safe_transition(
                        case, CaseState.WAITING_EVIDENCE, reason=goal_error
                    )
                    stop_reason = "ACTION_GOAL_OR_EVIDENCE_BLOCKED"
                    break
                if (
                    case.source_system == "COMMERCE_HTTP"
                    and action_name
                    in ("propose_order_sync", "ORDER_SYNC", "propose_refund", "REFUND_EXECUTE")
                    and replans_used < self._max_replans
                ):
                    has_ord_tool = any(
                        t.status == "OK" and t.tool_name == "get_order" for t in tool_observations
                    )
                    has_pay_tool = any(
                        t.status == "OK"
                        and t.tool_name in ("get_payment_record", "find_payment_candidates")
                        for t in tool_observations
                    )
                    replan_reason: str | None = None
                    if not has_ord_tool:
                        replan_reason = (
                            f"MISSING_EVIDENCE_CATEGORY(order): Before proposing {action_name}, "
                            "execute READ_TOOL 'get_order' in this investigation run to observe "
                            "authoritative order status, total_vnd, and version."
                        )
                    elif not has_pay_tool:
                        replan_reason = (
                            f"MISSING_EVIDENCE_CATEGORY(payment): Before proposing {action_name}, "
                            "execute READ_TOOL 'get_payment_record' (or 'find_payment_candidates') "
                            "in this investigation run to verify authoritative payment status and "
                            "order_id linkage."
                        )
                    elif action_name in ("propose_order_sync", "ORDER_SYNC") and (
                        plan.next_step.args.get("expected_order_version") is None
                        and plan.next_step.args.get("expected_version") is None
                    ):
                        replan_reason = (
                            "MISSING_REQUIRED_ARGUMENT(expected_order_version): Include the exact "
                            "integer `expected_order_version` from your `get_order` observation "
                            "in `next_step.args` before proposing ORDER_SYNC."
                        )

                    if replan_reason is not None:
                        replans_used += 1
                        validation_feedback = replan_reason
                        self._record_event(
                            case=case,
                            event_type="PLAN_REVISED",
                            payload={
                                "run_id": effective_run_id,
                                "step": steps_executed,
                                "replan_attempt": replans_used,
                                "max_replans": self._max_replans,
                                "reason": replan_reason,
                            },
                        )
                        expected_case_version = case.version
                        self._maybe_commit()
                        continue

                case, stop_reason = self._handle_propose_action(
                    case=case,
                    session_id=session_id,
                    run_id=effective_run_id,
                    action_name=action_name,
                    args=plan.next_step.args,
                    decision_summary=plan.decision_summary,
                    tool_observations=tool_observations,
                    proposed_action_ids=proposed_action_ids,
                    risk_signal_ids=risk_signal_ids,
                )
                break

            if step_kind == PlanStepKind.ESCALATE:
                stop_reason = "ESCALATED_BY_PLANNER"
                self._maybe_record_escalation_risk_signal(
                    case=case,
                    session_id=session_id,
                    args=plan.next_step.args,
                    tool_observations=tool_observations,
                    risk_signal_ids=risk_signal_ids,
                )
                case = self._safe_transition(
                    case,
                    CaseState.ESCALATED,
                    reason=plan.decision_summary,
                )
                break

            if step_kind == PlanStepKind.STOP:
                stop_reason = "PLANNER_STOPPED"
                if case.state == CaseState.INVESTIGATING.value:
                    no_action = self._read_no_action_postcondition(case, tool_observations)
                    target = (
                        CaseState.UNKNOWN_OUTCOME
                        if plan.next_step.args.get("reason") == "PROVIDER_TIMEOUT"
                        else CaseState.NO_ACTION
                        if no_action
                        else CaseState.WAITING_EVIDENCE
                    )
                    if target == CaseState.NO_ACTION:
                        stop_reason = "NO_ACTION_CONFIRMED"
                        self._record_event(
                            case=case,
                            event_type="NO_ACTION_CONFIRMED",
                            payload={"run_id": effective_run_id, **no_action},
                        )
                    case = self._safe_transition(
                        case,
                        target,
                        reason=plan.decision_summary,
                    )
                break

        else:
            # Exited while loop because steps_executed reached self._max_steps (QA T17)
            stop_reason = "STEP_LIMIT_REACHED"
            last_decision_summary = (
                f"Đạt giới hạn số bước điều tra tối đa ({self._max_steps} bước) "
                "mà chưa có kết luận cuối cùng; chuyển sang ESCALATED."
            )
            self._record_event(
                case=case,
                event_type="STEP_BUDGET_REACHED",
                payload={
                    "run_id": effective_run_id,
                    "steps_executed": steps_executed,
                    "max_steps": self._max_steps,
                },
            )
            case = self._safe_transition(
                case,
                CaseState.ESCALATED,
                reason=last_decision_summary,
            )

        # Finalize investigation run event
        if memory_scope and checkpoint_version is not None:
            try:
                with self._db.begin_nested():
                    finish_memory(self._db, memory_scope, checkpoint_version)
            except (SQLAlchemyError, MemoryConflictError) as exc:
                emit_memory_log("FALLBACK", memory_source="SHARED", error_code=type(exc).__name__)
        all_evidence_ids = list(
            self._db.scalars(
                select(Evidence.id)
                .where(Evidence.case_id == case.id, Evidence.session_id == session_id)
                .order_by(Evidence.observed_at.asc())
            ).all()
        )

        self._record_event(
            case=case,
            event_type="INVESTIGATION_COMPLETED",
            payload={
                "run_id": effective_run_id,
                "job_status": "COMPLETED",
                "final_state": case.state,
                "stop_reason": stop_reason,
                "steps_executed": steps_executed,
                "replans_used": replans_used,
                "total_tokens_used": total_tokens_used,
                "model_mode": self._adapter.mode.value,
                "adapter_name": self._adapter.adapter_name,
                "is_fallback": self._adapter.mode.value == "DEMO_RULES",
                "decision_summary": last_decision_summary,
                "known_evidence_refs": all_evidence_ids,
                "unknowns": last_unknowns,
                "proposed_action_ids": proposed_action_ids,
                "risk_signal_ids": risk_signal_ids,
            },
        )

        self._maybe_commit()
        if self._manage_transactions:
            self._db.refresh(case)

        return InvestigationRunResult(
            run_id=effective_run_id,
            case_id=case.id,
            session_id=session_id,
            final_state=case.state,
            case_version=case.version,
            model_mode=self._adapter.mode,
            adapter_name=self._adapter.adapter_name,
            is_fallback=(self._adapter.mode.value == "DEMO_RULES"),
            steps_executed=steps_executed,
            replans_used=replans_used,
            total_tokens_used=total_tokens_used,
            stop_reason=stop_reason,
            decision_summary=last_decision_summary,
            known_evidence_refs=all_evidence_ids,
            unknowns=last_unknowns,
            hypotheses=last_hypotheses,
            understanding=understanding,
            step_traces=step_traces,
            proposed_action_ids=proposed_action_ids,
            risk_signal_ids=risk_signal_ids,
            planner_rounds=steps_executed,
            total_tool_executions=total_tool_executions,
            started_tool_executions=total_tool_executions,
            completed_tool_executions=completed_tool_executions,
            skipped_tool_tasks=skipped_tool_tasks,
            discarded_late_results=discarded_late_results,
            total_queue_wait_ms=total_queue_wait_ms,
            batch_count=batch_count,
            max_concurrent_reads=max_concurrent_reads,
            graph_depths=graph_depths,
        )

    @staticmethod
    def _set_policy_context(
        registry: ReadToolRegistry,
        case: Case,
        observations: list[ToolObservationRecord],
        *,
        intent: IntentCategory,
    ) -> None:
        reads = {item.tool_name: item.data for item in observations if item.status == "OK"}
        order_envelope = reads.get("get_order", {})
        order = (
            {}
            if order_envelope.get("is_ambiguous")
            else order_envelope.get("order", order_envelope)
        )
        payment_envelope = reads.get("get_payment_record", {})
        payment = payment_envelope.get("payment", payment_envelope)
        if not payment:
            candidates = reads.get("find_payment_candidates", {})
            matches = candidates.get("candidates") or []
            if len(matches) == 1 and not (
                candidates.get("is_ambiguous") or candidates.get("unanchored_amount_search")
            ):
                payment = matches[0]
        registry.policy_context = context_from_payment(
            operation=operation_for_case(case.type, intent=intent),
            simulator=case.source_system == "SIMULATOR",
            order=order,
            payment=payment,
        )

    @staticmethod
    def _collect_authoritative_provenance(
        tool_observations: list[ToolObservationRecord],
    ) -> tuple[set[str], dict[str, dict[str, Any]], list[str]]:
        """Extract verified entity IDs and provenance from OBSERVED_FACT tool observations.

        Returns `(observed_order_ids, observed_payments_by_id, authoritative_evidence_ids)`.
        Only includes orders that were unambiguously found (`found=True, is_ambiguous=False`)
        and payments from non-ambiguous provider queries (`is_ambiguous=False`).
        """
        observed_order_ids: set[str] = set()
        observed_payments: dict[str, dict[str, Any]] = {}
        evidence_ids: list[str] = []

        for obs in tool_observations:
            if (
                obs.status != "OK"
                or obs.semantic_kind not in (None, ObservationKind.OBSERVED_FACT)
                or obs.read_use in {"CACHE_HIT", "FLIGHT_FOLLOWER"}
                or obs.tool_name in {"get_policy", "get_incident_experience"}
                or obs.source == "EXPERIENCE_MEMORY"
            ):
                continue
            refs = normalize_tool_output(
                obs.tool_name,
                ToolResult(
                    tool_name=obs.tool_name,
                    status=obs.status,
                    source=obs.source,
                    source_ref=obs.source_ref,
                    source_mode=obs.source_mode,
                    observed_at=obs.observed_at,
                    data=obs.data,
                ),
            )
            if (
                refs.scope_mismatch
                or refs.is_ambiguous
                or refs.requires_identifier
                or refs.truncated
            ):
                continue
            if obs.tool_name == "get_order" and refs.order_id:
                observed_order_ids.add(refs.order_id)
                evidence_ids.append(obs.evidence_id)
            if (
                obs.tool_name in ("get_payment_record", "find_payment_candidates")
                and refs.payment_id
            ):
                raw = obs.data.get("payment")
                if not isinstance(raw, dict):
                    candidates = obs.data.get("candidates")
                    raw = (
                        candidates[0]
                        if isinstance(candidates, list) and len(candidates) == 1
                        else obs.data
                    )
                if isinstance(raw, dict):
                    observed_payments[refs.payment_id] = raw
                    evidence_ids.append(obs.evidence_id)

        return observed_order_ids, observed_payments, evidence_ids

    def _handle_propose_action(
        self,
        *,
        case: Case,
        session_id: str,
        run_id: str,
        action_name: str,
        args: dict[str, Any],
        decision_summary: str,
        tool_observations: list[ToolObservationRecord],
        proposed_action_ids: list[str],
        risk_signal_ids: list[str],
    ) -> tuple[Case, str]:
        """Deterministic Backend Policy Gate before persisting any AI ActionProposal.

        Hard Invariants:
        1. Never trusts customer claims or LLM assertions.
        2. Verifies argument types defensively (never raises HTTP 500 on malformed model args).
        3. Verifies authoritative `OBSERVED_FACT` provenance: the target `order_id` and
           `payment_id` must have been read from authoritative tools during this Case's run.
        4. Verifies Order / Payment / Merchant relationships in PostgreSQL:
           - `payment.order_id == order.id` (an `ORDER_SYNC` or `REFUND_EXECUTE` can NEVER use a
             successful payment belonging to another order).
           - Valid merchant ID (`payment.merchant_id`), matching `amount` and `currency`,
             `payment.status == "SUCCESS"`, and `payment.verified_at IS NOT NULL`.
        5. Never executes writes directly; only creates an `ActionProposal(status=PROPOSED)`.
        """
        observed_orders, observed_payments, fact_evidence_ids = (
            self._collect_authoritative_provenance(tool_observations)
        )

        normalized_action = (
            ActionType.ORDER_SYNC.value
            if action_name in ("propose_order_sync", "ORDER_SYNC")
            else ActionType.REFUND_EXECUTE.value
            if action_name in ("propose_refund", "REFUND_EXECUTE")
            else ActionType.HOLD_ORDER.value
        )

        # A claimed identifier grants no authority, but an explicitly requested
        # target/reference constrains which verified source may satisfy this Case.
        claim_rows = self._db.scalars(
            select(Evidence).where(
                Evidence.case_id == case.id,
                Evidence.session_id == session_id,
                Evidence.kind == EvidenceKind.CLAIM.value,
            )
        ).all()
        claim_text = "\n".join(str(row.payload_json.get("text") or "") for row in claim_rows)
        intake = analyze_vietnamese_complaint(claim_text, case_type=case.type)
        requested_orders = set(intake.extracted_order_ids)
        references = set(intake.extracted_payment_refs)
        selected_payment = (
            self._db.scalar(
                select(SimPayment).where(
                    SimPayment.id == args.get("payment_id"), SimPayment.session_id == session_id
                )
            )
            if isinstance(args.get("payment_id"), str)
            else None
        )

        def identifier_matches(requested: str, actual: str) -> bool:
            return actual == requested or any(
                actual.startswith(requested + sep) for sep in ("-", "_")
            )

        selected_order_id = str(args.get("order_id") or "")
        wrong_target = len(requested_orders) == 1 and not any(
            identifier_matches(requested, selected_order_id) for requested in requested_orders
        )
        wrong_reference = bool(
            references
            and selected_payment
            and not any(
                identifier_matches(requested, actual)
                for requested in references
                for actual in (selected_payment.id, selected_payment.provider_ref)
            )
        )
        # Legacy MOCK provider aliases can insert a session suffix in the middle
        # of a reference. Accept that mapping only when the scoped source query
        # explicitly resolved the requested reference to one exact payment.
        if wrong_reference and selected_payment:
            # Seeded demo aliases insert exactly a 12-digit hexadecimal fixture
            # suffix. Merely echoing a requested ref while returning a candidate
            # found by order_id does not establish an alias relationship.
            demo_alias_matches = any(
                re.fullmatch(r"(?:MOMO|BANK)_(?:TXN|ORD)_[A-Z0-9]+", requested)
                and re.fullmatch(
                    re.escape(requested.rsplit("_", 1)[0])
                    + r"_[A-F0-9]{12}_"
                    + re.escape(requested.rsplit("_", 1)[1]),
                    selected_payment.provider_ref,
                )
                for requested in references
            )
            alias_verified = any(
                observation.tool_name == "find_payment_candidates"
                and selected_payment.source_mode == "MOCK"
                and demo_alias_matches
                and observation.status == "OK"
                and observation.data.get("queried_provider_ref") in references
                and not observation.data.get("is_ambiguous")
                and len(observation.data.get("candidates") or []) == 1
                and observation.data["candidates"][0].get("payment_id") == selected_payment.id
                for observation in tool_observations
            )
            wrong_reference = not alias_verified
        if normalized_action in (ActionType.ORDER_SYNC.value, ActionType.REFUND_EXECUTE.value) and (
            wrong_target or wrong_reference
        ):
            self._record_event(
                case=case,
                event_type="TASK_REFERENCE_CONFLICT",
                payload={
                    "run_id": run_id,
                    "attempted_action": normalized_action,
                    "reason": "REQUEST_TARGET_OR_REFERENCE_MISMATCH",
                },
            )
            case = self._safe_transition(
                case,
                CaseState.WAITING_EVIDENCE,
                reason="Cần xác nhận lại mã đơn hoặc mã giao dịch được khách chỉ định.",
            )
            return case, "REQUEST_REFERENCE_CONFLICT"

        # 1. Require authoritative tool observations first
        if not fact_evidence_ids:
            risk = self._create_risk_signal(
                case=case,
                session_id=session_id,
                category=RiskCategory.UNVERIFIED_PAYMENT.value,
                level=RiskLevel.HIGH.value,
                response=RiskResponse.HOLD_ACTION.value,
                evidence_refs=[],
                details={"reason": "AI attempted to propose action without reading any tool facts"},
            )
            risk_signal_ids.append(risk.id)
            self._record_event(
                case=case,
                event_type="UNSAFE_PROPOSAL_BLOCKED",
                payload={
                    "run_id": run_id,
                    "attempted_action": normalized_action,
                    "reason": "NO_OBSERVED_FACT_EVIDENCE",
                    "risk_signal_id": risk.id,
                },
            )
            case = self._safe_transition(
                case,
                CaseState.WAITING_EVIDENCE,
                reason="Chặn đề xuất hành động: Chưa có bằng chứng OBSERVED_FACT từ hệ thống.",
            )
            return case, "UNVERIFIED_PROPOSAL_BLOCKED"

        # 2. Validate ORDER_SYNC proposal
        if normalized_action == ActionType.ORDER_SYNC.value:
            raw_order_id = args.get("order_id")
            raw_payment_id = args.get("payment_id")
            raw_amount = args.get("amount")
            raw_currency = args.get("currency")
            raw_exp_order_version = args.get("expected_order_version")
            raw_exp_version_alias = args.get("expected_version")

            # Prompt 14.6 Fix 1 & 2: Reject contradictory version aliases and non-strict integers
            has_canonical_ver = raw_exp_order_version is not None
            has_alias_ver = raw_exp_version_alias is not None
            contradictory_ver_aliases = (
                has_canonical_ver
                and has_alias_ver
                and raw_exp_order_version != raw_exp_version_alias
            )
            raw_exp_version = raw_exp_order_version if has_canonical_ver else raw_exp_version_alias

            if (
                not isinstance(raw_order_id, str)
                or not raw_order_id.strip()
                or not isinstance(raw_payment_id, str)
                or not raw_payment_id.strip()
                or contradictory_ver_aliases
                or (raw_amount is not None and (not is_strict_int(raw_amount) or raw_amount <= 0))
                or (
                    raw_currency is not None
                    and (not isinstance(raw_currency, str) or not raw_currency.strip())
                )
                or (
                    raw_exp_version is not None
                    and (not is_strict_int(raw_exp_version) or raw_exp_version < 1)
                )
            ):
                block_reason = (
                    "CONTRADICTORY_VERSION_ALIASES"
                    if contradictory_ver_aliases
                    else "INVALID_ACTION_ARGUMENTS"
                )
                self._record_event(
                    case=case,
                    event_type="UNSAFE_PROPOSAL_BLOCKED",
                    payload={
                        "run_id": run_id,
                        "attempted_action": "ORDER_SYNC",
                        "reason": block_reason,
                    },
                )
                case = self._safe_transition(
                    case,
                    CaseState.ESCALATED,
                    reason=(
                        "Chặn đề xuất ORDER_SYNC do tham số đầu ra từ model không hợp lệ "
                        f"({block_reason})."
                    ),
                )
                return case, f"{block_reason}_BLOCKED"

            order_id = raw_order_id.strip()
            payment_id = raw_payment_id.strip()

            # For real external COMMERCE_HTTP cases, validate authoritative MiniStore records
            # observed via HTTP tools (rather than local SimOrder/SimPayment simulator tables).
            if case.source_system == "COMMERCE_HTTP" and case.source_binding_id:
                from app.models.monitoring import CommerceSourceBinding
                from app.monitoring.service import build_connector_for_binding

                # Prompt 14.6 Fix 2: COMMERCE_HTTP state-changing proposals MUST explicitly
                # supply target expected_order_version — NEVER silently substitute latest version!
                if raw_exp_version is None:
                    self._record_event(
                        case=case,
                        event_type="UNSAFE_PROPOSAL_BLOCKED",
                        payload={
                            "run_id": run_id,
                            "attempted_action": "ORDER_SYNC",
                            "reason": "MISSING_EXPECTED_ORDER_VERSION",
                            "order_id": order_id,
                            "payment_id": payment_id,
                        },
                    )
                    case = self._safe_transition(
                        case,
                        CaseState.WAITING_EVIDENCE,
                        reason=(
                            "Chặn đề xuất ORDER_SYNC: Agent phải cung cấp rõ "
                            "expected_order_version từ bằng chứng quan sát."
                        ),
                    )
                    return case, "MISSING_EXPECTED_VERSION_BLOCKED"

                proposed_version = int(raw_exp_version)

                # Prompt 14.7 Fix 3: Require exact structured current-run returned evidence
                # for BOTH order_id AND payment_id (NEVER rely on tool args or substring matches
                # and NEVER fall back to unrelated fact_evidence_ids[:4]!).
                current_run_ev_ids = [
                    t.evidence_id for t in tool_observations if t.status == "OK" and t.evidence_id
                ]
                current_run_ev_rows = (
                    list(
                        self._db.scalars(
                            select(Evidence).where(Evidence.id.in_(current_run_ev_ids))
                        ).all()
                    )
                    if current_run_ev_ids
                    else []
                )

                order_ev_refs: list[str] = []
                payment_ev_refs: list[str] = []
                for ev_row in current_run_ev_rows:
                    p_json = ev_row.payload_json or {}
                    inner = p_json.get("data") if isinstance(p_json.get("data"), dict) else p_json
                    if not isinstance(inner, dict):
                        continue
                    # Exact structured order record returned by get_order ({"order": {...}})
                    ord_rec = inner.get("order") if isinstance(inner.get("order"), dict) else inner
                    if (
                        isinstance(ord_rec, dict)
                        and (
                            str(ord_rec.get("id") or "") == order_id
                            or str(ord_rec.get("order_id") or "") == order_id
                        )
                        and ("status" in ord_rec or "total_vnd" in ord_rec or "version" in ord_rec)
                        and "amount_vnd" not in ord_rec
                        and "provider" not in ord_rec
                    ):
                        order_ev_refs.append(ev_row.id)
                    # Exact structured payment record returned by get_payment_record
                    pay_rec = (
                        inner.get("payment") if isinstance(inner.get("payment"), dict) else inner
                    )
                    if (
                        isinstance(pay_rec, dict)
                        and (
                            str(pay_rec.get("id") or "") == payment_id
                            or str(pay_rec.get("payment_id") or "") == payment_id
                        )
                        and (
                            "amount_vnd" in pay_rec
                            or "provider" in pay_rec
                            or "order_id" in pay_rec
                        )
                    ):
                        payment_ev_refs.append(ev_row.id)
                    # Exact structured candidate returned by find_payment_candidates
                    cands = inner.get("candidates")
                    if isinstance(cands, list):
                        for cand in cands:
                            if isinstance(cand, dict) and (
                                str(cand.get("id") or "") == payment_id
                                or str(cand.get("payment_id") or "") == payment_id
                            ):
                                payment_ev_refs.append(ev_row.id)
                                break

                relevant_ev_refs = list(dict.fromkeys(order_ev_refs + payment_ev_refs))
                http_prov_ok = bool(order_ev_refs) and bool(payment_ev_refs)

                binding = self._db.get(CommerceSourceBinding, case.source_binding_id)
                http_order: dict[str, Any] | None = None
                http_payment: dict[str, Any] | None = None
                if binding is not None:
                    try:
                        conn = build_connector_for_binding(binding)
                        http_order = conn.get_order(order_id)["data"]
                        http_payment = conn.get_payment(payment_id)["data"]
                    except Exception:  # noqa: BLE001
                        http_order = None
                        http_payment = None

                # Independently verify merchant, session, world_epoch, link, amount, currency
                auth_order_ver: int | None = None
                if isinstance(http_order, dict) and is_strict_int(http_order.get("version")):
                    auth_order_ver = int(http_order["version"])

                scope_ok = True
                if binding is not None and isinstance(http_order, dict):
                    ord_merchant = http_order.get("merchant_id")
                    ord_csess = http_order.get("commerce_session_id")
                    ord_epoch = http_order.get("world_epoch")
                    if ord_merchant and str(ord_merchant) != binding.merchant_id:
                        scope_ok = False
                    if ord_csess and str(ord_csess) != binding.commerce_session_id:
                        scope_ok = False
                    if ord_epoch is not None and int(ord_epoch) != binding.commerce_world_epoch:
                        scope_ok = False
                if binding is not None and isinstance(http_payment, dict):
                    pay_merchant = http_payment.get("merchant_id")
                    pay_csess = http_payment.get("commerce_session_id")
                    if pay_merchant and str(pay_merchant) != binding.merchant_id:
                        scope_ok = False
                    if pay_csess and str(pay_csess) != binding.commerce_session_id:
                        scope_ok = False

                auth_amount = (
                    int(http_payment.get("amount_vnd") or 0)
                    if isinstance(http_payment, dict)
                    else 0
                )
                order_total = (
                    int(http_order.get("total_vnd") or -1) if isinstance(http_order, dict) else -1
                )
                agent_amount_ok = raw_amount is None or int(raw_amount) == auth_amount
                agent_currency_ok = raw_currency is None or raw_currency.strip().upper() == "VND"

                # Prompt 14.6 Fix 2: Reject stale version explicitly (request fresh investigation)
                if (
                    http_prov_ok
                    and scope_ok
                    and auth_order_ver is not None
                    and proposed_version != auth_order_ver
                ):
                    self._record_event(
                        case=case,
                        event_type="UNSAFE_PROPOSAL_BLOCKED",
                        payload={
                            "run_id": run_id,
                            "attempted_action": "ORDER_SYNC",
                            "reason": "STALE_ORDER_VERSION",
                            "order_id": order_id,
                            "payment_id": payment_id,
                            "proposed_version": proposed_version,
                            "authoritative_version": auth_order_ver,
                        },
                    )
                    case = self._safe_transition(
                        case,
                        CaseState.WAITING_EVIDENCE,
                        reason=(
                            f"Từ chối đề xuất lỗi thời: Agent đề xuất version {proposed_version} "
                            f"nhưng phiên bản hiện tại là {auth_order_ver}. Cần điều tra lại."
                        ),
                    )
                    return case, "STALE_VERSION_REJECTED"

                http_verified = (
                    http_prov_ok
                    and scope_ok
                    and isinstance(http_order, dict)
                    and isinstance(http_payment, dict)
                    and str(http_payment.get("order_id") or "") == order_id
                    and str(http_payment.get("status") or "").upper() in ("SUCCEEDED", "SUCCESS")
                    and auth_amount > 0
                    and auth_amount == order_total
                    and agent_amount_ok
                    and agent_currency_ok
                    and auth_order_ver is not None
                    and proposed_version == auth_order_ver
                )
                if not http_verified or http_order is None or http_payment is None:
                    detail_reason = "COMMERCE_HTTP_PAYMENT_NOT_VERIFIED"
                    if not http_prov_ok:
                        detail_reason = "MISSING_CURRENT_RUN_PROVENANCE"
                    elif not scope_ok:
                        detail_reason = "MERCHANT_SCOPE_MISMATCH"
                    elif not agent_amount_ok:
                        detail_reason = "PAYMENT_AMOUNT_MISMATCH"
                    elif not agent_currency_ok:
                        detail_reason = "PAYMENT_CURRENCY_MISMATCH"

                    # Prompt 14.7 Fix 3: Do NOT attach a permanent HOLD_ACTION risk signal
                    # solely for missing evidence when a subsequent investigation can collect it!
                    risk_id: str | None = None
                    if detail_reason != "MISSING_CURRENT_RUN_PROVENANCE":
                        risk = self._create_risk_signal(
                            case=case,
                            session_id=session_id,
                            category=RiskCategory.UNVERIFIED_PAYMENT.value,
                            level=RiskLevel.HIGH.value,
                            response=RiskResponse.HOLD_ACTION.value,
                            evidence_refs=relevant_ev_refs,
                            details={
                                "attempted_action": "ORDER_SYNC",
                                "block_reason": detail_reason,
                                "order_id": order_id,
                                "payment_id": payment_id,
                            },
                        )
                        risk_signal_ids.append(risk.id)
                        risk_id = risk.id
                    self._record_event(
                        case=case,
                        event_type="UNSAFE_PROPOSAL_BLOCKED",
                        payload={
                            "run_id": run_id,
                            "attempted_action": "ORDER_SYNC",
                            "reason": detail_reason,
                            "risk_signal_id": risk_id,
                        },
                    )
                    case = self._safe_transition(
                        case,
                        CaseState.WAITING_EVIDENCE,
                        reason=f"Chặn ORDER_SYNC ({detail_reason}): dữ liệu Commerce chưa hợp lệ.",
                    )
                    return case, "UNVERIFIED_PAYMENT_BLOCKED"

                proposal = ActionProposal(
                    id=f"PROP-{uuid.uuid4().hex[:10].upper()}",
                    case_id=case.id,
                    session_id=session_id,
                    investigation_run_id=run_id,
                    action_type=ActionType.ORDER_SYNC.value,
                    params_json={
                        "order_id": order_id,
                        "payment_id": payment_id,
                        "merchant_id": binding.merchant_id if binding else "",
                        "amount": auth_amount,
                        "currency": "VND",
                        "expected_order_version": proposed_version,
                    },
                    evidence_refs=relevant_ev_refs,
                    expected_version=case.version,
                    risk_level=RiskLevel.LOW.value,
                    status=ActionProposalStatus.PROPOSED.value,
                    created_at=datetime.now(UTC),
                )
                self._db.add(proposal)
                self._db.flush()
                proposed_action_ids.append(proposal.id)
                self._record_event(
                    case=case,
                    event_type="ACTION_PROPOSED",
                    payload={
                        "run_id": run_id,
                        "proposal_id": proposal.id,
                        "action_type": proposal.action_type,
                        "params_json": proposal.params_json,
                        "evidence_refs": proposal.evidence_refs,
                        "status": proposal.status,
                    },
                )
                case = self._safe_transition(
                    case,
                    CaseState.WAITING_APPROVAL,
                    reason=decision_summary,
                    extra_payload={"proposal_id": proposal.id, "action_type": proposal.action_type},
                )
                return case, "ACTION_PROPOSED"

            # Check authoritative evidence provenance: both order_id and payment_id must have
            # been observed in this investigation's tool reads!
            has_provenance = (order_id in observed_orders) and (payment_id in observed_payments)

            order = self._db.scalar(
                select(SimOrder).where(
                    SimOrder.session_id == session_id,
                    SimOrder.id == order_id,
                )
            )
            payment = self._db.scalar(
                select(SimPayment).where(
                    SimPayment.session_id == session_id,
                    SimPayment.id == payment_id,
                )
            )

            matching_payments = list(
                self._db.scalars(
                    select(SimPayment).where(
                        SimPayment.session_id == session_id,
                        SimPayment.order_id == order_id,
                    )
                ).all()
            )

            # HARD INVARIANT 1:
            # - payment.order_id MUST equal order.id (never use another order's payment!)
            # - payment.merchant_id must be valid and non-empty
            # - authoritative evidence provenance must exist
            # - payment must be verified SUCCESS with matching amount and currency
            is_same_order_payment = (
                order is not None
                and payment is not None
                and payment.order_id is not None
                and payment.order_id == order.id
            )
            is_merchant_valid = (
                payment is not None
                and bool(payment.merchant_id and payment.merchant_id.strip())
                and payment.source_mode == (order.source_mode if order else "MOCK")
            )
            is_payment_verified = (
                has_provenance
                and is_same_order_payment
                and is_merchant_valid
                and payment is not None
                and order is not None
                and payment.status == PaymentStatus.SUCCESS.value
                and payment.verified_at is not None
                and payment.result_code == 0
                and payment.amount == order.amount
                and payment.currency == order.currency
                and (raw_amount is None or int(raw_amount) == order.amount)
                and len(matching_payments) == 1
                and matching_payments[0].id == payment.id
            )

            if not is_payment_verified or order is None or payment is None:
                block_reason = (
                    "MISSING_AUTHORITATIVE_EVIDENCE_PROVENANCE"
                    if not has_provenance
                    else "CROSS_ORDER_PAYMENT_MISMATCH"
                    if (payment is not None and order is not None and payment.order_id != order.id)
                    else "PAYMENT_NOT_VERIFIED_SUCCESS"
                )
                risk = self._create_risk_signal(
                    case=case,
                    session_id=session_id,
                    category=RiskCategory.UNVERIFIED_PAYMENT.value,
                    level=RiskLevel.HIGH.value,
                    response=RiskResponse.HOLD_ACTION.value,
                    evidence_refs=fact_evidence_ids,
                    details={
                        "attempted_action": "ORDER_SYNC",
                        "block_reason": block_reason,
                        "order_id": order_id,
                        "payment_id": payment_id,
                        "payment_bound_order_id": payment.order_id if payment else None,
                        "payment_merchant_id": payment.merchant_id if payment else None,
                        "payment_status": payment.status if payment else "MISSING",
                        "has_provenance": has_provenance,
                        "verified_at": (
                            payment.verified_at.isoformat()
                            if (payment and payment.verified_at)
                            else None
                        ),
                    },
                )
                risk_signal_ids.append(risk.id)
                self._record_event(
                    case=case,
                    event_type="UNSAFE_PROPOSAL_BLOCKED",
                    payload={
                        "run_id": run_id,
                        "attempted_action": "ORDER_SYNC",
                        "reason": block_reason,
                        "risk_signal_id": risk.id,
                    },
                )
                case = self._safe_transition(
                    case,
                    CaseState.WAITING_EVIDENCE,
                    reason=(
                        f"Chặn đề xuất ORDER_SYNC ({block_reason}): Bản ghi thanh toán không thuộc "
                        "đơn hàng này, thiếu provenance hoặc chưa được xác thực SUCCESS."
                    ),
                )
                return case, "UNVERIFIED_PAYMENT_BLOCKED"

            proposal = ActionProposal(
                id=f"PROP-{uuid.uuid4().hex[:10].upper()}",
                case_id=case.id,
                session_id=session_id,
                investigation_run_id=run_id,
                action_type=ActionType.ORDER_SYNC.value,
                params_json={
                    "order_id": order.id,
                    "payment_id": payment.id,
                    "merchant_id": payment.merchant_id,
                    "amount": payment.amount,
                    "currency": payment.currency,
                    "expected_order_version": order.version,
                },
                evidence_refs=fact_evidence_ids,
                expected_version=case.version,
                risk_level=RiskLevel.LOW.value,
                status=ActionProposalStatus.PROPOSED.value,
                created_at=datetime.now(UTC),
            )
            self._db.add(proposal)
            self._db.flush()
            proposed_action_ids.append(proposal.id)

            self._record_event(
                case=case,
                event_type="ACTION_PROPOSED",
                payload={
                    "run_id": run_id,
                    "proposal_id": proposal.id,
                    "action_type": proposal.action_type,
                    "params_json": proposal.params_json,
                    "evidence_refs": proposal.evidence_refs,
                    "status": proposal.status,
                },
            )
            case = self._safe_transition(
                case,
                CaseState.WAITING_APPROVAL,
                reason=decision_summary,
                extra_payload={"proposal_id": proposal.id, "action_type": proposal.action_type},
            )
            return case, "ACTION_PROPOSED"

        # 3. Validate REFUND_EXECUTE proposal against authoritative payment & refund history
        if normalized_action == ActionType.REFUND_EXECUTE.value:
            raw_payment_id = args.get("payment_id")
            raw_order_id = args.get("order_id")
            raw_amount = args.get("amount")

            if (
                not isinstance(raw_payment_id, str)
                or not raw_payment_id.strip()
                or (raw_order_id is not None and not isinstance(raw_order_id, str))
                or not is_strict_int(raw_amount)
                or int(raw_amount) <= 0
            ):
                self._record_event(
                    case=case,
                    event_type="UNSAFE_PROPOSAL_BLOCKED",
                    payload={
                        "run_id": run_id,
                        "attempted_action": "REFUND_EXECUTE",
                        "reason": "INVALID_ACTION_ARGUMENTS",
                    },
                )
                case = self._safe_transition(
                    case,
                    CaseState.ESCALATED,
                    reason="Chặn đề xuất hoàn tiền do tham số đầu ra từ model không hợp lệ.",
                )
                return case, "INVALID_ACTION_ARGUMENTS_BLOCKED"

            payment_id = raw_payment_id.strip()
            order_id = raw_order_id.strip() if isinstance(raw_order_id, str) else ""
            req_amount = int(raw_amount)

            has_provenance = (payment_id in observed_payments) and (
                not order_id or order_id in observed_orders
            )

            payment = self._db.scalar(
                select(SimPayment).where(
                    SimPayment.session_id == session_id,
                    SimPayment.id == payment_id,
                )
            )

            is_order_match = not order_id or (payment is not None and payment.order_id == order_id)

            if (
                not has_provenance
                or not is_order_match
                or payment is None
                or payment.status != PaymentStatus.SUCCESS.value
                or payment.verified_at is None
                or not (payment.merchant_id and payment.merchant_id.strip())
            ):
                risk = self._create_risk_signal(
                    case=case,
                    session_id=session_id,
                    category=RiskCategory.UNVERIFIED_PAYMENT.value,
                    level=RiskLevel.HIGH.value,
                    response=RiskResponse.HOLD_ACTION.value,
                    evidence_refs=fact_evidence_ids,
                    details={
                        "reason": (
                            "Cannot propose refund on unverified, cross-order, "
                            "or unprovenanced payment"
                        ),
                        "payment_id": payment_id,
                        "order_id": order_id,
                        "has_provenance": has_provenance,
                        "is_order_match": is_order_match,
                    },
                )
                risk_signal_ids.append(risk.id)
                self._record_event(
                    case=case,
                    event_type="UNSAFE_PROPOSAL_BLOCKED",
                    payload={
                        "run_id": run_id,
                        "attempted_action": "REFUND_EXECUTE",
                        "reason": "UNVERIFIED_OR_CROSS_ORDER_PAYMENT",
                        "risk_signal_id": risk.id,
                    },
                )
                case = self._safe_transition(
                    case,
                    CaseState.WAITING_EVIDENCE,
                    reason=(
                        "Chặn đề xuất hoàn tiền: Giao dịch gốc chưa xác thực SUCCESS, "
                        "không khớp đơn hàng hoặc thiếu provenance."
                    ),
                )
                return case, "UNVERIFIED_PAYMENT_BLOCKED"

            existing_refunds = self._db.scalars(
                select(SimRefund).where(
                    SimRefund.session_id == session_id,
                    SimRefund.payment_id == payment.id,
                    SimRefund.status.in_(
                        [
                            RefundStatus.COMPLETED.value,
                            RefundStatus.PENDING.value,
                            RefundStatus.UNKNOWN.value,
                        ]
                    ),
                )
            ).all()

            used_balance = sum(
                r.completed_amount
                if r.status == RefundStatus.COMPLETED.value
                else r.requested_amount
                for r in existing_refunds
            )
            remaining_balance = payment.amount - used_balance
            target_amount = req_amount

            if remaining_balance <= 0 or target_amount > remaining_balance:
                cat = (
                    RiskCategory.DUPLICATE_REFUND.value
                    if remaining_balance <= 0
                    else RiskCategory.LIMIT_EXCEEDED.value
                )
                risk = self._create_risk_signal(
                    case=case,
                    session_id=session_id,
                    category=cat,
                    level=RiskLevel.HIGH.value,
                    response=RiskResponse.HOLD_ACTION.value,
                    evidence_refs=fact_evidence_ids,
                    details={
                        "payment_id": payment.id,
                        "payment_amount": payment.amount,
                        "used_balance": used_balance,
                        "remaining_balance": remaining_balance,
                        "requested_amount": target_amount,
                    },
                )
                risk_signal_ids.append(risk.id)
                self._record_event(
                    case=case,
                    event_type="UNSAFE_PROPOSAL_BLOCKED",
                    payload={
                        "run_id": run_id,
                        "attempted_action": "REFUND_EXECUTE",
                        "reason": cat,
                        "risk_signal_id": risk.id,
                    },
                )
                case = self._safe_transition(
                    case,
                    CaseState.ESCALATED,
                    reason=(
                        f"Chặn đề xuất hoàn tiền ({cat}): Số dư khả dụng = "
                        f"{remaining_balance} VND, yêu cầu = {target_amount} VND."
                    ),
                )
                return case, "REFUND_RISK_BLOCKED"

            proposal_risk = (
                RiskLevel.HIGH.value if target_amount > 500000 else RiskLevel.MEDIUM.value
            )
            proposal = ActionProposal(
                id=f"PROP-{uuid.uuid4().hex[:10].upper()}",
                case_id=case.id,
                session_id=session_id,
                investigation_run_id=run_id,
                action_type=ActionType.REFUND_EXECUTE.value,
                params_json={
                    "payment_id": payment.id,
                    "order_id": payment.order_id,
                    "merchant_id": payment.merchant_id,
                    "amount": target_amount,
                    "currency": payment.currency,
                    "reason": str(args.get("reason") or decision_summary),
                },
                evidence_refs=fact_evidence_ids,
                expected_version=case.version,
                risk_level=proposal_risk,
                status=ActionProposalStatus.PROPOSED.value,
                created_at=datetime.now(UTC),
            )
            self._db.add(proposal)
            self._db.flush()
            proposed_action_ids.append(proposal.id)

            self._record_event(
                case=case,
                event_type="ACTION_PROPOSED",
                payload={
                    "run_id": run_id,
                    "proposal_id": proposal.id,
                    "action_type": proposal.action_type,
                    "params_json": proposal.params_json,
                    "evidence_refs": proposal.evidence_refs,
                    "status": proposal.status,
                },
            )
            case = self._safe_transition(
                case,
                CaseState.WAITING_APPROVAL,
                reason=decision_summary,
                extra_payload={"proposal_id": proposal.id, "action_type": proposal.action_type},
            )
            return case, "ACTION_PROPOSED"

        # 4. HOLD_ORDER proposal
        proposal = ActionProposal(
            id=f"PROP-{uuid.uuid4().hex[:10].upper()}",
            case_id=case.id,
            session_id=session_id,
            investigation_run_id=run_id,
            action_type=ActionType.HOLD_ORDER.value,
            params_json=dict(args),
            evidence_refs=fact_evidence_ids,
            expected_version=case.version,
            risk_level=RiskLevel.MEDIUM.value,
            status=ActionProposalStatus.PROPOSED.value,
            created_at=datetime.now(UTC),
        )
        self._db.add(proposal)
        self._db.flush()
        proposed_action_ids.append(proposal.id)
        case = self._safe_transition(
            case,
            CaseState.WAITING_APPROVAL,
            reason=decision_summary,
            extra_payload={"proposal_id": proposal.id, "action_type": proposal.action_type},
        )
        return case, "ACTION_PROPOSED"

    def _maybe_record_escalation_risk_signal(
        self,
        *,
        case: Case,
        session_id: str,
        args: dict[str, Any],
        tool_observations: list[ToolObservationRecord],
        risk_signal_ids: list[str],
    ) -> None:
        """Record a scoped RiskSignal (REVIEW / HOLD_ACTION) on refund or payment risk."""
        fact_ids = [obs.evidence_id for obs in tool_observations if obs.tool_name != "get_policy"]
        raw_cat = str(args.get("risk_category") or "").strip().upper()

        has_refund_obs = any(obs.tool_name == "get_refund_history" for obs in tool_observations)
        if not raw_cat and not has_refund_obs:
            return

        if raw_cat in ("DUPLICATE_REFUND", "PENDING_REFUND_CONFLICT"):
            category = RiskCategory.DUPLICATE_REFUND.value
            response = RiskResponse.HOLD_ACTION.value
            level = RiskLevel.HIGH.value
        elif raw_cat == "LIMIT_EXCEEDED":
            category = RiskCategory.LIMIT_EXCEEDED.value
            response = RiskResponse.HOLD_ACTION.value
            level = RiskLevel.HIGH.value
        else:
            category = RiskCategory.ANOMALOUS_PATTERN.value
            response = RiskResponse.REVIEW.value
            level = RiskLevel.MEDIUM.value

        risk = self._create_risk_signal(
            case=case,
            session_id=session_id,
            category=category,
            level=level,
            response=response,
            evidence_refs=fact_ids,
            details={
                "note": (
                    "Tín hiệu rủi ro phục vụ kiểm soát nghiệp vụ (REVIEW/HOLD_ACTION); "
                    "không phải kết luận gian lận của khách hàng."
                ),
                **args,
            },
        )
        risk_signal_ids.append(risk.id)

    def _create_risk_signal(
        self,
        *,
        case: Case,
        session_id: str,
        category: str,
        level: str,
        response: str,
        evidence_refs: list[str],
        details: dict[str, Any],
    ) -> RiskSignal:
        risk = RiskSignal(
            id=f"RSK-{uuid.uuid4().hex[:10].upper()}",
            case_id=case.id,
            session_id=session_id,
            category=category,
            level=level,
            evidence_refs=evidence_refs,
            response=response,
            details_json=details,
            created_at=datetime.now(UTC),
        )
        self._db.add(risk)
        self._db.flush()
        return risk

    def _record_event(
        self,
        *,
        case: Case,
        event_type: str,
        payload: dict[str, Any],
    ) -> CaseEvent:
        payload = dict(payload)
        context = get_execution_context()
        if context is not None and context.session_id == case.session_id:
            payload.setdefault("world_epoch", context.world_epoch)
            payload.setdefault("job_id", context.job_id)
        else:
            state = self._db.get(SupervisorState, case.session_id)
            payload.setdefault("world_epoch", state.world_epoch if state else 1)
        evt = CaseEvent(
            id=f"EVT-{uuid.uuid4().hex[:12].upper()}",
            case_id=case.id,
            session_id=case.session_id,
            type=event_type,
            payload_json=payload,
            created_at=datetime.now(UTC),
        )
        self._db.add(evt)
        self._db.flush()
        return evt

    def _safe_transition(
        self,
        case: Case,
        target_state: CaseState,
        *,
        reason: str,
        extra_payload: dict[str, Any] | None = None,
    ) -> Case:
        current_enum = CaseState(case.state)
        if current_enum == target_state:
            return case
        if can_transition(current_enum, target_state):
            return transition_case(
                self._db,
                case,
                target_state,
                reason=reason,
                extra_payload=extra_payload,
            )
        return case
