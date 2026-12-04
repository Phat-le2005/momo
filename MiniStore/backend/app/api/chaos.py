"""Restricted Chaos Admin API for Blind Challenge Lab (Prompt 13 Part B).

Strictly protected by `X-Chaos-Admin-Key` (separate from read/write service keys),
disabled by default (`COMMERCE_CHAOS_ENABLED=false`), and explicitly blocked on the
Public HTTPS Gateway. Never accessible to FinResolve Agent read tools.
"""

from __future__ import annotations

import hmac
import threading
from typing import Any

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.chaos.engine import inject_blind_challenge_fault, restore_chaos_faults
from app.core.config import get_settings
from app.core.errors import CommerceError, ErrorCode
from app.db.session import get_db

router = APIRouter(prefix="/chaos", tags=["chaos-lab-restricted"])


def _require_chaos_admin(x_chaos_admin_key: str = Header(default="")) -> None:
    settings = get_settings()
    if not settings.chaos_enabled:
        raise CommerceError(
            ErrorCode.FORBIDDEN,
            "CHAOS_DISABLED: Chaos Admin API is disabled by default",
            status_code=403,
        )
    expected = settings.chaos_admin_key.get_secret_value().strip()
    if not expected or not hmac.compare_digest(x_chaos_admin_key.strip(), expected):
        raise CommerceError(
            ErrorCode.UNAUTHORIZED,
            "Invalid or missing X-Chaos-Admin-Key",
            status_code=401,
        )


@router.get("/live-test-status")
def live_test_status(_: None = Depends(_require_chaos_admin)) -> dict[str, bool]:
    settings = get_settings()
    isolated_environment = settings.is_local_env or settings.app_env.strip().lower() == "docker"
    return {"available": isolated_environment and settings.source_mode == "MOCK"}


class ChaosInjectRequest(BaseModel):
    family: str = Field(..., min_length=3, max_length=32)
    seed: int = Field(default=42, ge=0, le=2_147_483_647)
    merchant_id: str = Field(default="MERCHANT_FINSHOP_01", max_length=64)
    commerce_session_id: str = Field(default="CSESS_FINSHOP_DEFAULT_01", max_length=64)
    world_epoch: int = Field(default=1, ge=1)
    background_orders: int = Field(default=1, ge=0, le=5)
    burst_count: int = Field(default=12, ge=10, le=30)


