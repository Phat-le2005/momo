"""Bounded Dependency-Aware Read-Tool Scheduler with Shared Process-Local Governor (B1.1).

Hard Safety & Concurrency Invariants:
1. Read-only ONLY: dispatches exclusively through `ReadToolRegistry.execute(...)`.
2. Zero cross-thread SQLAlchemy Session sharing: in parallel mode, every worker opens its own
   short-lived Session via `session_factory()` and constructs an isolated `ReadToolRegistry`.
3. Process-local global resource governance: `GlobalReadGovernor` enforces bounded concurrency
   across all concurrent investigations in the process (global cap + per-source-binding cap) using
   a single shared `ThreadPoolExecutor`. Note: limits are process-local, not cluster-wide.
4. Permits are released ONLY in the worker's `finally` block after the underlying operation
   terminates — timed-out or cancelled operations never prematurely release permits.
5. Thread-safe cancellation: workers check an atomic `CancellationToken`; mutable ORM-backed
   `check_guard` callbacks execute exclusively on the coordinator thread.
6. Explicit task lifecycle & budget accounting: every started task consumes 1 read-budget unit
   (even if timed out or discarded as a late result); never-started tasks do not.
7. Deterministic replay mode (`deterministic_replay=True` or `max_concurrency == 1`): executes
   strictly sequentially in deterministic topological order on `sequential_registry` for Track A.
"""

from __future__ import annotations

import concurrent.futures
import json
import logging
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.ai_core.schemas import ReadTaskSpec
from app.ai_core.shared_reads import SharedReadAdmission
from app.ai_core.task_graph import (
    NormalizedEntityRefs,
    ScopeExpectation,
    ValidatedTaskGraph,
    make_tool_signature,
    normalize_tool_output,
    resolve_task_arguments,
)
from app.ai_core.telemetry import JobCancelledError
from app.connectors.read_tools import ReadToolRegistry, ToolResult
from app.db.session import get_sessionmaker
from app.knowledge.policy_lookup import PolicyContext

TaskLifecycleState = Literal[
    "PLANNED",
    "VALIDATED",
    "QUEUED",
    "STARTED",
    "COMPLETED",
    "FAILED",
    "TIMED_OUT",
    "CANCELLED",
    "SKIPPED_DEPENDENCY",
    "SKIPPED_BUDGET",
    "SKIPPED_DEADLINE",
    "SKIPPED_DUPLICATE",
    "SKIPPED_AFTER_TIMEOUT",
    "DISCARDED_LATE_RESULT",
]

TaskOutcomeStatus = Literal[
    "EXECUTED",
    "SKIPPED_DEPENDENCY",
    "SKIPPED_BUDGET",
    "SKIPPED_DEADLINE",
    "SKIPPED_DUPLICATE",
    "SKIPPED_AFTER_TIMEOUT",
    "CANCELLED",
    "DISCARDED_LATE_RESULT",
    "ERROR",
]

SchedulingMode = Literal["dependency_ready", "wave"]


