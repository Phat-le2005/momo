"""Unified Execution Span Schema & Critical-Path Latency Calculator (Prompt 18.1 Sections 14–15).

Hard Invariants:
1. Monotonic clock (`time.perf_counter_ns()`) for every in-process span duration.
2. NEVER sums durations of parallel spans to compute end-to-end latency.
3. Separates `world_setup` / `case_intake` spans from AI inference/coordination latency.
4. Computes inclusive latency, exclusive latency, critical-path latency, parallel overlap,
   and queue overhead directly from span intervals.
"""

from __future__ import annotations

import time
import uuid
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from typing import Any

from ..version import TELEMETRY_SCHEMA_VERSION

SETUP_COMPONENT_TYPES: frozenset[str] = frozenset({"world_setup", "case_intake", "benchmark_harness"})


@dataclass
class ExecutionSpan:
    """27-field Unified Execution Span matching Prompt 18.1 Section 14."""

    run_id: str
    trial_id: str
    task_id: str
    episode_id: str
    incident_id: str | None
    case_id: str | None
    architecture_id: str
    trace_id: str
    span_id: str
    parent_span_id: str | None
    linked_span_ids: list[str] = field(default_factory=list)
    depends_on_span_ids: list[str] = field(default_factory=list)
    clock_domain: str = "LOCAL_MONOTONIC"
    component_id: str = ""
    component_type: str = ""
    agent_id: str | None = None
    operation: str = ""
    attempt_id: str | None = None
    start_monotonic_ns: int = 0
    end_monotonic_ns: int = 0
    duration_ms: float = 0.0
    queue_wait_ms: float = 0.0
    execution_ms: float = 0.0
    status: str = "OK"
    error_code: str | None = None
    model_id: str | None = None
    tool_name: str | None = None
    resource_usage_ref: str | None = None
    schema_version: str = TELEMETRY_SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class SpanCollector:
    """Collects nested, parallel, and linked spans using monotonic timestamps."""

    def __init__(
        self,
        *,
        run_id: str,
        trial_id: str,
        task_id: str,
        architecture_id: str,
        episode_id: str | None = None,
        incident_id: str | None = None,
        case_id: str | None = None,
        trace_id: str | None = None,
    ) -> None:
        self.run_id = run_id
        self.trial_id = trial_id
        self.task_id = task_id
        self.architecture_id = architecture_id
        self.episode_id = episode_id or f"EP-{task_id}-{trial_id}"
        self.incident_id = incident_id
        self.case_id = case_id
        self.trace_id = trace_id or f"TR-{uuid.uuid4().hex[:12]}"
        self._stack: list[str] = []
        self.spans: list[ExecutionSpan] = []

    @contextmanager
    def span(
        self,
        *,
        component_id: str,
        component_type: str,
        operation: str,
        agent_id: str | None = None,
        parent_span_id: str | None = None,
        linked_span_ids: list[str] | None = None,
        attempt_id: str | None = None,
        queue_wait_ms: float = 0.0,
        model_id: str | None = None,
        tool_name: str | None = None,
        resource_usage_ref: str | None = None,
    ) -> Iterator[ExecutionSpan]:
        sid = f"SP-{uuid.uuid4().hex[:10]}"
        parent = parent_span_id if parent_span_id is not None else (self._stack[-1] if self._stack else None)
        t0 = time.perf_counter_ns()
        sp = ExecutionSpan(
            run_id=self.run_id,
            trial_id=self.trial_id,
            task_id=self.task_id,
            episode_id=self.episode_id,
            incident_id=self.incident_id,
            case_id=self.case_id,
            architecture_id=self.architecture_id,
            trace_id=self.trace_id,
            span_id=sid,
            parent_span_id=parent,
            linked_span_ids=list(linked_span_ids or []),
            component_id=component_id,
            component_type=component_type,
            agent_id=agent_id,
            operation=operation,
            attempt_id=attempt_id,
            start_monotonic_ns=t0,
            queue_wait_ms=round(float(queue_wait_ms), 3),
            model_id=model_id,
            tool_name=tool_name,
            resource_usage_ref=resource_usage_ref,
        )
        self._stack.append(sid)
        try:
            yield sp
        except Exception as exc:
            sp.status = "ERROR"
            sp.error_code = type(exc).__name__
            raise
        finally:
            t1 = time.perf_counter_ns()
            sp.end_monotonic_ns = t1
            dur_ms = round((t1 - t0) / 1_000_000.0, 3)
            sp.duration_ms = dur_ms
            sp.execution_ms = round(max(0.0, dur_ms - sp.queue_wait_ms), 3)
            if self._stack and self._stack[-1] == sid:
                self._stack.pop()
            self.spans.append(sp)


