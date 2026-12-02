"""Dependency-aware Read-Task Graph (DAG) validation and source-aware output normalization (B1.1).

Hard Safety Invariants:
1. Strict read-only allowlist: only the task type's approved tools may enter a graph.
2. Zero partial execution on malformed graphs: full deterministic validation runs BEFORE any
   tool is dispatched.
3. No arbitrary expressions, JSONPath, eval, URLs, or cross-session scope overrides.
4. Authoritative source-aware normalization: supports both Simulator flat payloads and nested
   MiniStore Commerce HTTP response envelopes without discarding raw `ToolResult.data`.
5. No ambiguous target guessing: if a referenced upstream task returned `is_ambiguous=True`,
   `requires_identifier=True`, multiple candidates, scope mismatch, or a non-OK status, the
   dependent task is cleanly skipped with structured replan feedback.
"""

from __future__ import annotations

import json
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.ai_core.schemas import (
    OUTPUT_TO_INPUT_COMPATIBILITY,
    SUPPORTED_TASK_OUTPUT_FIELDS,
    ReadTaskSpec,
)
from app.connectors.read_tools import ToolResult
from app.connectors.tool_contracts import argument_errors, read_tool_contracts_for_source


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


@dataclass(frozen=True)
class ScopeExpectation:
    """Expected tenant/session/epoch scope for validating authoritative tool observations."""

    merchant_id: str | None = None
    commerce_session_id: str | None = None
    world_epoch: int | None = None
    source_binding_id: str | None = None


@dataclass(frozen=True)
class NormalizedEntityRefs:
    """Typed, source-aware entity references extracted from a successful ToolResult.

    Raw evidence remains untouched on `ToolResult.data`; this struct is purely a deterministic,
    independently traceable projection for downstream dependency resolution and freshness checks.
    """

    tool_name: str
    status: str
    source: str
    source_ref: str
    source_mode: str
    observed_at: datetime
    merchant_id: str | None = None
    commerce_session_id: str | None = None
    world_epoch: int | None = None
    order_id: str | None = None
    order_version: int | None = None
    payment_id: str | None = None
    provider_ref: str | None = None
    customer_phone: str | None = None
    product_id: str | None = None
    variant_id: str | None = None
    sku: str | None = None
    refund_id: str | None = None
    candidate_count: int = 0
    is_ambiguous: bool = False
    requires_identifier: bool = False
    truncated: bool = False
    scope_mismatch: str | None = None
    field_errors: dict[str, str] = field(default_factory=dict)

    def get_field(self, output_field: str) -> Any | None:
        return getattr(self, output_field, None)

    def to_provenance_dict(self) -> dict[str, Any]:
        return {
            "tool_name": self.tool_name,
            "source": self.source,
            "source_ref": self.source_ref,
            "source_mode": self.source_mode,
            "observed_at": self.observed_at.isoformat(),
            "field_errors": self.field_errors,
            "merchant_id": self.merchant_id,
            "commerce_session_id": self.commerce_session_id,
            "world_epoch": self.world_epoch,
            "order_id": self.order_id,
            "order_version": self.order_version,
            "payment_id": self.payment_id,
            "provider_ref": self.provider_ref,
            "customer_phone": self.customer_phone,
            "product_id": self.product_id,
            "variant_id": self.variant_id,
            "sku": self.sku,
            "refund_id": self.refund_id,
            "candidate_count": self.candidate_count,
            "is_ambiguous": self.is_ambiguous,
            "requires_identifier": self.requires_identifier,
            "truncated": self.truncated,
            "scope_mismatch": self.scope_mismatch,
        }


def canonicalize_tool_args(args: dict[str, Any]) -> dict[str, Any]:
    """Canonicalize equivalent tool arguments by dropping None values and trimming strings."""
    cleaned: dict[str, Any] = {}
    for key in sorted(args.keys()):
        val = args[key]
        if val is None:
            continue
        if isinstance(val, str):
            stripped = val.strip()
            if not stripped:
                continue
            cleaned[key] = stripped
        else:
            cleaned[key] = val
    return cleaned


