"""Persistent Experiment Orchestrator for FinResolve Open World Playground (Prompt 16.1).

Supports:
- Live Control Room: continuous multi-action dispatch even while AI Guardian is investigating.
- Scenario Builder: server-side sequential multi-step workflows with bounded WAIT & output binding.
- Advanced Blind Challenge: Level 1 (single), Level 2 (multi-action), Level 3 (judge-built blind).
- Strict Resource Safety Budget, Idempotency, and Ground-Truth Isolation.
"""

from __future__ import annotations

import random
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode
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
)
from app.models.judge import BlindChallengeRun
from app.models.monitoring import CommerceSourceBinding
from app.supervisor.service import ensure_supervisor_state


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


def _check_and_reserve_budget(
    budget: dict[str, Any], action_type: str, params: dict[str, Any]
) -> None:
    defn = ACTIONS_BY_TYPE[action_type]
    if budget["actions_executed"] + 1 > budget["max_actions"]:
        raise AppError(
            ErrorCode.RATE_LIMITED,
            f"SAFETY_BUDGET_EXCEEDED: Max actions per run ({budget['max_actions']}) reached",
            status_code=429,
        )
    if defn.is_traffic:
        req_n = int(params["request_count"])
        max_req = budget["max_http_requests"]
        if budget["http_requests_executed"] + req_n > max_req:
            raise AppError(
                ErrorCode.RATE_LIMITED,
                f"SAFETY_BUDGET_EXCEEDED: Max HTTP requests ({max_req}) exceeded",
                status_code=429,
            )
    if defn.is_wait:
        sec = float(params["seconds"])
        max_wait = budget["max_wait_seconds"]
        if budget["wait_seconds_used"] + sec > max_wait:
            raise AppError(
                ErrorCode.RATE_LIMITED,
                f"SAFETY_BUDGET_EXCEEDED: Max wait duration ({max_wait}s) exceeded",
                status_code=429,
            )
    est_orders = 0
    if defn.backing_family == "C08":
        est_orders = int(params["burst_count"]) + int(params.get("background_orders", 0))
    elif defn.backing_family:
        est_orders = 1 + int(params.get("background_orders", 0))
    if budget["orders_created"] + est_orders > budget["max_orders"]:
        raise AppError(
            ErrorCode.RATE_LIMITED,
            f"SAFETY_BUDGET_EXCEEDED: Max sandbox orders ({budget['max_orders']}) exceeded",
            status_code=429,
        )


