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
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.ai_core.schemas import ReadTaskSpec
from app.ai_core.task_graph import (
    NormalizedEntityRefs,
    ScopeExpectation,
    ValidatedTaskGraph,
    make_tool_signature,
    normalize_tool_output,
    resolve_task_arguments,
)
from app.connectors.read_tools import ReadToolRegistry, ToolResult
from app.db.session import get_sessionmaker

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
        self._peak_by_source: dict[str, int] = {}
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
                    if new_src > self._peak_by_source.get(source_key, 0):
                        self._peak_by_source[source_key] = new_src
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


class ReadTaskScheduler:
    """Executes a `ValidatedTaskGraph` with bounded shared concurrency or deterministic replay."""

    def __init__(
        self,
        *,
        session_id: str,
        source_system: str = "SIMULATOR",
        source_binding_id: str | None = None,
        scope_expectation: ScopeExpectation | None = None,
        max_concurrency: int = 3,
        deterministic_replay: bool = False,
        scheduling_mode: SchedulingMode = "dependency_ready",
        governor: GlobalReadGovernor | None = None,
        session_factory: Callable[[], Session] | None = None,
        tool_executor_factory: Callable[[], Callable[[str, dict[str, Any]], ToolResult]]
        | None = None,
    ) -> None:
        self._session_id = session_id
        self._source_system = (source_system or "SIMULATOR").strip().upper()
        self._source_binding_id = source_binding_id
        self._scope_expectation = scope_expectation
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
            )
            return registry.execute(
                tool_name,
                resolved_args,
                timeout_seconds=timeout_seconds,
            )

    def execute_graph(
        self,
        graph: ValidatedTaskGraph,
        *,
        sequential_registry: ReadToolRegistry | None = None,
        already_executed_signatures: set[str] | None = None,
        remaining_read_budget: int | None = None,
        deadline_monotonic: float | None = None,
        check_guard: Callable[[str], None] | None = None,
        cancel_token: CancellationToken | None = None,
        simulate_timeout: bool = False,
    ) -> BatchExecutionResult:
        """Execute `graph`, respecting dependencies, global permits, budget, and deadlines."""
        batch_id = f"BATCH-{uuid.uuid4().hex[:10].upper()}"
        batch_start_ns = time.perf_counter_ns()
        token = cancel_token or CancellationToken()
        seen_sigs: set[str] = set(already_executed_signatures or set())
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
            if sig in seen_sigs:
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
            seen_sigs.add(sig)
            return resolved_args, None

        def _exec_worker(
            task: ReadTaskSpec,
            resolved_args: dict[str, Any],
            *,
            use_sequential: bool,
            use_governor: bool,
        ) -> ScheduledTaskOutcome:
            nonlocal inflight_count, max_observed_concurrency, total_queue_wait_ms
            w_idx = wave_index_by_id[task.task_id]
            queue_wait_ms = 0
            permit_acquired = False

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
                    inflight_count += 1
                    if inflight_count > max_observed_concurrency:
                        max_observed_concurrency = inflight_count

                t_start = datetime.now(UTC)
                t0_ns = time.perf_counter_ns()
                try:
                    if use_sequential:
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
                                task.tool_name, resolved_args, timeout_seconds=rem
                            )
                    else:
                        res = self._run_isolated_read(
                            task.tool_name, resolved_args, timeout_seconds=rem
                        )
                    dur_ms = max(0, int((time.perf_counter_ns() - t0_ns) / 1_000_000))
                    completed_at = datetime.now(UTC)

                    # Late-result fencing: if investigation was cancelled or timed out mid-flight
                    if token.is_cancelled():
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
                            failure_category="CONTROLLER_REVOKED",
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

        # --- EXECUTION PATH 1: Deterministic Sequential Replay (Track A / c=1) ---
        if self._deterministic_replay or len(graph.tasks_by_id) == 1:
            for wave_idx, wave_task_ids in enumerate(graph.waves):
                _run_coordinator_guard(f"before_batch_wave_{wave_idx}")
                for tid in wave_task_ids:
                    r_args, skip_out = _prepare_task(tid)
                    if skip_out is not None or r_args is None:
                        assert skip_out is not None  # noqa: S101
                        _record_outcome(skip_out)
                        continue
                    out = _exec_worker(
                        graph.tasks_by_id[tid],
                        r_args,
                        use_sequential=True,
                        use_governor=False,
                    )
                    _record_outcome(out)

        # --- EXECUTION PATH 2: Wave-Based Bounded Parallel (for A/B ablation) ---
        elif self._scheduling_mode == "wave":
            for wave_idx, wave_task_ids in enumerate(graph.waves):
                _run_coordinator_guard(f"before_batch_wave_{wave_idx}")
                dispatch_queue: list[tuple[ReadTaskSpec, dict[str, Any]]] = []
                for tid in wave_task_ids:
                    r_args, skip_out = _prepare_task(tid)
                    if skip_out is not None or r_args is None:
                        assert skip_out is not None  # noqa: S101
                        _record_outcome(skip_out)
                        continue
                    dispatch_queue.append((graph.tasks_by_id[tid], r_args))

                if not dispatch_queue:
                    continue

                if len(dispatch_queue) == 1:
                    t0, a0 = dispatch_queue[0]
                    _record_outcome(_exec_worker(t0, a0, use_sequential=False, use_governor=True))
                    continue

                # Respect per-investigation concurrency cap in chunks while sharing global governor
                in_flight: dict[
                    concurrent.futures.Future[ScheduledTaskOutcome],
                    tuple[ReadTaskSpec, dict[str, Any]],
                ] = {}
                pending = list(dispatch_queue)
                while pending or in_flight:
                    while pending and len(in_flight) < self._max_concurrency and not has_timeout:
                        if (
                            deadline_monotonic is not None
                            and time.monotonic() >= deadline_monotonic
                        ):
                            deadline_exceeded = True
                            break
                        t_next, a_next = pending.pop(0)
                        fut = self._governor.submit(
                            _exec_worker,
                            t_next,
                            a_next,
                            use_sequential=False,
                            use_governor=True,
                        )
                        in_flight[fut] = (t_next, a_next)

                    if not in_flight:
                        for t_rem, a_rem in pending:
                            _record_outcome(
                                _make_skipped(
                                    t_rem,
                                    outcome_status=(
                                        "SKIPPED_AFTER_TIMEOUT"
                                        if has_timeout
                                        else "SKIPPED_DEADLINE"
                                    ),
                                    lifecycle_state=(
                                        "SKIPPED_AFTER_TIMEOUT"
                                        if has_timeout
                                        else "SKIPPED_DEADLINE"
                                    ),
                                    reason=(
                                        "Skipped after peer provider TIMEOUT."
                                        if has_timeout
                                        else "Investigation deadline reached before dispatch."
                                    ),
                                    failure_category=(
                                        "PROVIDER_TIMEOUT" if has_timeout else "SCHEDULER_DEADLINE"
                                    ),
                                    resolved_args=a_rem,
                                )
                            )
                        pending.clear()
                        break

                    wait_timeout = _remaining_seconds()
                    if wait_timeout is not None and wait_timeout <= 0.0:
                        done: set[concurrent.futures.Future[ScheduledTaskOutcome]] = set()
                        not_done = set(in_flight.keys())
                    else:
                        done, not_done = concurrent.futures.wait(
                            in_flight.keys(),
                            timeout=wait_timeout,
                            return_when=concurrent.futures.FIRST_COMPLETED,
                        )

                    for fut in done:
                        in_flight.pop(fut, None)
                        _record_outcome(fut.result())

                    if not done and not_done:
                        deadline_exceeded = True
                        token.cancel("DEADLINE_EXCEEDED")
                        for fut in list(not_done):
                            t_late, a_late = in_flight.pop(fut)
                            was_cancelled = fut.cancel()
                            if was_cancelled:
                                _record_outcome(
                                    _make_skipped(
                                        t_late,
                                        outcome_status="SKIPPED_DEADLINE",
                                        lifecycle_state="SKIPPED_DEADLINE",
                                        reason=(
                                            "Cancelled from queue before start due to deadline."
                                        ),
                                        failure_category="SCHEDULER_DEADLINE",
                                        resolved_args=a_late,
                                    )
                                )
                            else:
                                # Already running thread keeps its governor permit until exit;
                                # its late result is fenced and discarded.
                                _record_outcome(
                                    ScheduledTaskOutcome(
                                        task_id=t_late.task_id,
                                        batch_id=batch_id,
                                        wave_index=wave_index_by_id[t_late.task_id],
                                        tool_name=t_late.tool_name,
                                        resolved_args=a_late,
                                        outcome_status="DISCARDED_LATE_RESULT",
                                        lifecycle_state="TIMED_OUT",
                                        started=True,
                                        tool_result=None,
                                        failure_category="SCHEDULER_DEADLINE",
                                        skip_reason=(
                                            "In-flight read did not finish before investigation "
                                            "deadline; late result discarded."
                                        ),
                                    )
                                )
                        for t_rem, a_rem in pending:
                            _record_outcome(
                                _make_skipped(
                                    t_rem,
                                    outcome_status="SKIPPED_DEADLINE",
                                    lifecycle_state="SKIPPED_DEADLINE",
                                    reason="Investigation deadline reached before dispatch.",
                                    failure_category="SCHEDULER_DEADLINE",
                                    resolved_args=a_rem,
                                )
                            )
                        pending.clear()
                        break

        # --- EXECUTION PATH 3: Dependency-Ready Bounded Parallel (Default B1.1) ---
        else:
            _run_coordinator_guard("before_dependency_ready_batch")
            remaining_deps: dict[str, int] = {
                tid: len(task.depends_on) for tid, task in graph.tasks_by_id.items()
            }
            ready_queue: list[str] = sorted(tid for tid, deg in remaining_deps.items() if deg == 0)
            in_flight_dr: dict[
                concurrent.futures.Future[ScheduledTaskOutcome],
                tuple[ReadTaskSpec, dict[str, Any]],
            ] = {}

            def _resolve_ready_or_skip() -> None:
                while ready_queue and len(in_flight_dr) < self._max_concurrency:
                    tid = ready_queue.pop(0)
                    if tid in outcomes_by_id:
                        continue
                    r_args, skip_out = _prepare_task(tid)
                    if skip_out is not None or r_args is None:
                        assert skip_out is not None  # noqa: S101
                        _record_outcome(skip_out)
                        for child in graph.dependents.get(tid, ()):
                            remaining_deps[child] -= 1
                            if remaining_deps[child] == 0:
                                ready_queue.append(child)
                                ready_queue.sort()
                        continue
                    task_obj = graph.tasks_by_id[tid]
                    fut = self._governor.submit(
                        _exec_worker,
                        task_obj,
                        r_args,
                        use_sequential=False,
                        use_governor=True,
                    )
                    in_flight_dr[fut] = (task_obj, r_args)

            _resolve_ready_or_skip()
            while in_flight_dr:
                wait_timeout = _remaining_seconds()
                if wait_timeout is not None and wait_timeout <= 0.0:
                    done_dr: set[concurrent.futures.Future[ScheduledTaskOutcome]] = set()
                    not_done_dr = set(in_flight_dr.keys())
                else:
                    done_dr, not_done_dr = concurrent.futures.wait(
                        in_flight_dr.keys(),
                        timeout=wait_timeout,
                        return_when=concurrent.futures.FIRST_COMPLETED,
                    )

                if not done_dr and not_done_dr:
                    deadline_exceeded = True
                    token.cancel("DEADLINE_EXCEEDED")
                    for fut in list(not_done_dr):
                        t_late, a_late = in_flight_dr.pop(fut)
                        was_cancelled = fut.cancel()
                        if was_cancelled:
                            _record_outcome(
                                _make_skipped(
                                    t_late,
                                    outcome_status="SKIPPED_DEADLINE",
                                    lifecycle_state="SKIPPED_DEADLINE",
                                    reason="Cancelled from queue before start due to deadline.",
                                    failure_category="SCHEDULER_DEADLINE",
                                    resolved_args=a_late,
                                )
                            )
                        else:
                            _record_outcome(
                                ScheduledTaskOutcome(
                                    task_id=t_late.task_id,
                                    batch_id=batch_id,
                                    wave_index=wave_index_by_id[t_late.task_id],
                                    tool_name=t_late.tool_name,
                                    resolved_args=a_late,
                                    outcome_status="DISCARDED_LATE_RESULT",
                                    lifecycle_state="TIMED_OUT",
                                    started=True,
                                    tool_result=None,
                                    failure_category="SCHEDULER_DEADLINE",
                                    skip_reason=(
                                        "In-flight read did not finish before investigation "
                                        "deadline; late result discarded."
                                    ),
                                )
                            )
                    break

                for fut in done_dr:
                    in_flight_dr.pop(fut, None)
                    out = fut.result()
                    _record_outcome(out)
                    for child in graph.dependents.get(out.task_id, ()):
                        remaining_deps[child] -= 1
                        if remaining_deps[child] == 0:
                            ready_queue.append(child)
                            ready_queue.sort()

                _run_coordinator_guard("between_dependency_ready_tasks")
                _resolve_ready_or_skip()

            # Guarantee every planned task has an explicit outcome (e.g. after timeout/deadline)
            for tid in graph.topological_order:
                if tid not in outcomes_by_id:
                    task_obj = graph.tasks_by_id[tid]
                    if has_timeout:
                        _record_outcome(
                            _make_skipped(
                                task_obj,
                                outcome_status="SKIPPED_AFTER_TIMEOUT",
                                lifecycle_state="SKIPPED_AFTER_TIMEOUT",
                                reason="Skipped after upstream/peer provider TIMEOUT.",
                                failure_category="PROVIDER_TIMEOUT",
                            )
                        )
                    elif deadline_exceeded:
                        _record_outcome(
                            _make_skipped(
                                task_obj,
                                outcome_status="SKIPPED_DEADLINE",
                                lifecycle_state="SKIPPED_DEADLINE",
                                reason="Skipped after investigation deadline expiration.",
                                failure_category="SCHEDULER_DEADLINE",
                            )
                        )
                    else:
                        _record_outcome(
                            _make_skipped(
                                task_obj,
                                outcome_status="SKIPPED_DEPENDENCY",
                                lifecycle_state="SKIPPED_DEPENDENCY",
                                reason="Upstream dependency did not complete.",
                                failure_category="DEPENDENCY_FAILURE",
                            )
                        )

        ordered_outcomes = tuple(
            outcomes_by_id[tid] for tid in graph.topological_order if tid in outcomes_by_id
        )
        started_count = sum(1 for o in ordered_outcomes if o.started)
        completed_count = sum(
            1 for o in ordered_outcomes if o.lifecycle_state in ("COMPLETED", "FAILED")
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

        return BatchExecutionResult(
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
        )