def make_tool_signature(tool_name: str, args: dict[str, Any]) -> str:
    """Canonical deduplication signature for a concrete read-tool invocation."""
    return f"{tool_name}:{json.dumps(canonicalize_tool_args(args), sort_keys=True, default=str)}"


def _nonempty_str(value: Any) -> str | None:
    if isinstance(value, str):
        stripped = value.strip()
        if stripped:
            return stripped
    return None


def _strict_int_or_none(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _unique_str_from_records(
    records: list[dict[str, Any]],
    keys: tuple[str, ...],
) -> tuple[str | None, bool]:
    """Return `(unique_value, is_ambiguous)` across a list of dict records."""
    values: set[str] = set()
    for rec in records:
        if not isinstance(rec, dict):
            continue
        for key in keys:
            val = _nonempty_str(rec.get(key))
            if val is not None:
                values.add(val)
                break
    if len(values) == 1:
        return next(iter(values)), False
    if len(values) > 1:
        return None, True
    return None, False


def _check_scope_mismatch(
    *,
    scope: ScopeExpectation | None,
    merchant_id: str | None,
    commerce_session_id: str | None,
    world_epoch: int | None,
) -> str | None:
    if scope is None:
        return None
    if scope.merchant_id and merchant_id != scope.merchant_id:
        return f"Merchant scope mismatch: expected '{scope.merchant_id}', observed '{merchant_id}'."
    if scope.commerce_session_id and commerce_session_id != scope.commerce_session_id:
        return (
            f"Commerce session scope mismatch: expected '{scope.commerce_session_id}', "
            f"observed '{commerce_session_id}'."
        )
    if scope.world_epoch is not None and world_epoch != scope.world_epoch:
        return f"World epoch mismatch: expected {scope.world_epoch}, observed {world_epoch}."
    return None


def normalize_tool_output(
    source_tool: str,
    result: ToolResult,
    *,
    scope: ScopeExpectation | None = None,
) -> NormalizedEntityRefs:
    """Deterministically normalize Simulator or Commerce HTTP ToolResult into typed entity refs.

    Never modifies `result.data`, never synthesizes identifiers from echoed request parameters,
    and never selects the first record from an ambiguous list.
    """
    base_kwargs: dict[str, Any] = {
        "tool_name": source_tool,
        "status": result.status,
        "source": result.source,
        "source_ref": result.source_ref,
        "source_mode": result.source_mode,
        "observed_at": result.observed_at,
    }
    if result.status != "OK":
        return NormalizedEntityRefs(**base_kwargs)

    data = result.data if isinstance(result.data, dict) else {}
    if result.tool_name != source_tool:
        return NormalizedEntityRefs(**base_kwargs, scope_mismatch="Tool identity mismatch.")
    if (
        source_tool in ("get_order", "get_payment_record")
        and data.get("found") is False
        and data.get("is_ambiguous") is not True
    ):
        return NormalizedEntityRefs(**base_kwargs)
    truncated = bool(data.get("truncated") is True)
    top_ambiguous = bool(data.get("is_ambiguous") is True)
    top_requires_id = bool(data.get("requires_identifier") is True)
    top_merchant = _nonempty_str(data.get("merchant_id"))
    top_session = _nonempty_str(data.get("commerce_session_id"))
    top_epoch = _strict_int_or_none(data.get("world_epoch"))

    # Validate all observed rows, including inventory/refund/event collections. An
    # envelope's trusted binding metadata cannot override contradictory entity metadata.
    scope_error = _check_scope_mismatch(
        scope=scope,
        merchant_id=top_merchant,
        commerce_session_id=top_session,
        world_epoch=top_epoch,
    )
    if (
        scope
        and scope.source_binding_id
        and data.get("source_binding_id") != scope.source_binding_id
    ):
        scope_error = "Missing or mismatched source binding."
    records: list[dict[str, Any]] = []
    for key in (
        "order",
        "payment",
        "orders",
        "candidates",
        "refunds",
        "inventory",
        "levels",
        "events",
    ):
        value = data.get(key)
        if isinstance(value, dict):
            records.append(value)
        elif isinstance(value, list):
            if any(not isinstance(row, dict) for row in value):
                return NormalizedEntityRefs(
                    **base_kwargs,
                    is_ambiguous=True,
                    field_errors={"payload": "Malformed entity collection."},
                )
            records.extend(value)
    for record in records:
        for key, expected in (
            ("merchant_id", top_merchant),
            ("commerce_session_id", top_session),
            ("world_epoch", top_epoch),
        ):
            if expected is not None and key in record and record[key] != expected:
                scope_error = f"Entity {key} contradicts source envelope."
    if scope_error:
        return NormalizedEntityRefs(**base_kwargs, scope_mismatch=scope_error)

    if top_ambiguous or top_requires_id:
        return NormalizedEntityRefs(
            **base_kwargs,
            merchant_id=top_merchant,
            commerce_session_id=top_session,
            world_epoch=top_epoch,
            candidate_count=max(0, _strict_int_or_none(data.get("candidate_count")) or 0),
            is_ambiguous=top_ambiguous,
            requires_identifier=top_requires_id,
            truncated=truncated,
        )

    field_errors: dict[str, str] = {}

    if source_tool == "get_order":
        order_obj: dict[str, Any] | None = None
        cand_count = 0
        if isinstance(data.get("order"), dict):
            order_obj = data["order"]
            cand_count = 1
        elif isinstance(data.get("orders"), list):
            orders_list = [o for o in data["orders"] if isinstance(o, dict)]
            cand_count = len(orders_list)
            if cand_count == 1 and not truncated:
                order_obj = orders_list[0]
            elif cand_count > 1:
                return NormalizedEntityRefs(
                    **base_kwargs,
                    merchant_id=top_merchant,
                    commerce_session_id=top_session,
                    world_epoch=top_epoch,
                    candidate_count=cand_count,
                    is_ambiguous=True,
                    truncated=truncated,
                )
        elif data.get("found") is True:
            if data.get("found") is False:
                order_obj = None
            else:
                order_obj = data
                cand_count = 1

        if order_obj is None:
            return NormalizedEntityRefs(
                **base_kwargs,
                merchant_id=top_merchant,
                commerce_session_id=top_session,
                world_epoch=top_epoch,
                candidate_count=cand_count,
                truncated=truncated,
            )

        merchant_id = _nonempty_str(order_obj.get("merchant_id")) or top_merchant
        comm_session = _nonempty_str(order_obj.get("commerce_session_id")) or top_session
        world_epoch = _strict_int_or_none(order_obj.get("world_epoch"))
        if world_epoch is None:
            world_epoch = top_epoch
        scope_err = _check_scope_mismatch(
            scope=scope,
            merchant_id=merchant_id,
            commerce_session_id=comm_session,
            world_epoch=world_epoch,
        )
        if scope_err is not None:
            return NormalizedEntityRefs(
                **base_kwargs,
                merchant_id=merchant_id,
                commerce_session_id=comm_session,
                world_epoch=world_epoch,
                scope_mismatch=scope_err,
            )

        order_id = _nonempty_str(order_obj.get("order_id")) or _nonempty_str(order_obj.get("id"))
        order_version = _strict_int_or_none(order_obj.get("version"))
        customer_phone = _nonempty_str(order_obj.get("customer_phone")) or _nonempty_str(
            order_obj.get("recipient_phone")
        )

        # Nested line items (Simulator: product_id/sku; Commerce HTTP: variant_id/sku_snapshot)
        product_id = _nonempty_str(order_obj.get("product_id"))
        variant_id = _nonempty_str(order_obj.get("variant_id"))
        sku = _nonempty_str(order_obj.get("sku")) or _nonempty_str(order_obj.get("sku_snapshot"))
        items = order_obj.get("items")
        if isinstance(items, list) and len(items) == 1 and isinstance(items[0], dict):
            item0 = items[0]
            product_id = product_id or _nonempty_str(item0.get("product_id"))
            variant_id = variant_id or _nonempty_str(item0.get("variant_id"))
            sku = sku or _nonempty_str(item0.get("sku")) or _nonempty_str(item0.get("sku_snapshot"))
        elif isinstance(items, list) and len(items) > 1:
            dict_items = [it for it in items if isinstance(it, dict)]
            for fname, keys in (
                ("product_id", ("product_id",)),
                ("variant_id", ("variant_id",)),
                ("sku", ("sku", "sku_snapshot")),
            ):
                uniq, amb = _unique_str_from_records(dict_items, keys)
                if amb:
                    field_errors[fname] = (
                        f"Upstream 'get_order' has {len(dict_items)} line items; "
                        f"'{fname}' is ambiguous."
                    )
                elif uniq is not None:
                    if fname == "product_id" and product_id is None:
                        product_id = uniq
                    elif fname == "variant_id" and variant_id is None:
                        variant_id = uniq
                    elif fname == "sku" and sku is None:
                        sku = uniq

        # Nested payment summary inside MiniStore Commerce HTTP OrderResponse
        payment_id: str | None = None
        provider_ref: str | None = None
        nested_pay = order_obj.get("payment")
        if isinstance(nested_pay, dict):
            pay_order_id = _nonempty_str(nested_pay.get("order_id"))
            if pay_order_id is None or order_id is None or pay_order_id == order_id:
                payment_id = _nonempty_str(nested_pay.get("payment_id")) or _nonempty_str(
                    nested_pay.get("id")
                )
                provider_ref = _nonempty_str(nested_pay.get("provider_ref"))
            else:
                field_errors["payment_id"] = (
                    f"Nested payment order_id '{pay_order_id}' does not match order '{order_id}'."
                )
                field_errors["provider_ref"] = field_errors["payment_id"]

        return NormalizedEntityRefs(
            **base_kwargs,
            merchant_id=merchant_id,
            commerce_session_id=comm_session,
            world_epoch=world_epoch,
            order_id=order_id,
            order_version=order_version,
            payment_id=payment_id,
            provider_ref=provider_ref,
            customer_phone=customer_phone,
            product_id=product_id,
            variant_id=variant_id,
            sku=sku,
            candidate_count=cand_count,
            truncated=truncated,
            field_errors=field_errors,
        )

    if source_tool in ("get_payment_record", "find_payment_candidates"):
        pay_obj: dict[str, Any] | None = None
        cand_count = 0

        if data.get("unanchored_amount_search") is True:
            return NormalizedEntityRefs(
                **base_kwargs,
                merchant_id=top_merchant,
                commerce_session_id=top_session,
                world_epoch=top_epoch,
                candidate_count=int(data.get("candidate_count") or 0),
                is_ambiguous=True,
                requires_identifier=True,
                truncated=truncated,
            )

        if isinstance(data.get("payment"), dict):
            pay_obj = data["payment"]
            cand_count = 1
        elif isinstance(data.get("candidates"), list):
            cands = [c for c in data["candidates"] if isinstance(c, dict)]
            cand_count = len(cands)
            if cand_count == 0:
                return NormalizedEntityRefs(
                    **base_kwargs,
                    merchant_id=top_merchant,
                    commerce_session_id=top_session,
                    world_epoch=top_epoch,
                    candidate_count=0,
                    truncated=truncated,
                )
            if cand_count > 1:
                return NormalizedEntityRefs(
                    **base_kwargs,
                    merchant_id=top_merchant,
                    commerce_session_id=top_session,
                    world_epoch=top_epoch,
                    candidate_count=cand_count,
                    is_ambiguous=True,
                    truncated=truncated,
                )
            if truncated:
                return NormalizedEntityRefs(
                    **base_kwargs,
                    merchant_id=top_merchant,
                    commerce_session_id=top_session,
                    world_epoch=top_epoch,
                    candidate_count=cand_count,
                    is_ambiguous=True,
                    truncated=True,
                )
            pay_obj = cands[0]
        elif data.get("found") is True:
            pay_obj = data
            cand_count = 1
        elif data.get("found") is False:
            return NormalizedEntityRefs(
                **base_kwargs,
                merchant_id=top_merchant,
                commerce_session_id=top_session,
                world_epoch=top_epoch,
                candidate_count=0,
                truncated=truncated,
            )

        if pay_obj is None:
            return NormalizedEntityRefs(
                **base_kwargs,
                merchant_id=top_merchant,
                commerce_session_id=top_session,
                world_epoch=top_epoch,
                candidate_count=cand_count,
                truncated=truncated,
            )

        merchant_id = _nonempty_str(pay_obj.get("merchant_id")) or top_merchant
        comm_session = _nonempty_str(pay_obj.get("commerce_session_id")) or top_session
        world_epoch = _strict_int_or_none(pay_obj.get("world_epoch"))
        if world_epoch is None:
            world_epoch = top_epoch
        scope_err = _check_scope_mismatch(
            scope=scope,
            merchant_id=merchant_id,
            commerce_session_id=comm_session,
            world_epoch=world_epoch,
        )
        if scope_err is not None:
            return NormalizedEntityRefs(
                **base_kwargs,
                merchant_id=merchant_id,
                commerce_session_id=comm_session,
                world_epoch=world_epoch,
                scope_mismatch=scope_err,
            )

        payment_id = _nonempty_str(pay_obj.get("payment_id")) or _nonempty_str(pay_obj.get("id"))
        order_id = _nonempty_str(pay_obj.get("order_id"))
        provider_ref = _nonempty_str(pay_obj.get("provider_ref"))
        return NormalizedEntityRefs(
            **base_kwargs,
            merchant_id=merchant_id,
            commerce_session_id=comm_session,
            world_epoch=world_epoch,
            order_id=order_id,
            payment_id=payment_id,
            provider_ref=provider_ref,
            candidate_count=cand_count,
            truncated=truncated,
        )

    if source_tool == "get_refund_history":
        refunds_raw = data.get("refunds")
        refunds = (
            [r for r in refunds_raw if isinstance(r, dict)] if isinstance(refunds_raw, list) else []
        )
        # Do not extract identifiers from NOT_FOUND/conflict responses
        if data.get("cross_order_payment_mismatch") is True:
            return NormalizedEntityRefs(
                **base_kwargs,
                merchant_id=top_merchant,
                commerce_session_id=top_session,
                world_epoch=top_epoch,
                is_ambiguous=True,
                truncated=truncated,
            )

        payment_id = (
            _nonempty_str(data.get("payment_id")) if data.get("payment_found") is True else None
        )
        order_id = _nonempty_str(data.get("order_id")) if data.get("order_found") is True else None
        ref_pay_id, ref_pay_amb = _unique_str_from_records(refunds, ("payment_id",))
        ref_ord_id, ref_ord_amb = _unique_str_from_records(refunds, ("order_id",))
        refund_id, ref_id_amb = _unique_str_from_records(refunds, ("refund_id", "id"))

        if payment_id and ref_pay_id and payment_id != ref_pay_id:
            field_errors["payment_id"] = "Refund belongs to a different payment."
        if order_id and ref_ord_id and order_id != ref_ord_id:
            field_errors["order_id"] = "Refund belongs to a different order."
        if payment_id is None:
            if ref_pay_amb:
                field_errors["payment_id"] = (
                    "Refund history spans multiple payment_ids; cannot auto-select one."
                )
            else:
                payment_id = ref_pay_id
        if order_id is None:
            if ref_ord_amb:
                field_errors["order_id"] = (
                    "Refund history spans multiple order_ids; cannot auto-select one."
                )
            else:
                order_id = ref_ord_id
        if ref_id_amb:
            field_errors["refund_id"] = (
                "Refund history contains multiple refund records; cannot auto-select one."
            )

        scope_err = _check_scope_mismatch(
            scope=scope,
            merchant_id=top_merchant,
            commerce_session_id=top_session,
            world_epoch=top_epoch,
        )
        if scope_err is not None:
            return NormalizedEntityRefs(**base_kwargs, scope_mismatch=scope_err)

        return NormalizedEntityRefs(
            **base_kwargs,
            merchant_id=top_merchant,
            commerce_session_id=top_session,
            world_epoch=top_epoch,
            order_id=order_id,
            payment_id=payment_id,
            refund_id=refund_id,
            candidate_count=len(refunds),
            truncated=truncated,
            field_errors=field_errors,
        )

    if source_tool == "get_inventory":
        raw_rows = data.get("inventory")
        if not isinstance(raw_rows, list):
            raw_rows = data.get("levels")
        rows = [r for r in raw_rows if isinstance(r, dict)] if isinstance(raw_rows, list) else []
        product_id, prod_amb = _unique_str_from_records(rows, ("product_id",))
        variant_id, var_amb = _unique_str_from_records(rows, ("variant_id",))
        sku, sku_amb = _unique_str_from_records(rows, ("sku",))
        if prod_amb:
            field_errors["product_id"] = "Inventory response spans multiple product_ids."
        if var_amb:
            field_errors["variant_id"] = "Inventory response spans multiple variant_ids."
        if sku_amb:
            field_errors["sku"] = "Inventory response spans multiple SKUs."
        return NormalizedEntityRefs(
            **base_kwargs,
            merchant_id=top_merchant,
            commerce_session_id=top_session,
            world_epoch=top_epoch,
            product_id=product_id,
            variant_id=variant_id,
            sku=sku,
            candidate_count=len(rows),
            truncated=truncated,
            field_errors=field_errors,
        )

    if source_tool == "get_order_events":
        if data.get("found") is False:
            return NormalizedEntityRefs(**base_kwargs, candidate_count=0)
        events_raw = data.get("events")
        if not isinstance(events_raw, list):
            events_raw = data.get("payment_events")
        events = (
            [e for e in events_raw if isinstance(e, dict)] if isinstance(events_raw, list) else []
        )
        order_id, ev_oid_amb = _unique_str_from_records(events, ("order_id",))
        if ev_oid_amb:
            field_errors["order_id"] = "Order events span multiple order_ids."
        payment_id, pay_amb = _unique_str_from_records(events, ("payment_id",))
        if pay_amb:
            field_errors["payment_id"] = "Order events span multiple payment_ids."
        return NormalizedEntityRefs(
            **base_kwargs,
            merchant_id=top_merchant,
            commerce_session_id=top_session,
            world_epoch=top_epoch,
            order_id=order_id,
            payment_id=payment_id,
            candidate_count=len(events),
            truncated=truncated,
            field_errors=field_errors,
        )

    return NormalizedEntityRefs(
        **base_kwargs,
        merchant_id=top_merchant,
        commerce_session_id=top_session,
        world_epoch=top_epoch,
        truncated=truncated,
    )


def validate_read_task_graph(
    tasks: list[ReadTaskSpec],
    *,
    max_tasks: int = 6,
    max_depth: int = 3,
    already_executed_signatures: set[str] | None = None,
    source_system: str = "SIMULATOR",
) -> ValidatedTaskGraph:
    """Deterministically validate a READ_TOOL_BATCH DAG before executing any tool."""
    errors: list[str] = []
    prior_sigs = already_executed_signatures or set()
    contracts = read_tool_contracts_for_source(
        source_system, include_server_tools=any(task.server_only for task in tasks)
    )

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
        if task.tool_name not in task.allowed_tools:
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
            if dep in seen_deps:
                errors.append(f"Task '{tid}' lists duplicate dependency '{dep}'.")
                continue
            seen_deps.add(dep)
            indegree[tid] += 1
            dependents_mut[dep].append(tid)

        tool_schema = contracts.get(task.tool_name)
        if tool_schema is None:
            errors.append(f"No input schema registered for tool '{task.tool_name}'.")
            continue

        allowed_props = tool_schema.get("properties") or {}
        for arg_name, ref in task.arg_refs.items():
            if arg_name not in allowed_props:
                errors.append(
                    f"Task '{tid}' ({task.tool_name}) arg_ref targets unknown or unsupported "
                    f"parameter '{arg_name}' for source '{source_system}'."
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
            compatible_inputs = OUTPUT_TO_INPUT_COMPATIBILITY.get(ref.output_field, frozenset())
            if arg_name not in compatible_inputs:
                errors.append(
                    f"Task '{tid}' arg_ref binds incompatible output field '{ref.output_field}' "
                    f"to input parameter '{arg_name}' "
                    f"(compatible: {sorted(compatible_inputs)})."
                )
            if arg_name in task.args and task.args[arg_name] is not None:
                errors.append(
                    f"Task '{tid}' specifies both literal args['{arg_name}'] and "
                    f"arg_refs['{arg_name}']; choose one."
                )

        # Validate arguments upfront (using synthetic placeholder values for arg_refs)
        if not task.arg_refs:
            arg_errs = argument_errors(
                task.tool_name,
                task.args,
                source_system=source_system,
                include_server_tools=task.server_only,
            )
            for err in arg_errs:
                errors.append(f"Task '{tid}' ({task.tool_name}): {err}")
            sig = make_tool_signature(task.tool_name, task.args)
            if sig in batch_literal_sigs:
                errors.append(
                    f"Duplicate identical tool request in batch: '{task.tool_name}' (task '{tid}')."
                )
            elif sig in prior_sigs and not task.fresh_read_reason:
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
            arg_errs = argument_errors(
                task.tool_name,
                probe_args,
                source_system=source_system,
                include_server_tools=task.server_only,
            )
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
    *,
    scope: ScopeExpectation | None = None,
) -> tuple[Any | None, str | None]:
    """Extract a single, authoritative, unambiguous output field from a completed ToolResult."""
    if result.status != "OK":
        return None, f"Upstream tool '{source_tool}' ended with status '{result.status}'."

    normalized = normalize_tool_output(source_tool, result, scope=scope)
    if normalized.scope_mismatch is not None:
        return None, f"Upstream '{source_tool}' rejected: {normalized.scope_mismatch}"
    if normalized.is_ambiguous or normalized.requires_identifier:
        return (
            None,
            f"Upstream tool '{source_tool}' returned an ambiguous or unidentified result "
            f"(candidates={normalized.candidate_count}, truncated={normalized.truncated}); "
            "cannot auto-select target.",
        )
    if output_field in normalized.field_errors:
        return None, normalized.field_errors[output_field]

    val = normalized.get_field(output_field)
    if val in (None, ""):
        return None, f"Field '{output_field}' not present in normalized '{source_tool}' output."
    return val, None


def resolve_task_arguments(
    task: ReadTaskSpec,
    completed_results: dict[str, tuple[ReadTaskSpec, ToolResult]],
    *,
    scope: ScopeExpectation | None = None,
    source_system: str = "SIMULATOR",
) -> tuple[dict[str, Any] | None, str | None]:
    """Substitute typed `arg_refs` and validate resolved arguments against source tool contracts."""
    resolved = canonicalize_tool_args(task.args)
    for arg_name, ref in task.arg_refs.items():
        upstream = completed_results.get(ref.from_task_id)
        if upstream is None:
            return (
                None,
                f"Dependency '{ref.from_task_id}' did not complete; skipped '{task.task_id}'.",
            )
        src_task, src_result = upstream
        val, err = _extract_unambiguous_field(
            src_task.tool_name,
            src_result,
            ref.output_field,
            scope=scope,
        )
        if err is not None:
            return None, f"Task '{task.task_id}' skipped: {err}"
        resolved[arg_name] = val

    arg_errs = argument_errors(
        task.tool_name, resolved, source_system=source_system, include_server_tools=task.server_only
    )
    if arg_errs:
        return (
            None,
            f"Task '{task.task_id}' ({task.tool_name}) failed post-substitution validation: "
            + "; ".join(arg_errs),
        )
    return resolved, None