def _execute_single_action_on_ministore(
    *,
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
        # Bounded sleep (in test environments with MockTransport cap wall-clock sleep at 0.05s)
        time.sleep(min(sec, 0.05) if transport is not None else sec)
        return {
            "action_id": action_id,
            "action_type": action_type,
            "title_vi": defn.title_vi,
            "params": params,
            "state": "SUCCEEDED",
            "started_at": started_at.isoformat(),
            "completed_at": datetime.now(UTC).isoformat(),
            "affected_entities": {},
            "ground_truth": {},
            "expected_constraints": {},
            "result_summary_vi": f"Đã chờ quan sát {sec:.1f} giây.",
        }

    headers = _chaos_headers()
    try:
        with httpx.Client(timeout=35.0, transport=transport, follow_redirects=False) as client:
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
                    "action_type": action_type,
                    "title_vi": defn.title_vi,
                    "params": params,
                    "state": "SUCCEEDED",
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
                oid = params.get("order_id")
                eid = params.get("event_id")
                ref_idx = params.get("target_from_step_index")
                if ref_idx is not None and 0 <= ref_idx < len(prior_actions):
                    ref_ent = prior_actions[ref_idx].get("affected_entities") or {}
                    oid = oid or ref_ent.get("order_id")
                    eid = eid or ref_ent.get("event_id")
                if not oid and not eid:
                    # Fallback to most recent prior action with an order_id or event_id
                    for pa in reversed(prior_actions):
                        ent = pa.get("affected_entities") or {}
                        if ent.get("order_id") or ent.get("event_id"):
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
                    json={"order_id": oid, "event_id": eid},
                )
                if resp.status_code != 200:
                    raise AppError(
                        ErrorCode.BAD_REQUEST,
                        f"SCOPED_RESUME_FAILED: MiniStore returned HTTP {resp.status_code}",
                        status_code=502,
                    )
                body = resp.json()
                return {
                    "action_id": action_id,
                    "action_type": action_type,
                    "title_vi": defn.title_vi,
                    "params": params,
                    "state": "SUCCEEDED",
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

            # Standard MiniStore Chaos family injection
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
                "action_type": action_type,
                "title_vi": defn.title_vi,
                "params": params,
                "state": "SUCCEEDED",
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
            "action_type": action_type,
            "title_vi": defn.title_vi,
            "params": params,
            "state": "UNKNOWN_OUTCOME",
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
) -> None:
    """Persist action outcome, update safety budget, and merge manifest on BlindChallengeRun."""
    action_rec["idempotency_key"] = idempotency_key
    cfg = dict(run.injection_config_json or {})
    actions = list(cfg.get("actions") or [])
    actions.append(action_rec)
    cfg["actions"] = actions

    budget = dict(cfg.get("resource_budget") or _init_budget_tracker())
    budget["actions_executed"] = int(budget.get("actions_executed", 0)) + 1
    defn = ACTIONS_BY_TYPE[action_rec["action_type"]]
    params = action_rec.get("params") or {}
    if defn.is_traffic:
        budget["http_requests_executed"] = int(budget.get("http_requests_executed", 0)) + int(
            (action_rec.get("traffic_result") or {}).get("requests_executed")
            or params.get("request_count", 0)
        )
        cfg["traffic_result"] = action_rec.get("traffic_result")
    elif defn.is_wait:
        budget["wait_seconds_used"] = float(budget.get("wait_seconds_used", 0.0)) + float(
            params.get("seconds", 0.0)
        )
    elif defn.backing_family == "C08":
        budget["orders_created"] = int(budget.get("orders_created", 0)) + int(
            params.get("burst_count", 12)
        )
    elif defn.backing_family:
        budget["orders_created"] = (
            int(budget.get("orders_created", 0)) + 1 + int(params.get("background_orders", 0))
        )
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
                "action_type": action_rec["action_type"],
                "backing_family": action_rec.get("backing_family"),
                "root_cause": action_rec["ground_truth"].get("root_cause"),
            }
        )
        gt["injected_actions"] = gt_actions
        if action_rec["ground_truth"].get("root_cause"):
            gt["root_cause"] = action_rec["ground_truth"]["root_cause"]
        run.ground_truth_json = gt

    if action_rec.get("expected_constraints"):
        ec = dict(run.expected_constraints_json or {})
        ec.update(action_rec["expected_constraints"])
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
    """Execute one atomic action inside a persistent Live Control Room run (multi-action safe!)."""
    _assert_sandbox_mock_mode()
    clean_params = validate_action_parameters(action_type, params)
    sup = ensure_supervisor_state(db, session_id)
    clean_idemp = (idempotency_key or f"ACT-IDEMP-{uuid.uuid4().hex[:10].upper()}").strip()[:128]

    run: BlindChallengeRun | None = None
    if run_id:
        run = db.scalar(
            select(BlindChallengeRun).where(
                BlindChallengeRun.id == run_id,
                BlindChallengeRun.session_id == session_id,
                BlindChallengeRun.world_epoch == sup.world_epoch,
            )
        )
    if run is None:
        run = db.scalar(
            select(BlindChallengeRun)
            .where(
                BlindChallengeRun.session_id == session_id,
                BlindChallengeRun.world_epoch == sup.world_epoch,
                BlindChallengeRun.state.in_(list(ACTIVE_RUN_STATES)),
            )
            .order_by(BlindChallengeRun.created_at.desc())
            .limit(1)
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

    # Idempotency check across existing actions in this run
    existing_actions = list((run.injection_config_json or {}).get("actions") or [])
    for ea in existing_actions:
        if ea.get("idempotency_key") == clean_idemp:
            return run, ea

    budget = dict(
        (run.injection_config_json or {}).get("resource_budget") or _init_budget_tracker()
    )
    _check_and_reserve_budget(budget, action_type.strip().upper(), clean_params)

    action_rec = _execute_single_action_on_ministore(
        binding=binding,
        action_type=action_type.strip().upper(),
        params=clean_params,
        seed=run.seed + len(existing_actions),
        prior_actions=existing_actions,
        transport=transport,
    )
    _merge_action_into_run(run, action_rec, clean_idemp)
    run.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(run)
    return run, action_rec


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
    transport: httpx.BaseTransport | None = None,
) -> BlindChallengeRun:
    """Execute a validated multi-step Scenario Builder or Blind Level 2/3 workflow on server."""
    _assert_sandbox_mock_mode()
    normalized_steps = validate_workflow_steps(steps)
    sup = ensure_supervisor_state(db, session_id)
    clean_idemp = (idempotency_key or f"WF-{uuid.uuid4().hex[:10].upper()}").strip()[:128]

    # Idempotent replay guard
    recent = list(
        db.scalars(
            select(BlindChallengeRun)
            .where(
                BlindChallengeRun.session_id == session_id,
                BlindChallengeRun.world_epoch == sup.world_epoch,
            )
            .order_by(BlindChallengeRun.created_at.desc())
            .limit(20)
        ).all()
    )
    for r in recent:
        if (r.injection_config_json or {}).get("idempotency_key") == clean_idemp:
            return r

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
        state="INJECTING",
        injection_config_json={
            "mode": mode,
            "is_blind": eff_is_blind,
            "idempotency_key": clean_idemp,
            "planned_steps": normalized_steps,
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

    executed_actions: list[dict[str, Any]] = []
    for step in normalized_steps:
        step_idemp = f"{clean_idemp}:step{step['step_index']}"
        try:
            rec = _execute_single_action_on_ministore(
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
                "action_type": step["action_type"],
                "title_vi": step["title_vi"],
                "params": step["params"],
                "state": "FAILED",
                "started_at": datetime.now(UTC).isoformat(),
                "completed_at": datetime.now(UTC).isoformat(),
                "affected_entities": {},
                "ground_truth": {},
                "expected_constraints": {},
                "result_summary_vi": exc.message,
            }
        executed_actions.append(rec)
        _merge_action_into_run(run, rec, step_idemp)
        db.commit()
        if rec["state"] in ("FAILED", "UNKNOWN_OUTCOME") and not step.get("optional"):
            break

    has_uncertain = any(a.get("state") == "UNKNOWN_OUTCOME" for a in executed_actions)
    run.state = "INCONCLUSIVE" if has_uncertain else "OBSERVING"
    run.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(run)
    return run


def build_composed_blind_steps(
    *,
    seed: int,
    level: int = 2,
    include_negative_control: bool = True,
) -> list[dict[str, Any]]:
    """Generate a valid, conflict-free Blind Challenge action composition (Level 1 or Level 2)."""
    rng = random.Random(seed)  # noqa: S311
    fault_actions = [
        "INJECT_PAYMENT_SYNC_DELAY",
        "INJECT_UNCONFIRMED_PAYMENT",
        "INJECT_LATE_PAYMENT_ON_CANCELLED",
        "INJECT_REFUND_UNCERTAINTY",
        "INJECT_INVENTORY_DRIFT",
        "DELAY_EVENT_DELIVERY",
        "SUBMIT_UNVERIFIED_CLAIM",
    ]
    if level <= 1:
        pool = list(fault_actions)
        if include_negative_control:
            pool.append("CREATE_NORMAL_ORDERS")
        chosen = rng.choice(pool)
        return [{"action_type": chosen, "params": {"background_orders": 1}}]

    # Level 2: Normal activity + 1 random business defect + bounded traffic load
    defect = rng.choice(fault_actions)
    return [
        {"action_type": "CREATE_NORMAL_ORDERS", "params": {"background_orders": 2}},
        {"action_type": defect, "params": {"background_orders": 1}},
        {
            "action_type": "RUN_LOCAL_TRAFFIC_LOAD",
            "params": {
                "request_count": 20,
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
                "step_index": idx + 1,
                "action_type": act.get("action_type") if can_reveal else "HIDDEN_BLIND_ACTION",
                "label_vi": act.get("title_vi") if can_reveal else f"Tác động bí mật #{idx + 1}",
                "detail_vi": (
                    act.get("result_summary_vi")
                    if can_reveal
                    else "Đã thực thi tác động trên MiniStore sandbox (ẩn chi tiết)."
                ),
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
