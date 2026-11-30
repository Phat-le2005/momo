"""Dependency-aware Read-Task Graph (DAG) validation and typed output resolution (Research B1).

Hard Safety Invariants:
1. Strict read-only allowlist: ONLY tools in `ALLOWED_READ_TOOLS` may enter a task graph.
2. Zero partial execution on malformed graphs: full deterministic validation runs BEFORE any
   tool is dispatched.
3. No arbitrary expressions, JSONPath, eval, URLs, or cross-session scope overrides.
4. No ambiguous target guessing: if a referenced upstream task returned `is_ambiguous=True`,
   multiple candidates, or a non-OK status, the dependent task is cleanly skipped with
   structured replan feedback.
"""

from __future__ import annotations

import json
from collections import deque
from dataclasses import dataclass
from typing import Any

from app.ai_core.schemas import (
    ALLOWED_READ_TOOLS,
    SUPPORTED_TASK_OUTPUT_FIELDS,
    ReadTaskSpec,
)
from app.connectors.read_tools import ToolResult
from app.connectors.tool_contracts import READ_TOOL_INPUT_SCHEMAS, argument_errors


class TaskGraphValidationError(ValueError):
    """Raised when a READ_TOOL_BATCH graph violates any structural or safety rule."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


@dataclass(frozen=True)
class ValidatedTaskGraph:
    """Immutable, topologically ordered, cycle-free read-task DAG ready for scheduling."""

    tasks_by_id: dict[str, ReadTaskSpec]
    topological_order: tuple[str, ...]
    waves: tuple[tuple[str, ...], ...]
    depth: int
    dependents: dict[str, tuple[str, ...]]


def make_tool_signature(tool_name: str, args: dict[str, Any]) -> str:
    """Canonical deduplication signature for a concrete read-tool invocation."""
    return f"{tool_name}:{json.dumps(args, sort_keys=True, default=str)}"


def validate_read_task_graph(
    tasks: list[ReadTaskSpec],
    *,
    max_tasks: int = 6,
    max_depth: int = 3,
    already_executed_signatures: set[str] | None = None,
) -> ValidatedTaskGraph:
    """Deterministically validate a READ_TOOL_BATCH DAG before executing any tool."""
    errors: list[str] = []
    prior_sigs = already_executed_signatures or set()

    if not tasks:
        raise TaskGraphValidationError(["READ_TOOL_BATCH must contain at least 1 task."])
    if len(tasks) > max_tasks:
        errors.append(
            f"Batch contains {len(tasks)} tasks, exceeding maximum allowed ({max_tasks})."
        )

    tasks_by_id: dict[str, ReadTaskSpec] = {}
    for task in tasks:
        if task.task_id in tasks_by_id:
            errors.append(f"Duplicate task_id '{task.task_id}' in READ_TOOL_BATCH.")
        else:
            tasks_by_id[task.task_id] = task
        if task.tool_name not in ALLOWED_READ_TOOLS:
            errors.append(f"Task '{task.task_id}' uses unauthorized tool '{task.tool_name}'.")

    if errors:
        raise TaskGraphValidationError(errors)

    # Validate dependency edges, typed output references, and argument schemas
    indegree: dict[str, int] = {tid: 0 for tid in tasks_by_id}
    dependents_mut: dict[str, list[str]] = {tid: [] for tid in tasks_by_id}
    batch_literal_sigs: set[str] = set()

    for tid, task in tasks_by_id.items():
        seen_deps: set[str] = set()
        for dep in task.depends_on:
            if dep not in tasks_by_id:
                errors.append(f"Task '{tid}' depends on nonexistent task '{dep}'.")
                continue
            if dep == tid:
                errors.append(f"Task '{tid}' cannot depend on itself.")
                continue
            if dep not in seen_deps:
                seen_deps.add(dep)
                indegree[tid] += 1
                dependents_mut[dep].append(tid)

        tool_schema = READ_TOOL_INPUT_SCHEMAS.get(task.tool_name)
        if tool_schema is None:
            errors.append(f"No input schema registered for tool '{task.tool_name}'.")
            continue

        allowed_props = tool_schema.get("properties") or {}
        for arg_name, ref in task.arg_refs.items():
            if arg_name not in allowed_props:
                errors.append(
                    f"Task '{tid}' ({task.tool_name}) arg_ref targets unknown parameter "
                    f"'{arg_name}'."
                )
            src_task = tasks_by_id.get(ref.from_task_id)
            if src_task is None:
                errors.append(
                    f"Task '{tid}' arg_ref '{arg_name}' references nonexistent task "
                    f"'{ref.from_task_id}'."
                )
                continue
            supported_fields = SUPPORTED_TASK_OUTPUT_FIELDS.get(src_task.tool_name, frozenset())
            if ref.output_field not in supported_fields:
                errors.append(
                    f"Task '{tid}' arg_ref '{arg_name}' requests unsupported output field "
                    f"'{ref.output_field}' from '{src_task.tool_name}' "
                    f"(supported: {sorted(supported_fields)})."
                )
            if arg_name in task.args and task.args[arg_name] is not None:
                errors.append(
                    f"Task '{tid}' specifies both literal args['{arg_name}'] and "
                    f"arg_refs['{arg_name}']; choose one."
                )

        # Validate arguments upfront (using synthetic placeholder values for arg_refs)
        if not task.arg_refs:
            arg_errs = argument_errors(task.tool_name, task.args)
            for err in arg_errs:
                errors.append(f"Task '{tid}' ({task.tool_name}): {err}")
            sig = make_tool_signature(task.tool_name, task.args)
            if sig in batch_literal_sigs:
                errors.append(
                    f"Duplicate identical tool request in batch: '{task.tool_name}' (task '{tid}')."
                )
            elif sig in prior_sigs:
                errors.append(
                    f"Task '{tid}' duplicates an already-executed read '{task.tool_name}' "
                    "with identical arguments."
                )
            else:
                batch_literal_sigs.add(sig)
        else:
            probe_args = dict(task.args)
            for arg_name in task.arg_refs:
                prop = allowed_props.get(arg_name) or {}
                probe_args[arg_name] = 1 if prop.get("type") == "integer" else "__REF__"
            arg_errs = argument_errors(task.tool_name, probe_args)
            for err in arg_errs:
                errors.append(f"Task '{tid}' ({task.tool_name}): {err}")

    if errors:
        raise TaskGraphValidationError(errors)

    # Kahn's topological sort by dependency wave (deterministic sorted task_id order)
    ready: deque[str] = deque(sorted(tid for tid, deg in indegree.items() if deg == 0))
    topo_order: list[str] = []
    waves: list[tuple[str, ...]] = []
    remaining_deg = dict(indegree)

    while ready:
        current_wave = tuple(sorted(ready))
        ready.clear()
        waves.append(current_wave)
        next_ready: list[str] = []
        for tid in current_wave:
            topo_order.append(tid)
            for child in dependents_mut[tid]:
                remaining_deg[child] -= 1
                if remaining_deg[child] == 0:
                    next_ready.append(child)
        for nxt in sorted(next_ready):
            ready.append(nxt)

    if len(topo_order) != len(tasks_by_id):
        cycle_nodes = sorted(tid for tid, deg in remaining_deg.items() if deg > 0)
        raise TaskGraphValidationError(
            [f"Cyclic dependency detected among tasks: {', '.join(cycle_nodes)}."]
        )

    depth = len(waves)
    if depth > max_depth:
        raise TaskGraphValidationError(
            [f"Task graph depth ({depth}) exceeds maximum allowed ({max_depth})."]
        )

    return ValidatedTaskGraph(
        tasks_by_id=tasks_by_id,
        topological_order=tuple(topo_order),
        waves=tuple(waves),
        depth=depth,
        dependents={tid: tuple(sorted(ch)) for tid, ch in dependents_mut.items()},
    )


def _extract_unambiguous_field(
    source_tool: str,
    result: ToolResult,
    output_field: str,
) -> tuple[Any | None, str | None]:
    """Extract a single, authoritative, unambiguous output field from a completed ToolResult."""
    if result.status != "OK":
        return None, f"Upstream tool '{source_tool}' ended with status '{result.status}'."

    data = result.data or {}
    if data.get("is_ambiguous") is True or data.get("requires_identifier") is True:
        return (
            None,
            f"Upstream tool '{source_tool}' returned an ambiguous result; "
            "cannot auto-select target.",
        )

    if source_tool == "find_payment_candidates":
        candidates = data.get("candidates")
        if not isinstance(candidates, list) or len(candidates) == 0:
            return None, "Upstream 'find_payment_candidates' returned no candidates."
        if len(candidates) > 1:
            return (
                None,
                f"Upstream 'find_payment_candidates' returned {len(candidates)} ambiguous "
                "candidates; cannot auto-select one.",
            )
        cand = candidates[0]
        if not isinstance(cand, dict):
            return None, "Upstream candidate record is malformed."
        val = cand.get(output_field)
        if output_field == "payment_id" and not val:
            val = cand.get("id")
        if val in (None, ""):
            return None, f"Field '{output_field}' missing from single payment candidate."
        return val, None

    # Standard single-entity lookup (get_order, get_payment_record, get_refund_history, etc.)
    val = data.get(output_field)
    if output_field == "order_id" and val in (None, ""):
        val = data.get("id") if source_tool == "get_order" else None
    elif output_field == "payment_id" and val in (None, ""):
        val = data.get("id") if source_tool == "get_payment_record" else None
    elif output_field in ("product_id", "sku") and val in (None, ""):
        items = data.get("items")
        if isinstance(items, list) and len(items) == 1 and isinstance(items[0], dict):
            val = items[0].get(output_field)
        elif isinstance(items, list) and len(items) > 1:
            return (
                None,
                f"Upstream '{source_tool}' has {len(items)} line items; "
                f"'{output_field}' is ambiguous.",
            )

    if val in (None, ""):
        return None, f"Field '{output_field}' not present in '{source_tool}' output."
    return val, None


def resolve_task_arguments(
    task: ReadTaskSpec,
    completed_results: dict[str, tuple[ReadTaskSpec, ToolResult]],
) -> tuple[dict[str, Any] | None, str | None]:
    """Substitute typed `arg_refs` and validate the resolved arguments against `tool_contracts`."""
    resolved = dict(task.args)
    for arg_name, ref in task.arg_refs.items():
        upstream = completed_results.get(ref.from_task_id)
        if upstream is None:
            return (
                None,
                f"Dependency '{ref.from_task_id}' did not complete; skipped '{task.task_id}'.",
            )
        src_task, src_result = upstream
        val, err = _extract_unambiguous_field(src_task.tool_name, src_result, ref.output_field)
        if err is not None:
            return None, f"Task '{task.task_id}' skipped: {err}"
        resolved[arg_name] = val

    arg_errs = argument_errors(task.tool_name, resolved)
    if arg_errs:
        return (
            None,
            f"Task '{task.task_id}' ({task.tool_name}) failed post-substitution validation: "
            + "; ".join(arg_errs),
        )
    return resolved, None