class CancellationToken:
    """Thread-safe cancellation token shared between coordinator and read worker threads."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._reason: str | None = None

    def cancel(self, reason: str = "CANCELLED") -> None:
        with self._lock:
            if self._reason is None:
                self._reason = reason
            self._event.set()

    def is_cancelled(self) -> bool:
        return self._event.is_set()

    @property
    def reason(self) -> str | None:
        with self._lock:
            return self._reason


class GlobalReadGovernor:
    """Process-local bounded executor and permit governor shared across concurrent investigations.

    Limits enforced (process-local only):
    - `max_global_reads`: maximum concurrent read-tool executions across all investigations.
    - `max_per_source_reads`: maximum concurrent reads per source binding / merchant key.
    Permits are acquired with deadline- and cancellation-aware waiting and released strictly
    when the underlying worker operation finishes (never prematurely on timeout/cancel).
    """

    def __init__(
        self,
        *,
        max_global_reads: int = 6,
        max_per_source_reads: int = 4,
    ) -> None:
        self.max_global_reads = max(1, int(max_global_reads))
        self.max_per_source_reads = max(1, min(int(max_per_source_reads), self.max_global_reads))
        self._cond = threading.Condition(threading.Lock())
        self._active_global = 0
        self._peak_global = 0
        self._active_by_source: dict[str, int] = {}
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=self.max_global_reads,
            thread_name_prefix="b1-shared-read",
        )

    @property
    def active_global(self) -> int:
        with self._cond:
            return self._active_global

    @property
    def peak_global(self) -> int:
        with self._cond:
            return self._peak_global

    def active_for_source(self, source_key: str) -> int:
        with self._cond:
            return self._active_by_source.get(source_key, 0)

    def acquire(
        self,
        source_key: str,
        *,
        deadline_monotonic: float | None = None,
        cancel_token: CancellationToken | None = None,
    ) -> tuple[bool, int, str | None]:
        """Acquire global + per-source permits with deadline-aware waiting."""
        wait_start_ns = time.perf_counter_ns()
        with self._cond:
            while True:
                if cancel_token is not None and cancel_token.is_cancelled():
                    waited_ms = max(0, int((time.perf_counter_ns() - wait_start_ns) / 1_000_000))
                    return False, waited_ms, cancel_token.reason or "CANCELLED"

                if deadline_monotonic is not None and time.monotonic() >= deadline_monotonic:
                    waited_ms = max(0, int((time.perf_counter_ns() - wait_start_ns) / 1_000_000))
                    return False, waited_ms, "DEADLINE_EXCEEDED_IN_QUEUE"

                src_active = self._active_by_source.get(source_key, 0)
                if (
                    self._active_global < self.max_global_reads
                    and src_active < self.max_per_source_reads
                ):
                    self._active_global += 1
                    if self._active_global > self._peak_global:
                        self._peak_global = self._active_global
                    new_src = src_active + 1
                    self._active_by_source[source_key] = new_src
                    waited_ms = max(0, int((time.perf_counter_ns() - wait_start_ns) / 1_000_000))
                    return True, waited_ms, None

                if deadline_monotonic is not None:
                    remaining = deadline_monotonic - time.monotonic()
                    if remaining <= 0:
                        waited_ms = max(
                            0, int((time.perf_counter_ns() - wait_start_ns) / 1_000_000)
                        )
                        return False, waited_ms, "DEADLINE_EXCEEDED_IN_QUEUE"
                    wait_slice = min(0.02, remaining)
                else:
                    wait_slice = 0.02
                self._cond.wait(timeout=wait_slice)

    def release(self, source_key: str) -> None:
        """Release permits strictly after the underlying read operation has terminated."""
        with self._cond:
            if self._active_global > 0:
                self._active_global -= 1
            cur = self._active_by_source.get(source_key, 0)
            if cur <= 1:
                self._active_by_source.pop(source_key, None)
            else:
                self._active_by_source[source_key] = cur - 1
            self._cond.notify_all()

    def submit(
        self, fn: Callable[..., Any], *args: Any, **kwargs: Any
    ) -> concurrent.futures.Future[Any]:
        return self._executor.submit(fn, *args, **kwargs)

    def shutdown(self, wait: bool = False) -> None:
        self._executor.shutdown(wait=wait, cancel_futures=True)


_GOVERNOR_LOCK = threading.Lock()
_GLOBAL_GOVERNOR: GlobalReadGovernor | None = None


def get_global_read_governor(
    *,
    max_global_reads: int | None = None,
    max_per_source_reads: int | None = None,
) -> GlobalReadGovernor:
    """Return the process-local shared GlobalReadGovernor."""
    global _GLOBAL_GOVERNOR
    with _GOVERNOR_LOCK:
        if _GLOBAL_GOVERNOR is None:
            from app.core.config import get_settings

            settings = get_settings()
            _GLOBAL_GOVERNOR = GlobalReadGovernor(
                max_global_reads=max_global_reads or settings.agent_max_global_parallel_reads,
                max_per_source_reads=(
                    max_per_source_reads or settings.agent_max_source_parallel_reads
                ),
            )
        return _GLOBAL_GOVERNOR


def reset_global_read_governor(
    *,
    max_global_reads: int = 6,
    max_per_source_reads: int = 4,
) -> GlobalReadGovernor:
    """Reset the process-local governor (intended for isolated unit/concurrency tests)."""
    global _GLOBAL_GOVERNOR
    with _GOVERNOR_LOCK:
        if _GLOBAL_GOVERNOR is not None:
            _GLOBAL_GOVERNOR.shutdown(wait=False)
        _GLOBAL_GOVERNOR = GlobalReadGovernor(
            max_global_reads=max_global_reads,
            max_per_source_reads=max_per_source_reads,
        )
        return _GLOBAL_GOVERNOR


@contextmanager
def bounded_read_permit(
    governor: GlobalReadGovernor,
    source_key: str,
    *,
    deadline: float,
    check_guard: Callable[[str], None] | None = None,
) -> Iterator[None]:
    """Bound legacy single reads using the same process governor as graph execution."""
    while True:
        if check_guard is not None:
            check_guard("waiting_for_single_read_permit")
        if time.monotonic() >= deadline:
            raise TimeoutError("Investigation expired waiting for read permit")
        acquired, _, _ = governor.acquire(
            source_key, deadline_monotonic=min(deadline, time.monotonic() + 0.02)
        )
        if acquired:
            break
    try:
        yield
    finally:
        governor.release(source_key)


@dataclass(frozen=True)
class ScheduledTaskOutcome:
    """Deterministic per-task execution & lifecycle record returned by `ReadTaskScheduler`."""

    task_id: str
    batch_id: str
    wave_index: int
    tool_name: str
    resolved_args: dict[str, Any]
    outcome_status: TaskOutcomeStatus
    lifecycle_state: TaskLifecycleState = "COMPLETED"
    started: bool = False
    tool_result: ToolResult | None = None
    normalized_refs: NormalizedEntityRefs | None = None
    failure_category: str | None = None
    skip_reason: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    queue_wait_ms: int = 0
    duration_ms: int = 0


@dataclass(frozen=True)
class BatchExecutionResult:
    """Aggregate summary of executing a validated READ_TOOL_BATCH DAG."""

    batch_id: str
    graph_depth: int
    wave_count: int
    max_configured_concurrency: int
    max_observed_concurrency: int
    deterministic_replay: bool
    task_outcomes: tuple[ScheduledTaskOutcome, ...]
    executed_count: int
    started_count: int
    completed_count: int
    skipped_count: int
    cancelled_count: int
    discarded_late_count: int
    has_timeout: bool
    timeout_task_id: str | None
    budget_exhausted: bool
    deadline_exceeded: bool
    wall_duration_ms: int
    total_queue_wait_ms: int = 0
    scheduling_mode: SchedulingMode = "dependency_ready"
    replan_notes: tuple[str, ...] = field(default_factory=tuple)
    physical_dispatch_count: int = 0
    cache_hit_count: int = 0
    flight_follower_count: int = 0


class ReadTaskScheduler:
    """Executes a `ValidatedTaskGraph` with bounded shared concurrency or deterministic replay."""

    def __init__(
        self,
        *,
        session_id: str,
        case_id: str | None = None,
        shared_admission: SharedReadAdmission | None = None,
        source_system: str = "SIMULATOR",
        source_binding_id: str | None = None,
        scope_expectation: ScopeExpectation | None = None,
        policy_context: PolicyContext | None = None,
        max_concurrency: int = 3,
        deterministic_replay: bool = False,
        scheduling_mode: SchedulingMode = "dependency_ready",
        governor: GlobalReadGovernor | None = None,
        session_factory: Callable[[], Session] | None = None,
        tool_executor_factory: Callable[[], Callable[[str, dict[str, Any]], ToolResult]]
        | None = None,
    ) -> None:
        self._session_id = session_id
        self._case_id = case_id
        self._shared_admission = shared_admission
        self._source_system = (source_system or "SIMULATOR").strip().upper()
        self._source_binding_id = source_binding_id
        self._scope_expectation = scope_expectation
        self._policy_context = policy_context
        self._max_concurrency = max(1, int(max_concurrency))
        self._deterministic_replay = bool(deterministic_replay) or self._max_concurrency == 1
        self._scheduling_mode: SchedulingMode = scheduling_mode
        self._governor = governor or get_global_read_governor()
        self._session_factory = session_factory or get_sessionmaker()
        self._tool_executor_factory = tool_executor_factory
        self._source_key = f"{self._source_system}:{self._source_binding_id or self._session_id}"

    def _run_isolated_read(
        self,
        tool_name: str,
        resolved_args: dict[str, Any],
        *,
        timeout_seconds: float | None = None,
        simulate_timeout: bool = False,
    ) -> ToolResult:
        """Run one read tool in a thread-isolated DB session (never shares caller ORM Session)."""
        if self._tool_executor_factory is not None:
            executor = self._tool_executor_factory()
            return executor(tool_name, resolved_args)

        with self._session_factory() as worker_db:
            registry = ReadToolRegistry(
                worker_db,
                self._session_id,
                source_system=self._source_system,
                source_binding_id=self._source_binding_id,
                case_id=self._case_id,
            )
            if self._policy_context is not None:
                registry.policy_context = self._policy_context
            return registry.execute(
                tool_name,
                resolved_args,
                timeout_seconds=timeout_seconds,
                simulate_timeout=simulate_timeout,
            )

    def execute_graph(
        self,
        graph: ValidatedTaskGraph,
        *,
        sequential_registry: ReadToolRegistry | None = None,
        already_executed_signatures: set[str] | None = None,
        already_refreshed_signatures: set[str] | None = None,
        remaining_read_budget: int | None = None,
        deadline_monotonic: float | None = None,
        check_guard: Callable[[str], None] | None = None,
        cancel_token: CancellationToken | None = None,
        simulate_timeout: bool = False,
        refresh_tickets: Mapping[str, str] | None = None,
    ) -> BatchExecutionResult:
        """Execute `graph`, respecting dependencies, global permits, budget, and deadlines."""
        tickets = dict(refresh_tickets or {})
        if tickets and (
            self._shared_admission is None or tickets.keys() - graph.tasks_by_id.keys()
        ):
            raise ValueError("INVALID_SERVER_REFRESH_TASKS")
        batch_id = f"BATCH-{uuid.uuid4().hex[:10].upper()}"
        batch_start_ns = time.perf_counter_ns()
        token = cancel_token or CancellationToken()
        seen_sigs: set[str] = set(already_executed_signatures or set())
        refreshed_sigs = (
            already_refreshed_signatures if already_refreshed_signatures is not None else set()
        )
        budget_left = remaining_read_budget

        wave_index_by_id: dict[str, int] = {}
        for w_idx, w_tids in enumerate(graph.waves):
            for tid in w_tids:
                wave_index_by_id[tid] = w_idx

        completed_results: dict[str, tuple[ReadTaskSpec, ToolResult]] = {}
        outcomes_by_id: dict[str, ScheduledTaskOutcome] = {}
        replan_notes: list[str] = []

        has_timeout = False
        timeout_task_id: str | None = None
        budget_exhausted = False
        deadline_exceeded = False
        max_observed_concurrency = 0
        total_queue_wait_ms = 0

        inflight_lock = threading.Lock()
        inflight_count = 0
        started_tasks: dict[str, datetime] = {}
        physical_dispatches: set[str] = set()

        def _remaining_seconds() -> float | None:
            if deadline_monotonic is None:
                return None
            return max(0.0, deadline_monotonic - time.monotonic())

        def _make_skipped(
            task: ReadTaskSpec,
            *,
            outcome_status: TaskOutcomeStatus,
            lifecycle_state: TaskLifecycleState,
            reason: str,
            failure_category: str | None = None,
            resolved_args: dict[str, Any] | None = None,
            queue_wait_ms: int = 0,
        ) -> ScheduledTaskOutcome:
            return ScheduledTaskOutcome(
                task_id=task.task_id,
                batch_id=batch_id,
                wave_index=wave_index_by_id[task.task_id],
                tool_name=task.tool_name,
                resolved_args=dict(resolved_args if resolved_args is not None else task.args),
                outcome_status=outcome_status,
                lifecycle_state=lifecycle_state,
                started=False,
                failure_category=failure_category,
                skip_reason=reason,
                queue_wait_ms=queue_wait_ms,
            )

        def _prepare_task(
            tid: str,
        ) -> tuple[dict[str, Any] | None, ScheduledTaskOutcome | None]:
            """Validate deps, resolve arg_refs, check dedup/budget/deadline on coordinator."""
            nonlocal budget_left, budget_exhausted, deadline_exceeded
            task = graph.tasks_by_id[tid]

            if token.is_cancelled():
                return None, _make_skipped(
                    task,
                    outcome_status="CANCELLED",
                    lifecycle_state="CANCELLED",
                    reason=f"Investigation cancelled ({token.reason or 'CANCELLED'}).",
                    failure_category="CONTROLLER_REVOKED",
                )

            if has_timeout:
                return None, _make_skipped(
                    task,
                    outcome_status="SKIPPED_AFTER_TIMEOUT",
                    lifecycle_state="SKIPPED_AFTER_TIMEOUT",
                    reason="Skipped after upstream/peer provider TIMEOUT.",
                    failure_category="PROVIDER_TIMEOUT",
                )

            if deadline_monotonic is not None and time.monotonic() >= deadline_monotonic:
                deadline_exceeded = True
                return None, _make_skipped(
                    task,
                    outcome_status="SKIPPED_DEADLINE",
                    lifecycle_state="SKIPPED_DEADLINE",
                    reason="Investigation wall-clock deadline reached before dispatch.",
                    failure_category="SCHEDULER_DEADLINE",
                )

            failed_dep = next(
                (
                    dep
                    for dep in task.depends_on
                    if dep not in completed_results or completed_results[dep][1].status != "OK"
                ),
                None,
            )
            if failed_dep is not None:
                reason = f"Task '{tid}' skipped because dependency '{failed_dep}' did not succeed."
                replan_notes.append(reason)
                return None, _make_skipped(
                    task,
                    outcome_status="SKIPPED_DEPENDENCY",
                    lifecycle_state="SKIPPED_DEPENDENCY",
                    reason=reason,
                    failure_category="DEPENDENCY_FAILURE",
                )

            resolved_args, resolve_err = resolve_task_arguments(
                task,
                completed_results,
                scope=self._scope_expectation,
                source_system=self._source_system,
            )
            if resolve_err is not None or resolved_args is None:
                reason = resolve_err or f"Task '{tid}' failed argument resolution."
                replan_notes.append(reason)
                cat = (
                    "AMBIGUOUS_UPSTREAM" if "ambiguous" in reason.lower() else "DEPENDENCY_FAILURE"
                )
                return None, _make_skipped(
                    task,
                    outcome_status="SKIPPED_DEPENDENCY",
                    lifecycle_state="SKIPPED_DEPENDENCY",
                    reason=reason,
                    failure_category=cat,
                )

            sig = make_tool_signature(task.tool_name, resolved_args)
            if self._shared_admission is not None and task.fresh_read_reason:
                return None, _make_skipped(
                    task,
                    outcome_status="SKIPPED_DUPLICATE",
                    lifecycle_state="SKIPPED_DUPLICATE",
                    reason="REFRESH_REQUIRES_SERVER_AUTHORIZATION",
                    resolved_args=resolved_args,
                )
            if (
                sig in seen_sigs
                and tid not in tickets
                and (not task.fresh_read_reason or sig in refreshed_sigs)
            ):
                reason = (
                    f"Task '{tid}' ({task.tool_name}) skipped: identical read already executed."
                )
                replan_notes.append(reason)
                return None, _make_skipped(
                    task,
                    outcome_status="SKIPPED_DUPLICATE",
                    lifecycle_state="SKIPPED_DUPLICATE",
                    reason=reason,
                    resolved_args=resolved_args,
                )

            if budget_left is not None and budget_left <= 0:
                budget_exhausted = True
                reason = f"Task '{tid}' skipped: logical read-tool budget exhausted."
                replan_notes.append(reason)
                return None, _make_skipped(
                    task,
                    outcome_status="SKIPPED_BUDGET",
                    lifecycle_state="SKIPPED_BUDGET",
                    reason=reason,
                    resolved_args=resolved_args,
                )

            if budget_left is not None:
                budget_left -= 1
            if sig in seen_sigs:
                refreshed_sigs.add(sig)
            seen_sigs.add(sig)
            return resolved_args, None

        def shared_guard(stage: str) -> None:
            if token.is_cancelled():
                raise JobCancelledError(token.reason or "READ_CANCELLED")
            if check_guard is not None:
                check_guard(stage)

        def _exec_worker(
            task: ReadTaskSpec,
            resolved_args: dict[str, Any],
            *,
            use_sequential: bool,
            use_governor: bool,
            permit_reserved: bool = False,
        ) -> ScheduledTaskOutcome:
            nonlocal inflight_count, max_observed_concurrency, total_queue_wait_ms
            w_idx = wave_index_by_id[task.task_id]
            queue_wait_ms = 0
            permit_acquired = permit_reserved

            if use_governor:
                acquired, queue_wait_ms, rej = self._governor.acquire(
                    self._source_key,
                    deadline_monotonic=deadline_monotonic,
                    cancel_token=token,
                )
                with inflight_lock:
                    total_queue_wait_ms += queue_wait_ms
                if not acquired:
                    is_cancel = rej != "DEADLINE_EXCEEDED_IN_QUEUE"
                    return _make_skipped(
                        task,
                        outcome_status="CANCELLED" if is_cancel else "SKIPPED_DEADLINE",
                        lifecycle_state="CANCELLED" if is_cancel else "SKIPPED_DEADLINE",
                        reason=f"Did not start while waiting for read permit ({rej}).",
                        failure_category=(
                            "CONTROLLER_REVOKED" if is_cancel else "SCHEDULER_DEADLINE"
                        ),
                        resolved_args=resolved_args,
                        queue_wait_ms=queue_wait_ms,
                    )
                permit_acquired = True

            try:
                # Final pre-start check after acquiring permit
                if token.is_cancelled():
                    return _make_skipped(
                        task,
                        outcome_status="CANCELLED",
                        lifecycle_state="CANCELLED",
                        reason=f"Cancelled before start ({token.reason or 'CANCELLED'}).",
                        failure_category="CONTROLLER_REVOKED",
                        resolved_args=resolved_args,
                        queue_wait_ms=queue_wait_ms,
                    )
                rem = _remaining_seconds()
                if rem is not None and rem <= 0.0:
                    return _make_skipped(
                        task,
                        outcome_status="SKIPPED_DEADLINE",
                        lifecycle_state="SKIPPED_DEADLINE",
                        reason="Investigation deadline expired before read start.",
                        failure_category="SCHEDULER_DEADLINE",
                        resolved_args=resolved_args,
                        queue_wait_ms=queue_wait_ms,
                    )

                with inflight_lock:
                    # Serialize the actual start with coordinator cancellation snapshots.
                    if token.is_cancelled():
                        return _make_skipped(
                            task,
                            outcome_status="CANCELLED",
                            lifecycle_state="CANCELLED",
                            reason="Cancelled before underlying read started.",
                            resolved_args=resolved_args,
                        )
                    started_tasks[task.task_id] = datetime.now(UTC)
                    inflight_count += 1
                    if inflight_count > max_observed_concurrency:
                        max_observed_concurrency = inflight_count

                t_start = datetime.now(UTC)
                t0_ns = time.perf_counter_ns()

                def dispatch() -> ToolResult:
                    with inflight_lock:
                        physical_dispatches.add(task.task_id)
                    return self._run_isolated_read(
                        task.tool_name,
                        resolved_args,
                        timeout_seconds=_remaining_seconds(),
                        simulate_timeout=simulate_timeout,
                    )

                try:
                    if self._shared_admission is None:
                        with inflight_lock:
                            physical_dispatches.add(task.task_id)
                    if self._shared_admission is not None:
                        res = self._shared_admission.execute(
                            task.tool_name,
                            resolved_args,
                            dispatch,
                            deadline_monotonic,
                            shared_guard,
                            refresh_ticket=tickets.get(task.task_id),
                        )
                    elif use_sequential:
                        if self._tool_executor_factory is not None:
                            res = self._tool_executor_factory()(task.tool_name, resolved_args)
                        elif sequential_registry is not None:
                            res = sequential_registry.execute(
                                task.tool_name,
                                resolved_args,
                                simulate_timeout=simulate_timeout,
                                timeout_seconds=rem,
                            )
                        else:
                            res = self._run_isolated_read(
                                task.tool_name,
                                resolved_args,
                                timeout_seconds=rem,
                                simulate_timeout=simulate_timeout,
                            )
                    else:
                        res = self._run_isolated_read(
                            task.tool_name,
                            resolved_args,
                            timeout_seconds=rem,
                            simulate_timeout=simulate_timeout,
                        )
                    dur_ms = max(0, int((time.perf_counter_ns() - t0_ns) / 1_000_000))
                    completed_at = datetime.now(UTC)

                    # Late-result fencing: if investigation was cancelled or timed out mid-flight
                    if token.is_cancelled() or (
                        deadline_monotonic is not None and time.monotonic() >= deadline_monotonic
                    ):
                        return ScheduledTaskOutcome(
                            task_id=task.task_id,
                            batch_id=batch_id,
                            wave_index=w_idx,
                            tool_name=task.tool_name,
                            resolved_args=resolved_args,
                            outcome_status="DISCARDED_LATE_RESULT",
                            lifecycle_state="DISCARDED_LATE_RESULT",
                            started=True,
                            tool_result=None,
                            failure_category=(
                                "CONTROLLER_REVOKED"
                                if token.is_cancelled()
                                else "SCHEDULER_DEADLINE"
                            ),
                            skip_reason=(
                                "Late result discarded after investigation cancellation "
                                f"({token.reason or 'CANCELLED'})."
                            ),
                            started_at=t_start,
                            completed_at=completed_at,
                            queue_wait_ms=queue_wait_ms,
                            duration_ms=dur_ms,
                        )

                    norm = normalize_tool_output(task.tool_name, res, scope=self._scope_expectation)
                    if res.status == "TIMEOUT":
                        lc: TaskLifecycleState = "TIMED_OUT"
                        fcat: str | None = "PROVIDER_TIMEOUT"
                    elif res.status == "ERROR":
                        lc = "FAILED"
                        fcat = (
                            "INVALID_ARGUMENTS"
                            if res.data.get("error_code") == "INVALID_TOOL_ARGUMENTS"
                            else "SOURCE_UNAVAILABLE"
                        )
                    else:
                        lc = "COMPLETED"
                        fcat = None
                    return ScheduledTaskOutcome(
                        task_id=task.task_id,
                        batch_id=batch_id,
                        wave_index=w_idx,
                        tool_name=task.tool_name,
                        resolved_args=resolved_args,
                        outcome_status="EXECUTED",
                        lifecycle_state=lc,
                        started=True,
                        tool_result=res,
                        normalized_refs=norm,
                        failure_category=fcat,
                        started_at=t_start,
                        completed_at=completed_at,
                        queue_wait_ms=queue_wait_ms,
                        duration_ms=dur_ms,
                    )
                except Exception as exc:  # noqa: BLE001
                    dur_ms = max(0, int((time.perf_counter_ns() - t0_ns) / 1_000_000))
                    err_res = ToolResult(
                        tool_name=task.tool_name,
                        status="ERROR",
                        source="TASK_SCHEDULER",
                        source_ref=f"{batch_id}:{task.task_id}",
                        source_mode=self._source_system,
                        observed_at=datetime.now(UTC),
                        freshness_ms=dur_ms,
                        data={
                            "error_code": "SCHEDULER_EXECUTION_ERROR",
                            "error": type(exc).__name__,
                            "detail": str(exc)[:240],
                            "source_system": self._source_system,
                        },
                    )
                    return ScheduledTaskOutcome(
                        task_id=task.task_id,
                        batch_id=batch_id,
                        wave_index=w_idx,
                        tool_name=task.tool_name,
                        resolved_args=resolved_args,
                        outcome_status="ERROR",
                        lifecycle_state="FAILED",
                        started=True,
                        tool_result=err_res,
                        failure_category="INTERNAL_ERROR",
                        skip_reason=str(exc)[:240],
                        started_at=t_start,
                        completed_at=datetime.now(UTC),
                        queue_wait_ms=queue_wait_ms,
                        duration_ms=dur_ms,
                    )
                finally:
                    with inflight_lock:
                        inflight_count -= 1
            finally:
                # Permit is released ONLY after the underlying operation actually terminates.
                if permit_acquired:
                    self._governor.release(self._source_key)

        def _record_outcome(out: ScheduledTaskOutcome) -> None:
            nonlocal has_timeout, timeout_task_id, deadline_exceeded, budget_left
            outcomes_by_id[out.task_id] = out
            # Refund reserved budget unit if a queued task never actually started
            if not out.started and out.outcome_status in ("CANCELLED", "SKIPPED_DEADLINE"):
                if budget_left is not None:
                    budget_left += 1
            if out.outcome_status == "SKIPPED_DEADLINE":
                deadline_exceeded = True
            if out.tool_result is not None:
                completed_results[out.task_id] = (
                    graph.tasks_by_id[out.task_id],
                    out.tool_result,
                )
                if out.tool_result.status == "TIMEOUT":
                    has_timeout = True
                    if timeout_task_id is None:
                        timeout_task_id = out.task_id
                elif out.tool_result.status == "ERROR":
                    replan_notes.append(
                        f"Task '{out.task_id}' ({out.tool_name}) returned ERROR: "
                        f"{out.tool_result.data}"
                    )

        def _run_coordinator_guard(stage: str) -> None:
            if check_guard is None:
                return
            try:
                check_guard(stage)
            except Exception as exc:
                token.cancel(f"{type(exc).__name__}:{stage}")
                raise

        # All asynchronous submissions hold a governor permit before entering the executor.
        # This bounds its queue as well as active operations; waiting investigations poll on
        # their coordinator, so a saturated merchant cannot occupy every worker thread.
        pending_ids = list(graph.topological_order)
        futures: dict[concurrent.futures.Future[ScheduledTaskOutcome], str] = {}
        submitted_args: dict[str, dict[str, Any]] = {}
        ready_since: dict[str, float] = {}
        queue_delays: dict[str, int] = {}
        abort_error: Exception | None = None

        def _eligible(tid: str) -> bool:
            if not all(dep in outcomes_by_id for dep in graph.tasks_by_id[tid].depends_on):
                return False
            if self._scheduling_mode == "wave":
                return all(
                    peer in outcomes_by_id
                    for peer in graph.topological_order
                    if wave_index_by_id[peer] < wave_index_by_id[tid]
                )
            return True

        try:
            while pending_ids or futures:
                _run_coordinator_guard("between_read_tasks")
                remaining = _remaining_seconds()
                if remaining is not None and remaining <= 0:
                    deadline_exceeded = True
                    break
                if token.is_cancelled():
                    break

                dispatched = False
                for tid in list(pending_ids):
                    if len(futures) >= self._max_concurrency:
                        break
                    if not _eligible(tid):
                        continue
                    ready_since.setdefault(tid, time.monotonic())
                    # Do not reserve logical budget until a resource permit is available.
                    # Short waits permit authoritative fencing checks even during saturation.
                    poll_deadline = time.monotonic() + 0.02
                    if deadline_monotonic is not None:
                        poll_deadline = min(poll_deadline, deadline_monotonic)
                    acquired, _, _ = self._governor.acquire(
                        self._source_key,
                        deadline_monotonic=poll_deadline,
                        cancel_token=token,
                    )
                    if not acquired:
                        break
                    try:
                        args, skipped = _prepare_task(tid)
                    except BaseException:
                        self._governor.release(self._source_key)
                        raise
                    pending_ids.remove(tid)
                    if skipped is not None or args is None:
                        self._governor.release(self._source_key)
                        assert skipped is not None  # noqa: S101
                        _record_outcome(skipped)
                        continue
                    submitted_args[tid] = args
                    queue_ms = max(0, int((time.monotonic() - ready_since[tid]) * 1000))
                    queue_delays[tid] = queue_ms
                    total_queue_wait_ms += queue_ms
                    if self._deterministic_replay:
                        # Caller-owned registry preserves the benchmark virtual clock.
                        out = _exec_worker(
                            graph.tasks_by_id[tid],
                            args,
                            use_sequential=True,
                            use_governor=False,
                            permit_reserved=True,
                        )
                        _record_outcome(replace(out, queue_wait_ms=queue_ms))
                        _run_coordinator_guard("after_sequential_read")
                    else:
                        try:
                            fut = self._governor.submit(
                                _exec_worker,
                                graph.tasks_by_id[tid],
                                args,
                                use_sequential=False,
                                use_governor=False,
                                permit_reserved=True,
                            )
                        except BaseException:
                            self._governor.release(self._source_key)
                            raise
                        futures[fut] = tid
                    dispatched = True

                if futures:
                    remaining = _remaining_seconds()
                    done, _ = concurrent.futures.wait(
                        futures,
                        timeout=min(0.02, max(0.0, remaining)) if remaining is not None else 0.02,
                        return_when=concurrent.futures.FIRST_COMPLETED,
                    )
                    # Check fencing before admitting ANY result into the dependency set.
                    _run_coordinator_guard("before_collecting_read_results")
                    for fut in sorted(
                        done, key=lambda f: graph.topological_order.index(futures[f])
                    ):
                        tid = futures.pop(fut)
                        # Actual ready-to-dispatch delay was recorded separately above.
                        out = fut.result()
                        _record_outcome(replace(out, queue_wait_ms=queue_delays.get(tid, 0)))
                elif not dispatched and pending_ids:
                    # No eligible tasks means the already validated graph was mutated.
                    if not any(_eligible(tid) for tid in pending_ids):
                        raise RuntimeError("Validated task graph no longer has an eligible node")
        except Exception as exc:
            abort_error = exc
        finally:
            if futures or pending_ids or abort_error is not None:
                with inflight_lock:
                    token.cancel(
                        "SCHEDULER_ABORTED"
                        if abort_error
                        else ("DEADLINE_EXCEEDED" if deadline_exceeded else "CANCELLED")
                    )
                    start_snapshot = dict(started_tasks)
                for fut, tid in list(futures.items()):
                    # A queued future still owns a permit. Cancellation transfers release to
                    # the coordinator; a running worker retains ownership until its finally.
                    if fut.cancel():
                        self._governor.release(self._source_key)
                    if tid in start_snapshot:
                        _record_outcome(
                            ScheduledTaskOutcome(
                                task_id=tid,
                                batch_id=batch_id,
                                wave_index=wave_index_by_id[tid],
                                tool_name=graph.tasks_by_id[tid].tool_name,
                                resolved_args=submitted_args[tid],
                                outcome_status="DISCARDED_LATE_RESULT",
                                lifecycle_state="TIMED_OUT" if deadline_exceeded else "CANCELLED",
                                started=True,
                                started_at=start_snapshot[tid],
                                failure_category="SCHEDULER_DEADLINE"
                                if deadline_exceeded
                                else "CONTROLLER_REVOKED",
                                queue_wait_ms=queue_delays.get(tid, 0),
                            )
                        )
                for tid in graph.topological_order:
                    if tid not in outcomes_by_id:
                        queue_ms = queue_delays.get(tid, 0)
                        if tid in ready_since and tid not in queue_delays:
                            queue_ms = max(0, int((time.monotonic() - ready_since[tid]) * 1000))
                            total_queue_wait_ms += queue_ms
                        _record_outcome(
                            _make_skipped(
                                graph.tasks_by_id[tid],
                                outcome_status="SKIPPED_DEADLINE"
                                if deadline_exceeded
                                else "CANCELLED",
                                lifecycle_state="SKIPPED_DEADLINE"
                                if deadline_exceeded
                                else "CANCELLED",
                                reason="Investigation deadline expired."
                                if deadline_exceeded
                                else "Investigation cancelled before read start.",
                                failure_category="SCHEDULER_DEADLINE"
                                if deadline_exceeded
                                else "CONTROLLER_REVOKED",
                                resolved_args=submitted_args.get(tid),
                                queue_wait_ms=queue_ms,
                            )
                        )

        ordered_outcomes = tuple(
            outcomes_by_id[tid] for tid in graph.topological_order if tid in outcomes_by_id
        )
        started_count = sum(1 for o in ordered_outcomes if o.started)
        completed_count = sum(
            1 for o in ordered_outcomes if o.started and o.completed_at is not None
        )
        cancelled_count = sum(1 for o in ordered_outcomes if o.lifecycle_state == "CANCELLED")
        discarded_late_count = sum(
            1
            for o in ordered_outcomes
            if o.outcome_status == "DISCARDED_LATE_RESULT"
            or o.lifecycle_state == "DISCARDED_LATE_RESULT"
        )
        # Every started task consumes a read-budget unit (never disappears on timeout/late discard)
        executed_count = started_count
        skipped_count = len(ordered_outcomes) - started_count
        wall_ms = max(0, int((time.perf_counter_ns() - batch_start_ns) / 1_000_000))

        with inflight_lock:
            physical_dispatch_count = len(physical_dispatches)
        shared_uses = [
            o.tool_result.shared_use for o in ordered_outcomes if o.tool_result is not None
        ]
        batch_result = BatchExecutionResult(
            batch_id=batch_id,
            graph_depth=graph.depth,
            wave_count=len(graph.waves),
            max_configured_concurrency=self._max_concurrency,
            max_observed_concurrency=max_observed_concurrency,
            deterministic_replay=self._deterministic_replay,
            task_outcomes=ordered_outcomes,
            executed_count=executed_count,
            started_count=started_count,
            completed_count=completed_count,
            skipped_count=skipped_count,
            cancelled_count=cancelled_count,
            discarded_late_count=discarded_late_count,
            has_timeout=has_timeout,
            timeout_task_id=timeout_task_id,
            budget_exhausted=budget_exhausted,
            deadline_exceeded=deadline_exceeded,
            wall_duration_ms=wall_ms,
            total_queue_wait_ms=total_queue_wait_ms,
            scheduling_mode=self._scheduling_mode,
            replan_notes=tuple(replan_notes),
            physical_dispatch_count=physical_dispatch_count,
            cache_hit_count=shared_uses.count("CACHE_HIT"),
            flight_follower_count=shared_uses.count("FLIGHT_FOLLOWER"),
        )

        if abort_error is not None:
            # Persist an audit to the process log even when fencing forbids writing to
            # a revoked investigation. No payload or late evidence enters this audit.
            logging.getLogger(__name__).warning(
                "READ_BATCH_ABORTED %s",
                json.dumps(
                    {
                        "batch_id": batch_result.batch_id,
                        "started_tasks": started_count,
                        "physical_dispatches": physical_dispatch_count,
                        "completed_reads": completed_count,
                        "tasks": [
                            {
                                "task_id": o.task_id,
                                "tool_name": o.tool_name,
                                "started": o.started,
                                "lifecycle_state": o.lifecycle_state,
                                "failure_category": o.failure_category,
                            }
                            for o in ordered_outcomes
                        ],
                    }
                ),
            )
            # Preserve fencing exception types while exposing complete audit/budget outcomes.
            abort_error.batch_result = batch_result  # type: ignore[attr-defined]
            raise abort_error
        return batch_result
