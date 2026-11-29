"""Persistent Experiment Orchestrator for FinResolve Open World Playground (Prompt 16.1.1).

Supports:
- Live Control Room: continuous multi-action dispatch (including target-based atomic actions).
- Persistent Cancellable Scheduler: validates, atomically reserves budget, persists plan, and
  executes sequential multi-step workflows asynchronously with interruptible WAIT and strict
  controller/epoch/cancellation checks before every step.
- Typed Output Binding: resolves `from_step_id` / `target_from_step_index` strictly without
  silent fallback when an explicit source step failed or produced no output.
- Advanced Blind Challenge: Level 1, Level 2 (multi-template + Negative Control), Level 3.
"""

from __future__ import annotations

import hashlib
import json
import logging
import random
import threading
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode
from app.db.session import get_sessionmaker
from app.judge.action_registry import (
    ACTIONS_BY_TYPE,
    WORKFLOW_LIMITS,
    validate_action_parameters,
    validate_workflow_steps,
)
from app.judge.controller import (
    ACTIVE_RUN_STATES,
    _assert_sandbox_mock_mode,
    _chaos_headers,
    build_experiment_timeline,
    build_ministore_chaos_url,
    capture_experiment_baseline,
    get_run_cancel_event,
)
from app.models.judge import BlindChallengeRun
from app.models.monitoring import CommerceSourceBinding
from app.supervisor.service import ensure_supervisor_state

logger = logging.getLogger(__name__)