def _merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    valid = sorted((s, e) for s, e in intervals if e > s)
    if not valid:
        return []
    merged: list[tuple[int, int]] = [valid[0]]
    for s, e in valid[1:]:
        ps, pe = merged[-1]
        if s <= pe:
            merged[-1] = (ps, max(pe, e))
        else:
            merged.append((s, e))
    return merged


def _interval_union_ms(intervals: list[tuple[int, int]]) -> float:
    return round(sum(e - s for s, e in _merge_intervals(intervals)) / 1_000_000.0, 3)


def compute_latency_breakdown(spans: list[ExecutionSpan | dict[str, Any]]) -> dict[str, Any]:
    """Compute inclusive, exclusive, critical-path, parallel-overlap & queue overhead latencies.

    Excludes `world_setup` / `case_intake` from AI end-to-end latency and reports them separately.
    """
    norm: list[dict[str, Any]] = [
        sp.to_dict() if isinstance(sp, ExecutionSpan) else dict(sp) for sp in spans
    ]
    if not norm:
        return {
            "ai_end_to_end_ms": 0.0,
            "critical_path_ms": 0.0,
            "sum_of_leaf_durations_ms": 0.0,
            "parallel_overlap_ms": 0.0,
            "queue_overhead_ms": 0.0,
            "setup_excluded_ms": 0.0,
            "by_component": {},
            "critical_path_span_ids": [],
            "clock_alignment_note": "In-process monotonic clock (perf_counter_ns); cross-process correlation uses trace_id/parent_span_id.",
        }

    setup_spans = [s for s in norm if str(s.get("component_type") or "") in SETUP_COMPONENT_TYPES]
    ai_spans = [s for s in norm if str(s.get("component_type") or "") not in SETUP_COMPONENT_TYPES]

    setup_ms = _interval_union_ms(
        [(int(s["start_monotonic_ns"]), int(s["end_monotonic_ns"])) for s in setup_spans]
    )

    if not ai_spans:
        return {
            "ai_end_to_end_ms": 0.0,
            "critical_path_ms": 0.0,
            "sum_of_leaf_durations_ms": 0.0,
            "parallel_overlap_ms": 0.0,
            "queue_overhead_ms": 0.0,
            "setup_excluded_ms": setup_ms,
            "by_component": {},
            "critical_path_span_ids": [],
            "clock_alignment_note": "In-process monotonic clock (perf_counter_ns).",
        }

    children_by_parent: dict[str, list[dict[str, Any]]] = defaultdict(list)
    span_by_id: dict[str, dict[str, Any]] = {str(s["span_id"]): s for s in ai_spans}
    for s in ai_spans:
        pid = s.get("parent_span_id")
        if pid and str(pid) in span_by_id:
            children_by_parent[str(pid)].append(s)

    # AI wall-clock end-to-end = union of all AI span intervals (NEVER sum of parallel spans!)
    ai_intervals = [(int(s["start_monotonic_ns"]), int(s["end_monotonic_ns"])) for s in ai_spans]
    ai_e2e_ms = _interval_union_ms(ai_intervals)

    # Exclusive duration per span = span_duration - union(direct children intervals clipped to span)
    comp_agg: dict[str, dict[str, Any]] = {}
    leaf_sum_ms = 0.0
    leaf_intervals: list[tuple[int, int]] = []
    queue_total_ms = 0.0

    for s in ai_spans:
        sid = str(s["span_id"])
        cid = str(s.get("component_id") or "unknown")
        s_start = int(s["start_monotonic_ns"])
        s_end = int(s["end_monotonic_ns"])
        inc_ms = round(max(0, s_end - s_start) / 1_000_000.0, 3)
        kids = children_by_parent.get(sid, [])
        if kids:
            clipped = [
                (max(s_start, int(k["start_monotonic_ns"])), min(s_end, int(k["end_monotonic_ns"])))
                for k in kids
            ]
            kids_union_ms = _interval_union_ms(clipped)
            exc_ms = round(max(0.0, inc_ms - kids_union_ms), 3)
        else:
            exc_ms = inc_ms
            leaf_sum_ms += inc_ms
            leaf_intervals.append((s_start, s_end))

        q_ms = float(s.get("queue_wait_ms") or 0.0)
        queue_total_ms += q_ms

        entry = comp_agg.setdefault(
            cid,
            {
                "invocations": 0,
                "inclusive_ms": 0.0,
                "exclusive_ms": 0.0,
                "queue_wait_ms": 0.0,
            },
        )
        entry["invocations"] += 1
        entry["inclusive_ms"] = round(entry["inclusive_ms"] + inc_ms, 3)
        entry["exclusive_ms"] = round(entry["exclusive_ms"] + exc_ms, 3)
        entry["queue_wait_ms"] = round(entry["queue_wait_ms"] + q_ms, 3)

    # Parallel overlap = sum of leaf durations - union of leaf intervals (0 when strictly sequential!)
    leaf_union_ms = _interval_union_ms(leaf_intervals)
    parallel_overlap_ms = round(max(0.0, leaf_sum_ms - leaf_union_ms), 3)

    # Dependency-based DAG Critical Path Analysis (Prompt 18.2 Section 14)
    # Check clock domain alignment first: cross-process unaligned clocks -> CRITICAL_PATH_UNKNOWN
    clock_domains = {str(s.get("clock_domain") or "LOCAL_MONOTONIC") for s in ai_spans}
    if len(clock_domains) > 1 or any("UNALIGNED" in cd for cd in clock_domains):
        return {
            "ai_end_to_end_ms": ai_e2e_ms,
            "critical_path_status": "CRITICAL_PATH_UNKNOWN",
            "critical_path_ms": None,
            "sum_of_leaf_durations_ms": round(leaf_sum_ms, 3),
            "parallel_overlap_ms": parallel_overlap_ms,
            "queue_overhead_ms": round(queue_total_ms, 3),
            "setup_excluded_ms": setup_ms,
            "by_component": comp_agg,
            "critical_path_span_ids": [],
            "clock_alignment_note": f"Multiple/unaligned clock domains detected ({sorted(clock_domains)}); critical path marked CRITICAL_PATH_UNKNOWN.",
        }

    # Build dependency graph from explicit `depends_on_span_ids` OR leaf-level sequential ordering
    # Leaf spans represent actual work; parent containers wrap their children.
    leaf_spans = [s for s in ai_spans if not children_by_parent.get(str(s["span_id"]))]
    leaf_by_id = {str(s["span_id"]): s for s in leaf_spans}

    # Memoized longest dependency path across leaf spans (uses explicit `depends_on_span_ids`
    # when provided; falls back to earliest-predecessor non-overlapping finish->start edges)
    memo: dict[str, tuple[float, list[str]]] = {}

    def _span_dur_ms(node: dict[str, Any]) -> float:
        return round(max(0, int(node["end_monotonic_ns"]) - int(node["start_monotonic_ns"])) / 1_000_000.0, 3)

    def _dag_longest(sid: str, visiting: set[str]) -> tuple[float, list[str]]:
        if sid in memo:
            return memo[sid]
        node = leaf_by_id[sid]
        dur = _span_dur_ms(node)
        if sid in visiting:
            return dur, [sid]
        visiting.add(sid)

        deps = [str(d) for d in (node.get("depends_on_span_ids") or []) if str(d) in leaf_by_id]
        if not deps:
            # Implicit sequential dependency: latest non-overlapping predecessor in same parent
            n_start = int(node["start_monotonic_ns"])
            p_id = node.get("parent_span_id")
            preds = [
                str(o["span_id"])
                for o in leaf_spans
                if str(o["span_id"]) != sid
                and o.get("parent_span_id") == p_id
                and int(o["end_monotonic_ns"]) <= n_start
            ]
            if preds:
                latest_pred = max(preds, key=lambda x: int(leaf_by_id[x]["end_monotonic_ns"]))
                deps = [latest_pred]

        best_prev_dur = 0.0
        best_prev_path: list[str] = []
        for dep_id in deps:
            pdur, ppath = _dag_longest(dep_id, visiting)
            if pdur >= best_prev_dur:
                best_prev_dur = pdur
                best_prev_path = ppath
        visiting.discard(sid)
        res = (round(best_prev_dur + dur, 3), [*best_prev_path, sid])
        memo[sid] = res
        return res

    crit_ms = 0.0
    crit_ids: list[str] = []
    for lsid in leaf_by_id:
        ldur, lpath = _dag_longest(lsid, set())
        if ldur >= crit_ms:
            crit_ms = ldur
            crit_ids = lpath

    return {
        "ai_end_to_end_ms": ai_e2e_ms,
        "critical_path_status": "COMPUTED",
        "critical_path_ms": round(crit_ms, 3),
        "sum_of_leaf_durations_ms": round(leaf_sum_ms, 3),
        "parallel_overlap_ms": parallel_overlap_ms,
        "queue_overhead_ms": round(queue_total_ms, 3),
        "setup_excluded_ms": setup_ms,
        "by_component": comp_agg,
        "critical_path_span_ids": crit_ids,
        "clock_alignment_note": "In-process monotonic clock (perf_counter_ns); dependency-based DAG critical path computed.",
    }
