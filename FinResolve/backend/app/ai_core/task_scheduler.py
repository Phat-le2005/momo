"""Bounded Dependency-Aware Read-Tool Scheduler (Research B1).

Hard Safety & Concurrency Invariants:
1. Read-only ONLY: dispatches exclusively through `ReadToolRegistry.execute(...)`.
2. Zero cross-thread SQLAlchemy Session sharing: in parallel mode, every worker opens its own
   short-lived Session via `session_factory()` and constructs an isolated `ReadToolRegistry`.
3. Single-coordinator persistence: worker threads return immutable `ToolResult` objects only;
   the caller's coordinator thread persists Evidence and CaseEvents in deterministic topological
   order while preserving each tool's actual observation timestamp and duration.
4. Deterministic replay mode (`deterministic_replay=True` or `max_concurrency == 1`): executes
   ready tasks strictly one-by-one on the caller's `ReadToolRegistry` in sorted `task_id` order
   per dependency wave (fair for Track A virtual-clock benchmark and B1-S ablation).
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
    ValidatedTaskGraph,
    make_tool_signature,
    resolve_task_arguments,
)
from app.connectors.read_tools import ReadToolRegistry, ToolResult
from app.db.session import get_sessionmaker

TaskOutcomeStatus = Literal[
    "EXECUTED",
    "SKIPPED_DEPENDENCY",
    "SKIPPED_BUDGET",
    "SKIPPED_DEADLINE",
    "SKIPPED_DUPLICATE",
    "SKIPPED_AFTER_TIMEOUT",
    "ERROR",
]


@dataclass(frozen=True)
class ScheduledTaskOutcome:
    """Deterministic per-task execution record returned by `ReadTaskScheduler`."""

    task_id: str
    batch_id: str
    wave_index: int
    tool_name: str
    resolved_args: dict[str, Any]
    outcome_status: TaskOutcomeStatus
    tool_result: ToolResult | None = None
    skip_reason: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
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
    skipped_count: int
    has_timeout: bool
    timeout_task_id: str | None
    budget_exhausted: bool
    deadline_exceeded: bool
    wall_duration_ms: int
    replan_notes: tuple[str, ...] = field(default_factory=tuple)


class ReadTaskScheduler:
    """Executes a `ValidatedTaskGraph` with bounded concurrency or deterministic replay."""

    def __init__(
        self,
        *,
        session_id: str,
        source_system: str = "SIMULATOR",
        source_binding_id: str | None = None,
        max_concurrency: int = 3,
        deterministic_replay: bool = False,
        session_factory: Callable[[], Session] | None = None,
        tool_executor_factory: Callable[[], Callable[[str, dict[str, Any]], ToolResult]]
        | None = None,
    ) -> None:
        self._session_id = session_id
        self._source_system = (source_system or "SIMULATOR").strip().upper()
        self._source_binding_id = source_binding_id
        self._max_concurrency = max(1, int(max_concurrency))
        self._deterministic_replay = bool(deterministic_replay) or self._max_concurrency == 1
        self._session_factory = session_factory or get_sessionmaker()
        self._tool_executor_factory = tool_executor_factory

    def _run_isolated_read(
        self,
        tool_name: str,
        resolved_args: dict[str, Any],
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
            return registry.execute(tool_name, resolved_args)

    def execute_graph(
        self,
        graph: ValidatedTaskGraph,
        *,
        sequential_registry: ReadToolRegistry | None = None,
        already_executed_signatures: set[str] | None = None,
        remaining_read_budget: int | None = None,
        deadline_monotonic: float | None = None,
        check_guard: Callable[[str], None] | None = None,
        simulate_timeout: bool = False,
    ) -> BatchExecutionResult:
        """Execute all ready waves of `graph`, respecting dependencies, budget, and deadline."""
        batch_id = f"BATCH-{uuid.uuid4().hex[:10].upper()}"
        batch_start_ns = time.perf_counter_ns()
        seen_sigs: set[str] = set(already_executed_signatures or set())
        budget_left = remaining_read_budget

        completed_results: dict[str, tuple[ReadTaskSpec, ToolResult]] = {}
        outcomes_by_id: dict[str, ScheduledTaskOutcome] = {}
        replan_notes: list[str] = []

        has_timeout = False
        timeout_task_id: str | None = None
        budget_exhausted = False
        deadline_exceeded = False
        max_observed_concurrency = 0

        inflight_lock = threading.Lock()
        inflight_count = 0

        def _exec_with_metrics(
            task: ReadTaskSpec,
            wave_idx: int,
            resolved_args: dict[str, Any],
            use_sequential: bool,
        ) -> ScheduledTaskOutcome:
            nonlocal inflight_count, max_observed_concurrency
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
                        )
                    else:
                        res = self._run_isolated_read(task.tool_name, resolved_args)
                else:
                    res = self._run_isolated_read(task.tool_name, resolved_args)
                dur_ms = max(0, int((time.perf_counter_ns() - t0_ns) / 1_000_000))
                return ScheduledTaskOutcome(
                    task_id=task.task_id,
                    batch_id=batch_id,
                    wave_index=wave_idx,
                    tool_name=task.tool_name,
                    resolved_args=resolved_args,
                    outcome_status="EXECUTED",
                    tool_result=res,
                    started_at=t_start,
                    completed_at=datetime.now(UTC),
                    duration_ms=dur_ms,
                )
            except Exception as exc:  # noqa: BLE001
                dur_ms = max(0, int((time.perf_counter_ns() - t0_ns) / 1_000_000))
                err_res = ToolResult(
                    tool_name=task.tool_name,
                    status="ERROR",
                    source="TASK_SCHEDULER",
                    source_ref=f"{batch_id}:{task.task_id}",
                    source_mode="MOCK",
                    observed_at=datetime.now(UTC),
                    freshness_ms=dur_ms,
                    data={"error": type(exc).__name__, "detail": str(exc)[:240]},
                )
                return ScheduledTaskOutcome(
                    task_id=task.task_id,
                    batch_id=batch_id,
                    wave_index=wave_idx,
                    tool_name=task.tool_name,
                    resolved_args=resolved_args,
                    outcome_status="ERROR",
                    tool_result=err_res,
                    skip_reason=str(exc)[:240],
                    started_at=t_start,
                    completed_at=datetime.now(UTC),
                    duration_ms=dur_ms,
                )
            finally:
                with inflight_lock:
                    inflight_count -= 1

        for wave_idx, wave_task_ids in enumerate(graph.waves):
            if check_guard is not None:
                check_guard(f"before_batch_wave_{wave_idx}")

            dispatch_queue: list[tuple[ReadTaskSpec, dict[str, Any]]] = []
            for tid in wave_task_ids:
                task = graph.tasks_by_id[tid]

                if has_timeout:
                    outcomes_by_id[tid] = ScheduledTaskOutcome(
                        task_id=tid,
                        batch_id=batch_id,
                        wave_index=wave_idx,
                        tool_name=task.tool_name,
                        resolved_args=dict(task.args),
                        outcome_status="SKIPPED_AFTER_TIMEOUT",
                        skip_reason="Skipped after upstream/peer provider TIMEOUT.",
                    )
                    continue

                if deadline_monotonic is not None and time.monotonic() >= deadline_monotonic:
                    deadline_exceeded = True
                    outcomes_by_id[tid] = ScheduledTaskOutcome(
                        task_id=tid,
                        batch_id=batch_id,
                        wave_index=wave_idx,
                        tool_name=task.tool_name,
                        resolved_args=dict(task.args),
                        outcome_status="SKIPPED_DEADLINE",
                        skip_reason="Investigation wall-clock deadline reached before dispatch.",
                    )
                    continue

                # Check all upstream dependencies succeeded before resolving arguments
                failed_dep = next(
                    (
                        dep
                        for dep in task.depends_on
                        if dep not in completed_results or completed_results[dep][1].status != "OK"
                    ),
                    None,
                )
                if failed_dep is not None:
                    reason = (
                        f"Task '{tid}' skipped because dependency '{failed_dep}' did not succeed."
                    )
                    replan_notes.append(reason)
                    outcomes_by_id[tid] = ScheduledTaskOutcome(
                        task_id=tid,
                        batch_id=batch_id,
                        wave_index=wave_idx,
                        tool_name=task.tool_name,
                        resolved_args=dict(task.args),
                        outcome_status="SKIPPED_DEPENDENCY",
                        skip_reason=reason,
                    )
                    continue

                resolved_args, resolve_err = resolve_task_arguments(task, completed_results)
                if resolve_err is not None or resolved_args is None:
                    reason = resolve_err or f"Task '{tid}' failed argument resolution."
                    replan_notes.append(reason)
                    outcomes_by_id[tid] = ScheduledTaskOutcome(
                        task_id=tid,
                        batch_id=batch_id,
                        wave_index=wave_idx,
                        tool_name=task.tool_name,
                        resolved_args=dict(task.args),
                        outcome_status="SKIPPED_DEPENDENCY",
                        skip_reason=reason,
                    )
                    continue

                sig = make_tool_signature(task.tool_name, resolved_args)
                if sig in seen_sigs:
                    reason = (
                        f"Task '{tid}' ({task.tool_name}) skipped: identical read already executed."
                    )
                    replan_notes.append(reason)
                    outcomes_by_id[tid] = ScheduledTaskOutcome(
                        task_id=tid,
                        batch_id=batch_id,
                        wave_index=wave_idx,
                        tool_name=task.tool_name,
                        resolved_args=resolved_args,
                        outcome_status="SKIPPED_DUPLICATE",
                        skip_reason=reason,
                    )
                    continue

                if budget_left is not None and budget_left <= 0:
                    budget_exhausted = True
                    reason = f"Task '{tid}' skipped: logical read-tool budget exhausted."
                    replan_notes.append(reason)
                    outcomes_by_id[tid] = ScheduledTaskOutcome(
                        task_id=tid,
                        batch_id=batch_id,
                        wave_index=wave_idx,
                        tool_name=task.tool_name,
                        resolved_args=resolved_args,
                        outcome_status="SKIPPED_BUDGET",
                        skip_reason=reason,
                    )
                    continue

                # Reserve 1 logical read-tool budget unit and dedup signature BEFORE dispatch
                if budget_left is not None:
                    budget_left -= 1
                seen_sigs.add(sig)
                dispatch_queue.append((task, resolved_args))

            if not dispatch_queue:
                continue

            use_seq = self._deterministic_replay or len(dispatch_queue) == 1
            wave_outcomes: list[ScheduledTaskOutcome] = []

            if use_seq:
                for task, r_args in dispatch_queue:
                    if deadline_monotonic is not None and time.monotonic() >= deadline_monotonic:
                        deadline_exceeded = True
                        wave_outcomes.append(
                            ScheduledTaskOutcome(
                                task_id=task.task_id,
                                batch_id=batch_id,
                                wave_index=wave_idx,
                                tool_name=task.tool_name,
                                resolved_args=r_args,
                                outcome_status="SKIPPED_DEADLINE",
                                skip_reason="Investigation wall-clock deadline reached.",
                            )
                        )
                        continue
                    out = _exec_with_metrics(task, wave_idx, r_args, True)
                    wave_outcomes.append(out)
                    if out.tool_result is not None and out.tool_result.status == "TIMEOUT":
                        has_timeout = True
                        timeout_task_id = task.task_id
                        break
            else:
                pool = concurrent.futures.ThreadPoolExecutor(
                    max_workers=min(self._max_concurrency, len(dispatch_queue)),
                    thread_name_prefix=f"b1-read-{batch_id}",
                )
                future_to_task: dict[
                    concurrent.futures.Future[ScheduledTaskOutcome],
                    tuple[ReadTaskSpec, dict[str, Any]],
                ] = {}
                try:
                    for task, r_args in dispatch_queue:
                        fut = pool.submit(_exec_with_metrics, task, wave_idx, r_args, False)
                        future_to_task[fut] = (task, r_args)

                    wait_timeout: float | None = None
                    if deadline_monotonic is not None:
                        wait_timeout = max(0.01, deadline_monotonic - time.monotonic())

                    done, not_done = concurrent.futures.wait(
                        future_to_task.keys(),
                        timeout=wait_timeout,
                    )
                    for fut in done:
                        wave_outcomes.append(fut.result())
                    if not_done:
                        deadline_exceeded = True
                        for fut in not_done:
                            fut.cancel()
                            task, r_args = future_to_task[fut]
                            wave_outcomes.append(
                                ScheduledTaskOutcome(
                                    task_id=task.task_id,
                                    batch_id=batch_id,
                                    wave_index=wave_idx,
                                    tool_name=task.tool_name,
                                    resolved_args=r_args,
                                    outcome_status="SKIPPED_DEADLINE",
                                    skip_reason=(
                                        "Task did not finish before investigation deadline; "
                                        "late result safely discarded."
                                    ),
                                )
                            )
                finally:
                    # Do not block indefinitely on hung late threads after deadline
                    pool.shutdown(wait=not deadline_exceeded, cancel_futures=True)

            # Record wave outcomes deterministically
            for out in wave_outcomes:
                outcomes_by_id[out.task_id] = out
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

        ordered_outcomes = tuple(
            outcomes_by_id[tid] for tid in graph.topological_order if tid in outcomes_by_id
        )
        executed_count = sum(
            1 for o in ordered_outcomes if o.outcome_status in ("EXECUTED", "ERROR")
        )
        skipped_count = len(ordered_outcomes) - executed_count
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
            skipped_count=skipped_count,
            has_timeout=has_timeout,
            timeout_task_id=timeout_task_id,
            budget_exhausted=budget_exhausted,
            deadline_exceeded=deadline_exceeded,
            wall_duration_ms=wall_ms,
            replan_notes=tuple(replan_notes),
        )