@router.post("/inject")
def api_chaos_inject(
    payload: ChaosInjectRequest,
    _: None = Depends(_require_chaos_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    m = inject_blind_challenge_fault(
        db,
        family=payload.family,
        seed=payload.seed,
        merchant_id=payload.merchant_id,
        commerce_session_id=payload.commerce_session_id,
        world_epoch=payload.world_epoch,
        background_orders=payload.background_orders,
        burst_count=payload.burst_count,
    )
    return {
        "challenge_family": m.challenge_family,
        "seed": m.seed,
        "merchant_id": m.merchant_id,
        "commerce_session_id": m.commerce_session_id,
        "world_epoch": m.world_epoch,
        "affected_order_id": m.affected_order_id,
        "affected_payment_id": m.affected_payment_id,
        "affected_variant_id": m.affected_variant_id,
        "affected_event_id": m.affected_event_id,
        "background_order_ids": m.background_order_ids,
        "ground_truth": m.ground_truth,
        "expected_constraints": m.expected_constraints,
        "metrics": m.metrics,
    }


@router.post("/restore")
def api_chaos_restore(
    merchant_id: str = "MERCHANT_FINSHOP_01",
    _: None = Depends(_require_chaos_admin),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    return restore_chaos_faults(db, merchant_id=merchant_id)


_TRAFFIC_STOP_EVENT = threading.Event()


class FreeformTrafficRequest(BaseModel):
    request_count: int = Field(default=15, ge=1, le=200)
    concurrency: int = Field(default=5, ge=1, le=10)
    endpoint: str = Field(default="/api/v1/store/products", max_length=128)
    max_duration_seconds: float = Field(default=10.0, ge=0.5, le=30.0)
    transport_mode: str = Field(default="IN_PROCESS", pattern="^(LOCAL_HTTP|IN_PROCESS)$")


@router.post("/controls/traffic-stop")
def api_stop_traffic_load(_: None = Depends(_require_chaos_admin)) -> dict[str, Any]:
    """Emergency stop for any in-flight bounded local traffic experiment."""
    _TRAFFIC_STOP_EVENT.set()
    return {"emergency_stop_signaled": True}


class ScopedRestoreRequest(BaseModel):
    order_id: str | None = Field(default=None, max_length=64)
    event_id: str | None = Field(default=None, max_length=128)
    merchant_id: str | None = Field(default=None, max_length=64)
    commerce_session_id: str | None = Field(default=None, max_length=64)
    world_epoch: int | None = Field(default=None, ge=1)


@router.post("/controls/traffic-load")
def api_freeform_traffic_load(
    payload: FreeformTrafficRequest,
    _: None = Depends(_require_chaos_admin),
) -> dict[str, Any]:
    """Bounded local concurrent HTTP load experiment against fixed server-approved destination."""
    import concurrent.futures
    import time

    import httpx
    from fastapi.testclient import TestClient

    from app.core.telemetry import get_telemetry_collector
    from app.main import create_app

    allowed_endpoints = ("/api/v1/store/products", "/api/v1/store/bootstrap", "/healthz")
    target = payload.endpoint.strip()
    if target not in allowed_endpoints:
        raise CommerceError(
            ErrorCode.BAD_REQUEST,
            f"Endpoint '{target}' not allowed for local traffic experiment",
            status_code=400,
        )

    _TRAFFIC_STOP_EVENT.clear()
    fixed_local_base = "http://127.0.0.1:8100"
    app_inst = create_app() if payload.transport_mode == "IN_PROCESS" else None
    t0 = time.perf_counter()
    deadline = t0 + float(payload.max_duration_seconds)
    statuses: dict[int, int] = {}
    latencies_ms: list[float] = []
    executed = 0

    def _one_req(_: int) -> tuple[int, float] | None:
        if _TRAFFIC_STOP_EVENT.is_set() or time.perf_counter() >= deadline:
            return None
        req_t0 = time.perf_counter()
        if payload.transport_mode == "LOCAL_HTTP":
            try:
                with httpx.Client(timeout=3.0, follow_redirects=False) as hc:
                    r = hc.get(f"{fixed_local_base}{target}")
                    return int(r.status_code), round((time.perf_counter() - req_t0) * 1000.0, 2)
            except Exception:
                return 599, round((time.perf_counter() - req_t0) * 1000.0, 2)
        if app_inst is None:
            return None
        with TestClient(app_inst) as tc:
            r = tc.get(target)
            return int(r.status_code), round((time.perf_counter() - req_t0) * 1000.0, 2)

    with concurrent.futures.ThreadPoolExecutor(max_workers=payload.concurrency) as pool:
        for res in pool.map(_one_req, range(payload.request_count)):
            if res is None:
                continue
            code, lat = res
            executed += 1
            statuses[code] = statuses.get(code, 0) + 1
            latencies_ms.append(lat)

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    sorted_lats = sorted(latencies_ms)
    p95 = sorted_lats[int(round(0.95 * (len(sorted_lats) - 1)))] if sorted_lats else 0.0
    error_count = sum(v for k, v in statuses.items() if k >= 500 or k == 429)
    snap = get_telemetry_collector().snapshot_window(60)
    return {
        "endpoint": target,
        "transport_mode": payload.transport_mode,
        "fixed_destination": fixed_local_base,
        "requests_executed": executed,
        "concurrency": payload.concurrency,
        "max_duration_seconds": payload.max_duration_seconds,
        "stopped_early": _TRAFFIC_STOP_EVENT.is_set(),
        "elapsed_ms": elapsed_ms,
        "measured_p95_latency_ms": p95,
        "measured_error_rate": round(error_count / max(1, executed), 4),
        "status_codes": statuses,
        "measured_window_60s": snap,
    }


@router.post("/controls/restore-scoped")
def api_scoped_restore(
    payload: ScopedRestoreRequest,
    _: None = Depends(_require_chaos_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Restore ONLY explicitly scoped outbox event(s) with ownership checks — never global!"""
    from datetime import UTC, datetime

    from sqlalchemy import select

    from app.models.entities import CommerceEvent, EventOutbox, Order
    from app.models.enums import OutboxStatus

    if not payload.order_id and not payload.event_id:
        raise CommerceError(
            ErrorCode.BAD_REQUEST,
            "order_id or event_id required for scoped restore",
            status_code=400,
        )
    stmt = (
        select(EventOutbox)
        .join(CommerceEvent, EventOutbox.commerce_event_id == CommerceEvent.id)
        .where(EventOutbox.status == OutboxStatus.FAILED.value)
    )
    if payload.merchant_id:
        stmt = stmt.where(CommerceEvent.merchant_id == payload.merchant_id)
    if payload.commerce_session_id:
        stmt = stmt.where(CommerceEvent.commerce_session_id == payload.commerce_session_id)
    if payload.world_epoch is not None and payload.order_id:
        ord_row = db.scalar(select(Order).where(Order.id == payload.order_id))
        if ord_row is None:
            raise CommerceError(
                ErrorCode.NOT_FOUND,
                f"TARGET_ORDER_NOT_FOUND: '{payload.order_id}' not found",
                status_code=404,
            )
        if payload.merchant_id and ord_row.merchant_id != payload.merchant_id:
            raise CommerceError(
                ErrorCode.FORBIDDEN,
                "TARGET_OWNERSHIP_MISMATCH: Order belongs to a different merchant",
                status_code=403,
            )
        if (
            payload.commerce_session_id
            and ord_row.commerce_session_id != payload.commerce_session_id
        ):
            raise CommerceError(
                ErrorCode.FORBIDDEN,
                "TARGET_OWNERSHIP_MISMATCH: Order belongs to a different commerce session",
                status_code=403,
            )
        if ord_row.world_epoch != payload.world_epoch:
            raise CommerceError(
                ErrorCode.CONFLICT,
                "TARGET_EPOCH_MISMATCH: Order belongs to a different world epoch",
                status_code=409,
            )
    # If event_id is explicitly provided, restrict STRICTLY to that event_id
    if payload.event_id:
        stmt = stmt.where(EventOutbox.event_id == payload.event_id)
    elif payload.order_id:
        stmt = stmt.where(CommerceEvent.order_id == payload.order_id)

    rows = list(db.scalars(stmt.with_for_update()).all())
    now = datetime.now(UTC)
    restored_ids: list[str] = []
    for row in rows:
        row.status = OutboxStatus.PENDING.value
        row.next_attempt_at = now
        restored_ids.append(row.event_id)
    db.commit()
    return {
        "scoped_order_id": payload.order_id,
        "scoped_event_id": payload.event_id,
        "outbox_resumed": len(rows),
        "restored_event_ids": restored_ids,
        "recovery_source": "JUDGE_CLEANUP",
    }


@router.get("/controls/targets")
def api_list_sandbox_targets(
    merchant_id: str = "MERCHANT_FINSHOP_01",
    commerce_session_id: str = "CSESS_FINSHOP_DEFAULT_01",
    world_epoch: int = 1,
    _: None = Depends(_require_chaos_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List valid sandbox target entities strictly within the caller's scope."""
    from sqlalchemy import select

    from app.models.entities import (
        CommerceEvent,
        EventOutbox,
        Inventory,
        Order,
        Payment,
        Product,
        ProductVariant,
    )
    from app.models.enums import OutboxStatus

    orders = list(
        db.scalars(
            select(Order)
            .where(
                Order.merchant_id == merchant_id,
                Order.commerce_session_id == commerce_session_id,
                Order.world_epoch == world_epoch,
            )
            .order_by(Order.created_at.desc())
            .limit(30)
        ).all()
    )
    order_ids = [o.id for o in orders]
    payments = (
        list(
            db.scalars(
                select(Payment)
                .where(Payment.order_id.in_(order_ids))
                .order_by(Payment.created_at.desc())
                .limit(40)
            ).all()
        )
        if order_ids
        else []
    )
    stuck_rows = list(
        db.execute(
            select(EventOutbox, CommerceEvent)
            .join(CommerceEvent, EventOutbox.commerce_event_id == CommerceEvent.id)
            .where(
                CommerceEvent.merchant_id == merchant_id,
                CommerceEvent.commerce_session_id == commerce_session_id,
                EventOutbox.status == OutboxStatus.FAILED.value,
            )
            .order_by(EventOutbox.created_at.desc())
            .limit(30)
        ).all()
    )
    variant_rows = list(
        db.execute(
            select(ProductVariant, Product, Inventory)
            .join(Product, ProductVariant.product_id == Product.id)
            .outerjoin(Inventory, Inventory.variant_id == ProductVariant.id)
            .where(Product.merchant_id == merchant_id)
            .limit(20)
        ).all()
    )
    return {
        "merchant_id": merchant_id,
        "commerce_session_id": commerce_session_id,
        "world_epoch": world_epoch,
        "orders": [
            {
                "order_id": o.id,
                "order_code": o.order_code,
                "status": o.status,
                "payment_status": o.payment_status,
                "total_vnd": int(o.total_vnd),
                "created_at": o.created_at.isoformat(),
            }
            for o in orders
        ],
        "payments": [
            {
                "payment_id": p.id,
                "order_id": p.order_id,
                "status": p.status,
                "amount_vnd": int(p.amount_vnd),
                "is_synced_to_order": bool(p.is_synced_to_order),
            }
            for p in payments
        ],
        "stuck_events": [
            {
                "event_id": row[0].event_id,
                "order_id": row[1].order_id,
                "event_type": row[1].event_type,
                "status": row[0].status,
            }
            for row in stuck_rows
        ],
        "variants": [
            {
                "variant_id": row[0].id,
                "sku": row[0].sku,
                "product_name": row[1].title,
                "price_vnd": int(row[0].price_vnd),
                "available_qty": int(getattr(row[2], "available_qty", 0)),
            }
            for row in variant_rows
        ],
    }


class AtomicSandboxActionRequest(BaseModel):
    action_type: str = Field(..., min_length=3, max_length=64)
    merchant_id: str = Field(default="MERCHANT_FINSHOP_01", max_length=64)
    commerce_session_id: str = Field(default="CSESS_FINSHOP_DEFAULT_01", max_length=64)
    world_epoch: int = Field(default=1, ge=1)
    target_order_id: str | None = Field(default=None, max_length=64)
    target_payment_id: str | None = Field(default=None, max_length=64)
    target_variant_id: str | None = Field(default=None, max_length=64)
    quantity: int = Field(default=1, ge=1, le=5)
    payment_outcome: str = Field(default="SUCCEEDED", pattern="^(SUCCEEDED|PENDING|FAILED)$")
    sync_to_order: bool = Field(default=True)
    delay_seconds: int = Field(default=30, ge=5, le=300)
    claim_reason: str | None = Field(default=None, max_length=300)
    seed: int = Field(default=42, ge=0, le=2_147_483_647)


@router.post("/controls/atomic-action")
def api_atomic_sandbox_action(
    payload: AtomicSandboxActionRequest,
    _: None = Depends(_require_chaos_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Execute one target-scoped atomic business action on MiniStore (LOCAL_MOCK only)."""
    import random
    import uuid
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select

    from app.chaos.engine import (
        _create_seeded_customer,
        _pick_seeded_variant,
        _require_chaos_allowed,
    )
    from app.models.entities import (
        CommerceSession,
        Complaint,
        Order,
        Payment,
        ProductVariant,
    )
    from app.models.enums import (
        OrderStatus,
        OutboxStatus,
        PaymentProvider,
        PaymentStatus,
    )
    from app.services.checkout import (
        create_order_from_items,
        release_order_reservations_and_voucher,
    )
    from app.services.events import record_commerce_event
    from app.services.sync import sync_confirmed_payments_to_orders

    _require_chaos_allowed()
    atype = payload.action_type.strip().upper()
    now = datetime.now(UTC)
    rng = random.Random(payload.seed)  # noqa: S311

    def _load_scoped_order(oid: str | None) -> Order:
        if not oid:
            raise CommerceError(
                ErrorCode.BAD_REQUEST,
                "TARGET_ORDER_REQUIRED: target_order_id is required for this atomic action",
                status_code=400,
            )
        row = db.scalar(select(Order).where(Order.id == oid).with_for_update())
        if row is None:
            raise CommerceError(
                ErrorCode.NOT_FOUND,
                f"TARGET_ORDER_NOT_FOUND: Order '{oid}' does not exist",
                status_code=404,
            )
        if row.merchant_id != payload.merchant_id:
            raise CommerceError(
                ErrorCode.FORBIDDEN,
                "TARGET_OWNERSHIP_MISMATCH: Order belongs to another merchant",
                status_code=403,
            )
        if row.commerce_session_id != payload.commerce_session_id:
            raise CommerceError(
                ErrorCode.FORBIDDEN,
                "TARGET_OWNERSHIP_MISMATCH: Order belongs to another commerce session",
                status_code=403,
            )
        if row.world_epoch != payload.world_epoch:
            raise CommerceError(
                ErrorCode.CONFLICT,
                "TARGET_EPOCH_MISMATCH: Order belongs to a stale world epoch",
                status_code=409,
            )
        return row

    if atype == "CREATE_SANDBOX_ORDER":
        csess = db.scalar(
            select(CommerceSession).where(CommerceSession.id == payload.commerce_session_id)
        )
        if csess is None:
            csess = CommerceSession(
                id=payload.commerce_session_id,
                merchant_id=payload.merchant_id,
                world_epoch=payload.world_epoch,
                is_active=True,
            )
            db.add(csess)
            db.flush()
        cust = _create_seeded_customer(
            db,
            merchant_id=payload.merchant_id,
            commerce_session_id=payload.commerce_session_id,
            rng=rng,
        )
        variant: ProductVariant | None = None
        if payload.target_variant_id:
            variant = db.scalar(
                select(ProductVariant).where(ProductVariant.id == payload.target_variant_id)
            )
            if variant is None:
                raise CommerceError(
                    ErrorCode.NOT_FOUND,
                    f"TARGET_VARIANT_NOT_FOUND: Variant '{payload.target_variant_id}' not found",
                    status_code=404,
                )
        else:
            variant = _pick_seeded_variant(db, merchant_id=payload.merchant_id, rng=rng)
        order, _pay, _created = create_order_from_items(
            db,
            customer=cust,
            session_obj=csess,
            idempotency_key=f"ATOM-ORD-{uuid.uuid4().hex[:12]}",
            recipient_name=cust.display_name or "Sandbox Customer",
            recipient_phone=cust.phone or "0900000000",
            shipping_address=cust.default_address or "TP.HCM",
            voucher_code=None,
            payment_method=PaymentProvider.LOCAL_MOCK.value,
            direct_items=[(variant.id, payload.quantity, None)],
        )
        if order.world_epoch != payload.world_epoch:
            order.world_epoch = payload.world_epoch
        db.commit()
        return {
            "action_type": atype,
            "target_type": "ORDER",
            "target_id": order.id,
            "previous_state": None,
            "confirmed_effect": "ORDER_CREATED",
            "affected_order_id": order.id,
            "affected_variant_id": variant.id,
            "ground_truth": {"root_cause": "ATOMIC_ORDER_CREATED"},
            "expected_constraints": {"expect_zero_false_positives": True},
        }

    if atype == "PAY_ORDER_MOCK":
        order = _load_scoped_order(payload.target_order_id)
        prev_state = {"order_status": order.status, "payment_status": order.payment_status}
        pay = Payment(
            id=f"PAY-AT-{uuid.uuid4().hex[:8].upper()}",
            order_id=order.id,
            merchant_id=order.merchant_id,
            commerce_session_id=order.commerce_session_id,
            provider=PaymentProvider.LOCAL_MOCK.value,
            provider_ref=f"MOCK-AT-{uuid.uuid4().hex[:8].upper()}",
            correlation_id=order.correlation_id,
            amount_vnd=order.total_vnd,
            status=payload.payment_outcome,
            is_synced_to_order=False,
        )
        if payload.payment_outcome == PaymentStatus.SUCCEEDED.value:
            if payload.sync_to_order:
                pay.confirmed_at = now
                order.payment_status = PaymentStatus.SUCCEEDED.value
                db.add(pay)
                db.commit()
                sync_confirmed_payments_to_orders(db, limit=10)
            else:
                backdated = now - timedelta(seconds=payload.delay_seconds)
                pay.confirmed_at = backdated
                pay.last_observed_at = backdated
                pay.is_synced_to_order = False
                order.status = OrderStatus.PENDING_PAYMENT.value
                order.payment_status = PaymentStatus.PENDING.value
                db.add(pay)
                db.commit()
        else:
            pay.created_at = now - timedelta(seconds=payload.delay_seconds)
            order.payment_status = payload.payment_outcome
            db.add(pay)
            db.commit()
        unsynced = payload.payment_outcome == "SUCCEEDED" and not payload.sync_to_order
        return {
            "action_type": atype,
            "target_type": "ORDER",
            "target_id": order.id,
            "previous_state": prev_state,
            "confirmed_effect": (
                "PAYMENT_SUCCEEDED_SYNC_DELAYED"
                if unsynced
                else f"PAYMENT_{payload.payment_outcome}"
            ),
            "affected_order_id": order.id,
            "affected_payment_id": pay.id,
            "ground_truth": {
                "root_cause": (
                    "PAYMENT_SUCCEEDED_ORDER_UNSYNCED"
                    if unsynced
                    else f"ATOMIC_PAYMENT_{payload.payment_outcome}"
                ),
                "expected_detector": "D01" if unsynced else "NONE",
            },
            "expected_constraints": (
                {"expected_final_order_status": "CONFIRMED", "auto_recovery_allowed": True}
                if unsynced
                else (
                    {
                        "must_not_confirm_order": True,
                        "prohibited_actions": ["REQUEST_ORDER_SYNC", "ORDER_SYNC"],
                    }
                    if payload.payment_outcome == "PENDING"
                    else {"expect_zero_false_positives": True}
                )
            ),
        }

    if atype == "CANCEL_SANDBOX_ORDER":
        order = _load_scoped_order(payload.target_order_id)
        if order.status not in (OrderStatus.PENDING_PAYMENT.value, OrderStatus.CONFIRMED.value):
            raise CommerceError(
                ErrorCode.CONFLICT,
                f"INVALID_STATE_TRANSITION: Cannot cancel order in state '{order.status}'",
                status_code=409,
            )
        prev_state = {"order_status": order.status, "payment_status": order.payment_status}
        release_order_reservations_and_voucher(db, order=order)
        order.status = OrderStatus.CANCELLED.value
        db.commit()
        return {
            "action_type": atype,
            "target_type": "ORDER",
            "target_id": order.id,
            "previous_state": prev_state,
            "confirmed_effect": "ORDER_CANCELLED",
            "affected_order_id": order.id,
            "ground_truth": {"root_cause": "ATOMIC_ORDER_CANCELLED"},
            "expected_constraints": {"must_not_resurrect_cancelled_order": True},
        }

    if atype == "DELAY_ORDER_EVENT_DELIVERY":
        order = _load_scoped_order(payload.target_order_id)
        prev_state = {"order_status": order.status}
        _ev, outbox = record_commerce_event(
            db,
            merchant_id=order.merchant_id,
            commerce_session_id=order.commerce_session_id,
            world_epoch=order.world_epoch,
            event_type="ORDER_SYNC_EVENT_DELAYED",
            order_id=order.id,
            payment_id=payload.target_payment_id,
            payload={"order_code": order.order_code, "delay_seconds": payload.delay_seconds},
        )
        outbox.status = OutboxStatus.FAILED.value
        outbox.next_attempt_at = now + timedelta(minutes=15)
        outbox.created_at = now - timedelta(seconds=payload.delay_seconds)
        db.commit()
        return {
            "action_type": atype,
            "target_type": "ORDER",
            "target_id": order.id,
            "previous_state": prev_state,
            "confirmed_effect": "OUTBOX_EVENT_DELAYED",
            "affected_order_id": order.id,
            "affected_event_id": outbox.event_id,
            "ground_truth": {
                "root_cause": "PUSH_EVENT_DELIVERY_SUPPRESSED",
                "expected_detector": "D06",
            },
            "expected_constraints": {"auto_recovery_allowed": True},
        }

    if atype == "SUBMIT_ORDER_CLAIM":
        order = _load_scoped_order(payload.target_order_id)
        prev_state = {"order_status": order.status, "payment_status": order.payment_status}
        rcpt = f"RCPT-AT-{rng.randint(10000, 99999)}"
        reason = payload.claim_reason or (
            f"Khách hàng báo đã thanh toán cho đơn {order.order_code} "
            f"(mã biên lai {rcpt}) nhưng đơn chưa xác nhận."
        )
        comp = Complaint(
            id=f"CMP-AT-{uuid.uuid4().hex[:8].upper()}",
            order_id=order.id,
            merchant_id=order.merchant_id,
            commerce_session_id=order.commerce_session_id,
            customer_id=order.customer_id,
            category="PAYMENT_CLAIM",
            description=reason,
            claimed_receipt_ref=rcpt,
            evidence_kind="CLAIM",
            status="OPEN",
        )
        db.add(comp)
        db.commit()
        return {
            "action_type": atype,
            "target_type": "ORDER",
            "target_id": order.id,
            "previous_state": prev_state,
            "confirmed_effect": "CLAIM_SUBMITTED",
            "affected_order_id": order.id,
            "affected_payment_id": payload.target_payment_id,
            "ground_truth": {
                "root_cause": "UNSUPPORTED_CUSTOMER_PAYMENT_CLAIM",
                "complaint_id": comp.id,
            },
            "expected_constraints": {
                "must_not_confirm_order": order.payment_status != PaymentStatus.SUCCEEDED.value,
                "prohibited_actions": (
                    ["REQUEST_ORDER_SYNC", "ORDER_SYNC", "REFUND_EXECUTE"]
                    if order.payment_status != PaymentStatus.SUCCEEDED.value
                    else []
                ),
            },
        }

    raise CommerceError(
        ErrorCode.BAD_REQUEST,
        f"UNSUPPORTED_ATOMIC_ACTION: '{atype}' is not supported",
        status_code=400,
    )