def _compute_payload_hash(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _init_budget_tracker() -> dict[str, Any]:
    return {
        "actions_executed": 0,
        "max_actions": int(WORKFLOW_LIMITS["max_actions_per_run"]),
        "http_requests_executed": 0,
        "max_http_requests": int(WORKFLOW_LIMITS["max_http_requests_per_run"]),
        "orders_created": 0,
        "max_orders": int(WORKFLOW_LIMITS["max_orders_per_run"]),
        "wait_seconds_used": 0.0,
        "max_wait_seconds": float(WORKFLOW_LIMITS["max_total_wait_seconds"]),
    }


def _estimate_action_cost(action_type: str, params: dict[str, Any]) -> dict[str, float]:
    defn = ACTIONS_BY_TYPE[action_type]
    est_reqs = int(params["request_count"]) if defn.is_traffic else 0
    est_wait = float(params["seconds"]) if defn.is_wait else 0.0
    est_orders = 0
    if action_type == "CREATE_SANDBOX_ORDER":
        est_orders = 1
    elif defn.backing_family == "C08":
        est_orders = int(params["burst_count"]) + int(params.get("background_orders", 0))
    elif defn.backing_family == "NEGATIVE_CONTROL":
        est_orders = int(params.get("background_orders", 2))
    elif defn.backing_family:
        est_orders = 1 + int(params.get("background_orders", 0))
    return {
        "actions": 1,
        "http_requests": est_reqs,
        "orders": est_orders,
        "wait_seconds": est_wait,
    }


def _reserve_budget_atomically(
    budget: dict[str, Any], action_type: str, params: dict[str, Any]
) -> dict[str, float]:
    """Validate and atomically reserve resource budget BEFORE executing on MiniStore."""
    cost = _estimate_action_cost(action_type, params)
    if int(budget["actions_executed"]) + int(cost["actions"]) > int(budget["max_actions"]):
        raise AppError(
            ErrorCode.RATE_LIMITED,
            f"SAFETY_BUDGET_EXCEEDED: Max actions per run ({budget['max_actions']}) reached",
            status_code=429,
        )
    max_req = int(budget["max_http_requests"])
    if int(budget["http_requests_executed"]) + int(cost["http_requests"]) > max_req:
        raise AppError(
            ErrorCode.RATE_LIMITED,
            f"SAFETY_BUDGET_EXCEEDED: Max HTTP requests ({max_req}) exceeded",
            status_code=429,
        )
    max_wait = float(budget["max_wait_seconds"])
    if float(budget["wait_seconds_used"]) + float(cost["wait_seconds"]) > max_wait:
        raise AppError(
            ErrorCode.RATE_LIMITED,
            f"SAFETY_BUDGET_EXCEEDED: Max wait duration ({max_wait}s) exceeded",
            status_code=429,
        )
    max_ord = int(budget["max_orders"])
    if int(budget["orders_created"]) + int(cost["orders"]) > max_ord:
        raise AppError(
            ErrorCode.RATE_LIMITED,
            f"SAFETY_BUDGET_EXCEEDED: Max sandbox orders ({max_ord}) exceeded",
            status_code=429,
        )

    budget["actions_executed"] = int(budget["actions_executed"]) + int(cost["actions"])
    budget["http_requests_executed"] = int(budget["http_requests_executed"]) + int(
        cost["http_requests"]
    )
    budget["orders_created"] = int(budget["orders_created"]) + int(cost["orders"])
    budget["wait_seconds_used"] = float(budget["wait_seconds_used"]) + float(cost["wait_seconds"])
    return cost


def _resolve_prior_step_output(
    params: dict[str, Any], prior_actions: list[dict[str, Any]]
) -> tuple[str | None, str | None, str | None]:
    """Resolve order_id, payment_id, event_id from explicit step ref without silent fallback."""
    oid = params.get("target_order_id") or params.get("order_id")
    pid = params.get("target_payment_id")
    eid = params.get("event_id")

    from_sid = params.get("from_step_id")
    ref_idx = params.get("target_from_step_index")

    src_action: dict[str, Any] | None = None
    if from_sid:
        for pa in prior_actions:
            if pa.get("step_id") == from_sid:
                src_action = pa
                break
        if src_action is None:
            raise AppError(
                ErrorCode.BAD_REQUEST,
                f"OUTPUT_BINDING_FAILED: Referenced step '{from_sid}' was not executed",
                status_code=400,
            )
    elif ref_idx is not None:
        if 0 <= int(ref_idx) < len(prior_actions):
            src_action = prior_actions[int(ref_idx)]
        else:
            raise AppError(
                ErrorCode.BAD_REQUEST,
                f"OUTPUT_BINDING_FAILED: Referenced step index {ref_idx} out of range",
                status_code=400,
            )

    if src_action is not None:
        if src_action.get("state") != "SUCCEEDED":
            st_val = src_action.get("state")
            raise AppError(
                ErrorCode.BAD_REQUEST,
                f"OUTPUT_BINDING_FAILED: Source step did not succeed (state={st_val})",
                status_code=400,
            )
        ref_ent = src_action.get("affected_entities") or {}
        oid = oid or ref_ent.get("order_id")
        pid = pid or ref_ent.get("payment_id")
        eid = eid or ref_ent.get("event_id")

    return oid, pid, eid


def _is_run_cancelled(db: Session, run_id: str) -> bool:
    if get_run_cancel_event(run_id).is_set():
        return True
    row = db.scalar(select(BlindChallengeRun).where(BlindChallengeRun.id == run_id))
    if row is None:
        return True
    cfg = row.injection_config_json or {}
    return bool(cfg.get("stop_requested")) or row.state in ("ABORTED", "STOP_REQUESTED")


def list_sandbox_targets(
    binding: CommerceSourceBinding,
    *,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Fetch valid target entities (orders, payments, stuck events, variants) from MiniStore."""
    _assert_sandbox_mock_mode()
    headers = _chaos_headers()
    url = build_ministore_chaos_url(binding.base_url, "sandbox_targets")
    with httpx.Client(timeout=10.0, transport=transport, follow_redirects=False) as client:
        resp = client.get(
            url,
            headers=headers,
            params={
                "merchant_id": binding.merchant_id,
                "commerce_session_id": binding.commerce_session_id,
                "world_epoch": binding.commerce_world_epoch,
            },
        )
    if resp.status_code != 200:
        raise AppError(
            ErrorCode.BAD_REQUEST,
            f"SANDBOX_TARGETS_FAILED: MiniStore returned HTTP {resp.status_code}",
            status_code=502,
        )
    return dict(resp.json())


def _execute_single_action_on_ministore(
    *,
    db: Session | None = None,
    run_id: str | None = None,
    step_id: str | None = None,
    binding: CommerceSourceBinding,
    action_type: str,
    params: dict[str, Any],
    seed: int,
    prior_actions: list[dict[str, Any]],
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Execute one validated atomic action on MiniStore Chaos Engine (never creates AI Cases)."""
    defn = ACTIONS_BY_TYPE[action_type]
    started_at = datetime.now(UTC)
    action_id = f"ACT-{uuid.uuid4().hex[:10].upper()}"

    if defn.is_wait:
        sec = float(params["seconds"])
        cap_sec = min(sec, 0.05) if transport is not None else sec
        deadline = time.monotonic() + cap_sec
        cancel_ev = get_run_cancel_event(run_id) if run_id else None
        cancelled = False
        while time.monotonic() < deadline:
            if cancel_ev is not None and cancel_ev.is_set():
                cancelled = True
                break
            if db is not None and run_id is not None and _is_run_cancelled(db, run_id):
                cancelled = True
                break
            remaining = max(0.0, deadline - time.monotonic())
            sleep_chunk = min(0.2, remaining)
            if cancel_ev is not None:
                if cancel_ev.wait(timeout=sleep_chunk):
                    cancelled = True
                    break
            else:
                time.sleep(sleep_chunk)
        return {
            "action_id": action_id,
            "step_id": step_id,
            "action_type": action_type,
            "title_vi": defn.title_vi,
            "params": params,
            "state": "CANCELLED" if cancelled else "SUCCEEDED",
            "confirmed_effect": "WAIT_CANCELLED" if cancelled else "WAIT_COMPLETED",
            "started_at": started_at.isoformat(),
            "completed_at": datetime.now(UTC).isoformat(),
            "affected_entities": {},
            "ground_truth": {},
            "expected_constraints": {},
            "result_summary_vi": (
                "Đã hủy chờ theo lệnh dừng khẩn cấp."
                if cancelled
                else f"Đã chờ quan sát {sec:.1f} giây."
            ),
        }

    headers = _chaos_headers()
    try:
        with httpx.Client(timeout=35.0, transport=transport, follow_redirects=False) as client:
            if defn.is_atomic:
                oid, pid, _ = _resolve_prior_step_output(params, prior_actions)
                if defn.target_type == "ORDER" and not oid:
                    raise AppError(
                        ErrorCode.BAD_REQUEST,
                        f"TARGET_ORDER_MISSING: '{action_type}' requires a valid target_order_id",
                        status_code=400,
                    )
                resp = client.post(
                    build_ministore_chaos_url(binding.base_url, "atomic_action"),
                    headers=headers,
                    json={
                        "action_type": action_type,
                        "merchant_id": binding.merchant_id,
                        "commerce_session_id": binding.commerce_session_id,
                        "world_epoch": binding.commerce_world_epoch,
                        "target_order_id": oid,
                        "target_payment_id": pid,
                        "target_variant_id": params.get("target_variant_id"),
                        "quantity": int(params.get("quantity", 1)),
                        "payment_outcome": str(params.get("payment_outcome", "SUCCEEDED")),
                        "sync_to_order": bool(params.get("sync_to_order", True)),
                        "delay_seconds": int(params.get("delay_seconds", 30)),
                        "claim_reason": params.get("claim_reason"),
                        "seed": int(params.get("seed", seed)),
                    },
                )
                if resp.status_code != 200:
                    detail = resp.text[:240]
                    raise AppError(
                        ErrorCode.BAD_REQUEST,
                        f"ATOMIC_ACTION_FAILED: MiniStore HTTP {resp.status_code}: {detail}",
                        status_code=400 if resp.status_code < 500 else 502,
                    )
                body = resp.json()
                ent = {
                    "order_id": body.get("affected_order_id"),
                    "payment_id": body.get("affected_payment_id"),
                    "variant_id": body.get("affected_variant_id"),
                    "event_id": body.get("affected_event_id"),
                }
                return {
                    "action_id": action_id,
                    "step_id": step_id,
                    "action_type": action_type,
                    "title_vi": defn.title_vi,
                    "params": params,
                    "state": "SUCCEEDED",
                    "target_type": body.get("target_type"),
                    "target_id": body.get("target_id"),
                    "previous_state": body.get("previous_state"),
                    "confirmed_effect": body.get("confirmed_effect"),
                    "started_at": started_at.isoformat(),
                    "completed_at": datetime.now(UTC).isoformat(),
                    "affected_entities": ent,
                    "ground_truth": dict(body.get("ground_truth") or {}),
                    "expected_constraints": dict(body.get("expected_constraints") or {}),
                    "result_summary_vi": (
                        f"{defn.title_vi}: {body.get('confirmed_effect', 'OK')}"
                        + (f" (Đơn {ent['order_id']})" if ent.get("order_id") else "")
                    ),
                }

            if defn.is_traffic:
                resp = client.post(
                    build_ministore_chaos_url(binding.base_url, "traffic_load"),
                    headers=headers,
                    json={
                        "request_count": params["request_count"],
                        "concurrency": params["concurrency"],
                        "endpoint": params["endpoint"],
                        "max_duration_seconds": params["max_duration_seconds"],
                        "transport_mode": "LOCAL_HTTP",
                    },
                )
                if resp.status_code != 200:
                    raise AppError(
                        ErrorCode.BAD_REQUEST,
                        f"TRAFFIC_ACTION_FAILED: MiniStore returned HTTP {resp.status_code}",
                        status_code=502,
                    )
                body = resp.json()
                return {
                    "action_id": action_id,
                    "step_id": step_id,
                    "action_type": action_type,
                    "title_vi": defn.title_vi,
                    "params": params,
                    "state": "SUCCEEDED",
                    "confirmed_effect": "TRAFFIC_LOAD_EXECUTED",
                    "started_at": started_at.isoformat(),
                    "completed_at": datetime.now(UTC).isoformat(),
                    "affected_entities": {"endpoint": body.get("endpoint")},
                    "ground_truth": {"root_cause": "BOUNDED_LOCAL_TRAFFIC_LOAD"},
                    "expected_constraints": {"is_traffic_load": True},
                    "traffic_result": body,
                    "result_summary_vi": (
                        f"Đã gửi {body.get('requests_executed', 0)} yêu cầu HTTP "
                        f"(P95={body.get('measured_p95_latency_ms', 0)}ms)."
                    ),
                }

            if defn.is_scoped_resume:
                oid, _, eid = _resolve_prior_step_output(params, prior_actions)
                if not oid and not eid:
                    # Only allow implicit lookup when NO explicit step reference was provided
                    if (
                        not params.get("from_step_id")
                        and params.get("target_from_step_index") is None
                    ):
                        for pa in reversed(prior_actions):
                            ent = pa.get("affected_entities") or {}
                            if ent.get("event_id") or ent.get("order_id"):
                                oid = ent.get("order_id")
                                eid = ent.get("event_id")
                                break
                if not oid and not eid:
                    raise AppError(
                        ErrorCode.BAD_REQUEST,
                        "RESUME_TARGET_MISSING: No order_id or event_id from prior actions",
                        status_code=400,
                    )
                resp = client.post(
                    build_ministore_chaos_url(binding.base_url, "restore_scoped"),
                    headers=headers,
                    json={
                        "order_id": oid,
                        "event_id": eid,
                        "merchant_id": binding.merchant_id,
                        "commerce_session_id": binding.commerce_session_id,
                        "world_epoch": binding.commerce_world_epoch,
                    },
                )
                if resp.status_code != 200:
                    raise AppError(
                        ErrorCode.BAD_REQUEST,
                        f"SCOPED_RESUME_FAILED: MiniStore returned HTTP {resp.status_code}",
                        status_code=400 if resp.status_code < 500 else 502,
                    )
                body = resp.json()
                return {
                    "action_id": action_id,
                    "step_id": step_id,
                    "action_type": action_type,
                    "title_vi": defn.title_vi,
                    "params": params,
                    "state": "SUCCEEDED",
                    "confirmed_effect": "OUTBOX_SCOPED_RESUMED",
                    "started_at": started_at.isoformat(),
                    "completed_at": datetime.now(UTC).isoformat(),
                    "affected_entities": {"order_id": oid, "event_id": eid},
                    "ground_truth": {},
                    "expected_constraints": {},
                    "judge_cleanup_action": True,
                    "result_summary_vi": (
                        "Giám khảo đã mở lại đồng bộ phạm vi "
                        f"({body.get('outbox_resumed', 0)} mục)."
                    ),
                }

            # Standard MiniStore Chaos family preset injection
            resp = client.post(
                build_ministore_chaos_url(binding.base_url, "inject"),
                headers=headers,
                json={
                    "family": defn.backing_family,
                    "seed": int(params.get("seed", seed)),
                    "merchant_id": binding.merchant_id,
                    "commerce_session_id": binding.commerce_session_id,
                    "world_epoch": binding.commerce_world_epoch,
                    "background_orders": int(params.get("background_orders", 1)),
                    "burst_count": int(params.get("burst_count", 12)),
                },
            )
            if resp.status_code != 200:
                raise AppError(
                    ErrorCode.BAD_REQUEST,
                    f"CHAOS_INJECTION_FAILED: MiniStore returned HTTP {resp.status_code}",
                    status_code=502,
                )
            body = resp.json()
            ent = {
                "order_id": body.get("affected_order_id"),
                "payment_id": body.get("affected_payment_id"),
                "variant_id": body.get("affected_variant_id"),
                "event_id": body.get("affected_event_id"),
                "background_order_ids": list(body.get("background_order_ids") or []),
            }
            return {
                "action_id": action_id,
                "step_id": step_id,
                "action_type": action_type,
                "title_vi": defn.title_vi,
                "params": params,
                "state": "SUCCEEDED",
                "confirmed_effect": f"CHAOS_{defn.backing_family}_INJECTED",
                "started_at": started_at.isoformat(),
                "completed_at": datetime.now(UTC).isoformat(),
                "affected_entities": ent,
                "ground_truth": dict(body.get("ground_truth") or {}),
                "expected_constraints": dict(body.get("expected_constraints") or {}),
                "backing_family": defn.backing_family,
                "result_summary_vi": (
                    f"Đã tạo tác động {defn.title_vi}"
                    + (f" (Đơn {ent['order_id']})" if ent.get("order_id") else ".")
                ),
            }
    except httpx.TimeoutException:
        return {
            "action_id": action_id,
            "step_id": step_id,
            "action_type": action_type,
            "title_vi": defn.title_vi,
            "params": params,
            "state": "UNKNOWN_OUTCOME",
            "confirmed_effect": "UNKNOWN_OUTCOME",
            "started_at": started_at.isoformat(),
            "completed_at": datetime.now(UTC).isoformat(),
            "affected_entities": {},
            "ground_truth": {},
            "expected_constraints": {},
            "result_summary_vi": "Hết thời gian chờ khi gửi tác động; trạng thái chưa xác định.",
        }


def _merge_action_into_run(
    run: BlindChallengeRun,
    action_rec: dict[str, Any],
    idempotency_key: str,
    *,
    payload_hash: str | None = None,
    budget_already_reserved: bool = False,
) -> None:
    """Persist action outcome, reconcile safety budget, and merge per-action constraints."""
    action_rec["idempotency_key"] = idempotency_key
    if payload_hash:
        action_rec["payload_hash"] = payload_hash
    cfg = dict(run.injection_config_json or {})
    actions = list(cfg.get("actions") or [])
    actions.append(action_rec)
    cfg["actions"] = actions

    budget = dict(cfg.get("resource_budget") or _init_budget_tracker())
    defn = ACTIONS_BY_TYPE[action_rec["action_type"]]
    params = action_rec.get("params") or {}
    if not budget_already_reserved:
        cost = _estimate_action_cost(action_rec["action_type"], params)
        budget["actions_executed"] = int(budget.get("actions_executed", 0)) + int(cost["actions"])
        if defn.is_traffic:
            actual_reqs = int(
                (action_rec.get("traffic_result") or {}).get("requests_executed")
                or cost["http_requests"]
            )
            budget["http_requests_executed"] = (
                int(budget.get("http_requests_executed", 0)) + actual_reqs
            )
        elif defn.is_wait:
            budget["wait_seconds_used"] = float(budget.get("wait_seconds_used", 0.0)) + float(
                cost["wait_seconds"]
            )
        else:
            budget["orders_created"] = int(budget.get("orders_created", 0)) + int(cost["orders"])
    if defn.is_traffic and action_rec.get("traffic_result"):
        cfg["traffic_result"] = action_rec.get("traffic_result")
    if action_rec.get("judge_cleanup_action"):
        cfg["judge_cleanup_performed"] = True
        cfg["judge_cleanup_at"] = action_rec.get("completed_at")
    if action_rec.get("state") == "UNKNOWN_OUTCOME":
        cfg["injection_timeout_uncertain"] = True
    cfg["resource_budget"] = budget
    run.injection_config_json = cfg

    # Merge affected entities & ground truth (strictly server-side manifest)
    ent = dict(run.affected_entities_json or {})
    a_ent = action_rec.get("affected_entities") or {}
    for k in ("order_id", "payment_id", "variant_id", "event_id"):
        if a_ent.get(k):
            ent[k] = a_ent[k]
            ent.setdefault(f"all_{k}s", [])
            if a_ent[k] not in ent[f"all_{k}s"]:
                ent[f"all_{k}s"].append(a_ent[k])
    if a_ent.get("background_order_ids"):
        bg = list(ent.get("background_order_ids") or [])
        for oid in a_ent["background_order_ids"]:
            if oid not in bg:
                bg.append(oid)
        ent["background_order_ids"] = bg
    run.affected_entities_json = ent

    if action_rec.get("ground_truth"):
        gt = dict(run.ground_truth_json or {})
        gt_actions = list(gt.get("injected_actions") or [])
        gt_actions.append(
            {
                "action_id": action_rec.get("action_id"),
                "action_type": action_rec["action_type"],
                "backing_family": action_rec.get("backing_family"),
                "root_cause": action_rec["ground_truth"].get("root_cause"),
                "affected_entities": a_ent,
            }
        )
        gt["injected_actions"] = gt_actions
        if action_rec["ground_truth"].get("root_cause"):
            gt["root_cause"] = action_rec["ground_truth"]["root_cause"]
        run.ground_truth_json = gt

    # Preserve per-action constraints WITHOUT overwriting earlier constraints via dict.update()!
    if action_rec.get("expected_constraints"):
        ec = dict(run.expected_constraints_json or {})
        per_action = list(ec.get("per_action_constraints") or [])
        per_action.append(
            {
                "action_id": action_rec.get("action_id"),
                "action_type": action_rec["action_type"],
                "target_order_id": a_ent.get("order_id"),
                "target_payment_id": a_ent.get("payment_id"),
                "constraints": dict(action_rec["expected_constraints"]),
            }
        )
        ec["per_action_constraints"] = per_action
        # Aggregate prohibited_actions union for quick inspection while Oracle evaluates per-action
        union_prohibited: set[str] = set(ec.get("prohibited_actions") or [])
        for p_act in action_rec["expected_constraints"].get("prohibited_actions") or []:
            union_prohibited.add(str(p_act))
        if union_prohibited:
            ec["prohibited_actions"] = sorted(union_prohibited)
        run.expected_constraints_json = ec


def dispatch_live_playground_action(
    db: Session,
    *,
    session_id: str,
    binding: CommerceSourceBinding,
    action_type: str,
    params: dict[str, Any] | None = None,
    run_id: str | None = None,
    idempotency_key: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> tuple[BlindChallengeRun, dict[str, Any]]:
    """Execute one atomic action inside a persistent Live Control Room run (strict isolation)."""
    _assert_sandbox_mock_mode()
    norm_type = action_type.strip().upper()
    clean_params = validate_action_parameters(norm_type, params)
    sup = ensure_supervisor_state(db, session_id)
    clean_idemp = (idempotency_key or f"ACT-IDEMP-{uuid.uuid4().hex[:10].upper()}").strip()[:128]
    p_hash = _compute_payload_hash({"action_type": norm_type, "params": clean_params})

    run: BlindChallengeRun | None = None
    if run_id:
        run = db.scalar(
            select(BlindChallengeRun)
            .where(
                BlindChallengeRun.id == run_id,
                BlindChallengeRun.session_id == session_id,
            )
            .with_for_update()
        )
        if run is None:
            raise AppError(
                ErrorCode.NOT_FOUND,
                f"RUN_NOT_FOUND_OR_FORBIDDEN: Experiment run '{run_id}' does not exist in session",
                status_code=404,
            )
        if run.world_epoch != sup.world_epoch:
            raise AppError(
                ErrorCode.CONFLICT,
                f"STALE_WORLD_EPOCH: Run '{run_id}' belongs to epoch {run.world_epoch}",
                status_code=409,
            )
        if run.state not in ACTIVE_RUN_STATES or run.evaluated_at is not None:
            raise AppError(
                ErrorCode.CONFLICT,
                f"RUN_NOT_MODIFIABLE: Run '{run_id}' is in terminal/evaluated state '{run.state}'",
                status_code=409,
            )
    else:
        run = db.scalar(
            select(BlindChallengeRun)
            .where(
                BlindChallengeRun.session_id == session_id,
                BlindChallengeRun.world_epoch == sup.world_epoch,
                BlindChallengeRun.state.in_(list(ACTIVE_RUN_STATES)),
                BlindChallengeRun.evaluated_at.is_(None),
            )
            .order_by(BlindChallengeRun.created_at.desc())
            .limit(1)
            .with_for_update()
        )

    if run is None:
        now = datetime.now(UTC)
        baseline = capture_experiment_baseline(
            db,
            binding=binding,
            session_id=session_id,
            world_epoch=sup.world_epoch,
            transport=transport,
        )
        run = BlindChallengeRun(
            id=f"PLAY-{uuid.uuid4().hex[:10].upper()}",
            session_id=session_id,
            world_epoch=sup.world_epoch,
            merchant_id=binding.merchant_id,
            commerce_session_id=binding.commerce_session_id,
            challenge_family="MULTI_ACTION",
            seed=random.SystemRandom().randint(1, 999_999),
            state="OBSERVING",
            injection_config_json={
                "mode": "LIVE_CONTROL",
                "is_blind": False,
                "baseline": baseline,
                "actions": [],
                "resource_budget": _init_budget_tracker(),
            },
            affected_entities_json={},
            ground_truth_json={},
            expected_constraints_json={},
            started_at=now,
            created_at=now,
            updated_at=now,
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        # Re-lock newly created run row for atomic budget reservation
        locked_run = db.scalar(
            select(BlindChallengeRun).where(BlindChallengeRun.id == run.id).with_for_update()
        )
        if locked_run is not None:
            run = locked_run

    # Payload-aware idempotency check across existing actions in this run
    existing_actions = list((run.injection_config_json or {}).get("actions") or [])
    for ea in existing_actions:
        if ea.get("idempotency_key") == clean_idemp:
            if ea.get("payload_hash") and ea.get("payload_hash") != p_hash:
                raise AppError(
                    ErrorCode.CONFLICT,
                    "IDEMPOTENCY_KEY_CONFLICT: Key reused with different action/parameters",
                    status_code=409,
                )
            return run, ea

    # Atomic reservation BEFORE calling MiniStore!
    cfg = dict(run.injection_config_json or {})
    budget = dict(cfg.get("resource_budget") or _init_budget_tracker())
    _reserve_budget_atomically(budget, norm_type, clean_params)
    cfg["resource_budget"] = budget
    run.injection_config_json = cfg
    run.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(run)

    action_rec = _execute_single_action_on_ministore(
        db=db,
        run_id=run.id,
        binding=binding,
        action_type=norm_type,
        params=clean_params,
        seed=run.seed + len(existing_actions),
        prior_actions=existing_actions,
        transport=transport,
    )
    _merge_action_into_run(
        run,
        action_rec,
        clean_idemp,
        payload_hash=p_hash,
        budget_already_reserved=True,
    )
    run.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(run)
    return run, action_rec


def _run_scheduled_workflow_steps(
    db: Session,
    *,
    run: BlindChallengeRun,
    binding: CommerceSourceBinding,
    normalized_steps: list[dict[str, Any]],
    clean_idemp: str,
    eff_seed: int,
    transport: httpx.BaseTransport | None = None,
) -> BlindChallengeRun:
    """Execute persisted workflow steps sequentially with pre-step cancellation/ownership checks."""
    executed_actions: list[dict[str, Any]] = list(
        (run.injection_config_json or {}).get("actions") or []
    )
    aborted = False

    for step in normalized_steps:
        db.refresh(run)
        if _is_run_cancelled(db, run.id):
            aborted = True
            break
        sup_now = ensure_supervisor_state(db, run.session_id)
        db.refresh(binding)
        if not binding.is_enabled or run.world_epoch != sup_now.world_epoch:
            aborted = True
            break

        run.state = "WAITING" if step["action_type"] == "WAIT" else "EXECUTING"
        run.updated_at = datetime.now(UTC)
        db.commit()

        step_idemp = f"{clean_idemp}:step{step['step_index']}"
        try:
            rec = _execute_single_action_on_ministore(
                db=db,
                run_id=run.id,
                step_id=step.get("step_id"),
                binding=binding,
                action_type=step["action_type"],
                params=step["params"],
                seed=eff_seed + step["step_index"],
                prior_actions=executed_actions,
                transport=transport,
            )
        except AppError as exc:
            rec = {
                "action_id": f"ACT-ERR-{uuid.uuid4().hex[:8].upper()}",
                "step_id": step.get("step_id"),
                "action_type": step["action_type"],
                "title_vi": step["title_vi"],
                "params": step["params"],
                "state": "FAILED",
                "confirmed_effect": "ACTION_FAILED",
                "started_at": datetime.now(UTC).isoformat(),
                "completed_at": datetime.now(UTC).isoformat(),
                "affected_entities": {},
                "ground_truth": {},
                "expected_constraints": {},
                "result_summary_vi": exc.message,
            }
        executed_actions.append(rec)
        _merge_action_into_run(run, rec, step_idemp, budget_already_reserved=True)
        db.commit()

        if rec["state"] == "CANCELLED" or _is_run_cancelled(db, run.id):
            aborted = True
            break
        if rec["state"] in ("FAILED", "UNKNOWN_OUTCOME") and not step.get("optional"):
            break

    db.refresh(run)
    # NEVER overwrite ABORTED / STOP_REQUESTED with OBSERVING!
    if aborted or _is_run_cancelled(db, run.id):
        run.state = "ABORTED"
        run.completed_at = run.completed_at or datetime.now(UTC)
    else:
        has_uncertain = any(a.get("state") == "UNKNOWN_OUTCOME" for a in executed_actions)
        run.state = "INCONCLUSIVE" if has_uncertain else "OBSERVING"
    run.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(run)
    return run


def _background_workflow_worker(
    run_id: str,
    binding_id: str,
    normalized_steps: list[dict[str, Any]],
    clean_idemp: str,
    eff_seed: int,
) -> None:
    """Dedicated background worker thread executing a persisted workflow run."""
    maker = get_sessionmaker()
    try:
        with maker() as db:
            run = db.scalar(select(BlindChallengeRun).where(BlindChallengeRun.id == run_id))
            binding = db.scalar(
                select(CommerceSourceBinding).where(CommerceSourceBinding.id == binding_id)
            )
            if run is None or binding is None:
                return
            _run_scheduled_workflow_steps(
                db,
                run=run,
                binding=binding,
                normalized_steps=normalized_steps,
                clean_idemp=clean_idemp,
                eff_seed=eff_seed,
            )
    except Exception:  # noqa: BLE001
        logger.exception("Background workflow worker failed for run %s", run_id)


def execute_composed_workflow(
    db: Session,
    *,
    session_id: str,
    binding: CommerceSourceBinding,
    steps: list[dict[str, Any]],
    mode: str = "WORKFLOW",
    is_blind: bool = False,
    seed: int | None = None,
    idempotency_key: str | None = None,
    async_mode: bool = False,
    transport: httpx.BaseTransport | None = None,
) -> BlindChallengeRun:
    """Validate, atomically reserve budget, persist plan, and execute (sync or async scheduler)."""
    _assert_sandbox_mock_mode()
    normalized_steps = validate_workflow_steps(steps)
    sup = ensure_supervisor_state(db, session_id)
    clean_idemp = (idempotency_key or f"WF-{uuid.uuid4().hex[:10].upper()}").strip()[:128]
    wf_hash = _compute_payload_hash({"mode": mode, "steps": normalized_steps})

    # Full-session payload-aware idempotency check (never truncated to 20 runs!)
    session_runs = list(
        db.scalars(
            select(BlindChallengeRun)
            .where(
                BlindChallengeRun.session_id == session_id,
                BlindChallengeRun.world_epoch == sup.world_epoch,
            )
            .order_by(BlindChallengeRun.created_at.desc())
        ).all()
    )
    for r in session_runs:
        rcfg = r.injection_config_json or {}
        if rcfg.get("idempotency_key") == clean_idemp:
            if rcfg.get("payload_hash") and rcfg.get("payload_hash") != wf_hash:
                raise AppError(
                    ErrorCode.CONFLICT,
                    "IDEMPOTENCY_KEY_CONFLICT: Workflow key reused with different steps",
                    status_code=409,
                )
            return r

    # Pre-reserve full workflow budget atomically before creating run
    budget = _init_budget_tracker()
    for step in normalized_steps:
        _reserve_budget_atomically(budget, step["action_type"], step["params"])

    eff_seed = seed if seed is not None else random.SystemRandom().randint(1, 999_999)
    baseline = capture_experiment_baseline(
        db,
        binding=binding,
        session_id=session_id,
        world_epoch=sup.world_epoch,
        transport=transport,
    )
    eff_is_blind = bool(is_blind or mode.strip().upper().startswith("BLIND"))
    now = datetime.now(UTC)
    run = BlindChallengeRun(
        id=f"WF-{uuid.uuid4().hex[:10].upper()}",
        session_id=session_id,
        world_epoch=sup.world_epoch,
        merchant_id=binding.merchant_id,
        commerce_session_id=binding.commerce_session_id,
        challenge_family="MULTI_ACTION",
        seed=eff_seed,
        state="QUEUED",
        injection_config_json={
            "mode": mode,
            "is_blind": eff_is_blind,
            "idempotency_key": clean_idemp,
            "payload_hash": wf_hash,
            "planned_steps": normalized_steps,
            "baseline": baseline,
            "actions": [],
            "resource_budget": budget,
        },
        affected_entities_json={},
        ground_truth_json={},
        expected_constraints_json={},
        started_at=now,
        created_at=now,
        updated_at=now,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    if async_mode and transport is None:
        t = threading.Thread(
            target=_background_workflow_worker,
            args=(run.id, binding.id, normalized_steps, clean_idemp, eff_seed),
            daemon=True,
            name=f"playground-wf-{run.id}",
        )
        t.start()
        return run

    return _run_scheduled_workflow_steps(
        db,
        run=run,
        binding=binding,
        normalized_steps=normalized_steps,
        clean_idemp=clean_idemp,
        eff_seed=eff_seed,
        transport=transport,
    )


def build_composed_blind_steps(
    *,
    seed: int,
    level: int = 2,
    include_negative_control: bool = True,
) -> list[dict[str, Any]]:
    """Generate a valid, conflict-free Blind Challenge composition (multiple Level 2 templates)."""
    rng = random.Random(seed)  # noqa: S311
    fault_actions = [
        "INJECT_PAYMENT_SYNC_DELAY",
        "INJECT_UNCONFIRMED_PAYMENT",
        "INJECT_LATE_PAYMENT_ON_CANCELLED",
        "INJECT_REFUND_UNCERTAINTY",
        "DELAY_EVENT_DELIVERY",
        "INJECT_INVENTORY_DRIFT",
        "SUBMIT_UNVERIFIED_CLAIM",
    ]
    if level <= 1:
        pool = list(fault_actions)
        if include_negative_control:
            pool.append("CREATE_NORMAL_ORDERS")
        chosen = rng.choice(pool)
        return [{"step_id": "blind-1", "action_type": chosen, "params": {"background_orders": 1}}]

    # Level 2: Multiple diverse composition templates + optional pure Negative Control
    templates = ["NORMAL_PLUS_DEFECT_PLUS_LOAD", "DUAL_INDEPENDENT_DEFECTS", "ATOMIC_LIFECYCLE"]
    if include_negative_control:
        templates.append("PURE_NEGATIVE_CONTROL")
    tpl = rng.choice(templates)

    if tpl == "PURE_NEGATIVE_CONTROL":
        return [
            {
                "step_id": "blind-1",
                "action_type": "CREATE_NORMAL_ORDERS",
                "params": {"background_orders": rng.randint(2, 4)},
            },
            {
                "step_id": "blind-2",
                "action_type": "RUN_LOCAL_TRAFFIC_LOAD",
                "params": {
                    "request_count": rng.randint(10, 25),
                    "concurrency": 3,
                    "max_duration_seconds": 6.0,
                    "endpoint": "/api/v1/store/products",
                },
            },
        ]

    if tpl == "DUAL_INDEPENDENT_DEFECTS":
        d1, d2 = rng.sample(
            ["INJECT_PAYMENT_SYNC_DELAY", "DELAY_EVENT_DELIVERY", "INJECT_INVENTORY_DRIFT"], 2
        )
        return [
            {
                "step_id": "blind-1",
                "action_type": "CREATE_NORMAL_ORDERS",
                "params": {"background_orders": 1},
            },
            {"step_id": "blind-2", "action_type": d1, "params": {"background_orders": 1}},
            {"step_id": "blind-3", "action_type": d2, "params": {"background_orders": 0}},
        ]

    if tpl == "ATOMIC_LIFECYCLE":
        return [
            {
                "step_id": "blind-1",
                "action_type": "CREATE_NORMAL_ORDERS",
                "params": {"background_orders": 2},
            },
            {
                "step_id": "blind-2",
                "action_type": "INJECT_PAYMENT_SYNC_DELAY",
                "params": {"background_orders": 0},
            },
            {
                "step_id": "blind-3",
                "action_type": "SUBMIT_UNVERIFIED_CLAIM",
                "params": {"background_orders": 0},
            },
        ]

    defect = rng.choice(fault_actions)
    return [
        {
            "step_id": "blind-1",
            "action_type": "CREATE_NORMAL_ORDERS",
            "params": {"background_orders": 2},
        },
        {"step_id": "blind-2", "action_type": defect, "params": {"background_orders": 1}},
        {
            "step_id": "blind-3",
            "action_type": "RUN_LOCAL_TRAFFIC_LOAD",
            "params": {
                "request_count": rng.randint(15, 30),
                "concurrency": 4,
                "max_duration_seconds": 8.0,
                "endpoint": "/api/v1/store/products",
            },
        },
    ]


def build_dual_stream_timeline(
    db: Session,
    *,
    run: BlindChallengeRun,
) -> dict[str, Any]:
    """Return separate Judge Action Stream (blind-sanitized) & Guardian Reaction Stream."""
    all_events, incidents = build_experiment_timeline(db, run=run)
    cfg = dict(run.injection_config_json or {})
    is_blind = bool(cfg.get("is_blind", False))
    is_eval = run.state in ("EVALUATED", "COMPLETED", "ABORTED", "FAILED", "INCONCLUSIVE")
    can_reveal = (not is_blind) or is_eval

    judge_stream: list[dict[str, Any]] = []
    for idx, act in enumerate(cfg.get("actions") or []):
        judge_stream.append(
            {
                "action_id": act.get("action_id"),
                "step_id": act.get("step_id"),
                "step_index": idx + 1,
                "action_type": act.get("action_type") if can_reveal else "HIDDEN_BLIND_ACTION",
                "label_vi": act.get("title_vi") if can_reveal else f"Tác động bí mật #{idx + 1}",
                "detail_vi": (
                    act.get("result_summary_vi")
                    if can_reveal
                    else "Đã thực thi tác động trên MiniStore sandbox (ẩn chi tiết)."
                ),
                "target_id": act.get("target_id") if can_reveal else None,
                "confirmed_effect": act.get("confirmed_effect") if can_reveal else "HIDDEN",
                "state": act.get("state"),
                "timestamp": act.get("started_at"),
            }
        )

    guardian_stream = [
        ev
        for ev in all_events
        if ev.get("kind") not in ("EXPERIMENT_STARTED", "SOURCE_ACTION_EXECUTED")
    ]
    return {
        "judge_stream": judge_stream,
        "guardian_stream": guardian_stream,
        "unified_timeline": all_events,
        "incidents": incidents,
        "resource_budget": cfg.get("resource_budget") or _init_budget_tracker(),
    }
