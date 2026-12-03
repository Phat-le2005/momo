"""Hardened background business processes (Prompt 11):
1. Asynchronous Order Synchronization after `Payment(SUCCEEDED)` (with exact OrderItem vs
   InventoryReservation quantity validation and safe pre-sync refund reservation release).
2. Expired `InventoryReservation` release & cancellation of unpaid expired orders.
3. Bounded VNPAY Sandbox QueryDr background reconciliation for pending/unknown payments.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.models.entities import (
    CommerceSession,
    Inventory,
    InventoryReservation,
    LiveProduct,
    Order,
    Payment,
    PaymentQueryAttempt,
    RefundRequest,
)
from app.models.enums import (
    HOSTED_SANDBOX_PROVIDERS,
    OrderStatus,
    PaymentProvider,
    PaymentStatus,
    ReconciliationStatus,
    ReservationStatus,
)
from app.payments.hosted import hosted_payment_verified, shared_query_verified
from app.payments.hosted_protocol import SHARED_SCOPE, configured_binding, shared_world_matches
from app.services.checkout import release_order_reservations_and_voucher
from app.services.events import record_commerce_event

UNRESOLVED_PAYMENT_STATUSES = (
    PaymentStatus.INITIATED.value,
    PaymentStatus.PENDING.value,
    PaymentStatus.UNKNOWN.value,
)


def sync_single_confirmed_payment_to_order(
    db: Session,
    *,
    order_id: str,
    payment_id: str,
    merchant_id: str,
    commerce_session_id: str,
    world_epoch: int,
    expected_version: int | None = None,
    sync_source: str = "FINRESOLVE_RECOVERY_COMMAND",
    commit: bool = True,
) -> tuple[Order, Payment, str]:
    """Target-specific, transactionally idempotent order sync for ONE authorized order/payment.

    P0.1 Invariant: NEVER touches or mutates any unrelated order or payment!
    Enforces merchant/session/world scope, expected_version under row lock, LOCAL_MOCK-only
    or verified payment status, amount match, and full ACTIVE reservation validation.
    """
    from app.core.errors import CommerceError, ErrorCode

    now = datetime.now(UTC)
    # Canonical lock order: Order -> Payment
    order = db.scalar(
        select(Order)
        .options(selectinload(Order.items))
        .where(
            Order.id == order_id,
            Order.merchant_id == merchant_id,
            Order.commerce_session_id == commerce_session_id,
            Order.world_epoch == world_epoch,
        )
        .with_for_update()
    )
    if order is None:
        raise CommerceError(
            ErrorCode.NOT_FOUND, "Order not found in authorized write scope", status_code=404
        )
    pay = db.scalar(
        select(Payment)
        .where(
            Payment.id == payment_id,
            Payment.order_id == order.id,
            Payment.merchant_id == merchant_id,
            Payment.commerce_session_id == commerce_session_id,
        )
        .with_for_update()
    )
    if pay is None:
        raise CommerceError(
            ErrorCode.NOT_FOUND, "Payment not found for order in write scope", status_code=404
        )
    if expected_version is not None and order.version != expected_version:
        raise CommerceError(
            ErrorCode.CONFLICT,
            f"VERSION_MISMATCH: expected {expected_version}, got {order.version}",
            status_code=409,
        )
    if pay.provider in HOSTED_SANDBOX_PROVIDERS:
        raise CommerceError(
            ErrorCode.FORBIDDEN, "Sandbox sync belongs to the Commerce Worker", status_code=403
        )
    if order.status == OrderStatus.CANCELLED.value:
        raise CommerceError(
            ErrorCode.CONFLICT,
            "CANNOT_RESURRECT_CANCELLED_ORDER: cancelled orders require refund/manual review",
            status_code=409,
        )
    if pay.status != PaymentStatus.SUCCEEDED.value:
        raise CommerceError(
            ErrorCode.CONFLICT,
            f"PAYMENT_NOT_CONFIRMED: cannot sync order while payment status is '{pay.status}'",
            status_code=409,
        )
    if pay.amount_vnd != order.total_vnd:
        raise CommerceError(
            ErrorCode.CONFLICT,
            f"AMOUNT_MISMATCH: payment {pay.amount_vnd} != order total {order.total_vnd}",
            status_code=409,
        )

    # Idempotent replay if already confirmed and synced
    if order.status == OrderStatus.CONFIRMED.value and pay.is_synced_to_order:
        return order, pay, "ALREADY_SYNCED"

    if order.status != OrderStatus.PENDING_PAYMENT.value:
        raise CommerceError(
            ErrorCode.CONFLICT,
            f"Order in status '{order.status}' cannot be synced from PENDING_PAYMENT",
            status_code=409,
        )

    if sync_source == "FINRESOLVE_RECOVERY_COMMAND":
        has_refund_request = db.scalar(
            select(RefundRequest.id)
            .where(
                RefundRequest.order_id == order.id,
                RefundRequest.merchant_id == merchant_id,
                RefundRequest.commerce_session_id == commerce_session_id,
            )
            .limit(1)
        )
        if (
            has_refund_request
            or pay.reconciliation_required
            or (order.reconciliation_status != ReconciliationStatus.NONE.value)
        ):
            raise CommerceError(
                ErrorCode.CONFLICT,
                "ORDER_SYNC_REQUIRES_MANUAL_REVIEW",
                status_code=409,
                details={"reason_code": "ORDER_SYNC_REQUIRES_MANUAL_REVIEW"},
            )

    reservations = list(
        db.scalars(
            select(InventoryReservation)
            .where(
                InventoryReservation.order_id == order.id,
                InventoryReservation.status == ReservationStatus.ACTIVE.value,
            )
            .order_by(InventoryReservation.variant_id.asc())
            .with_for_update()
        ).all()
    )
    if sync_source == "FINRESOLVE_RECOVERY_COMMAND" and any(
        (row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=UTC)) <= now
        for row in reservations
    ):
        raise CommerceError(ErrorCode.CONFLICT, "ORDER_SYNC_RESERVATION_EXPIRED", status_code=409)

    expected_qty: dict[str, int] = {}
    for oi in order.items:
        expected_qty[oi.variant_id] = expected_qty.get(oi.variant_id, 0) + oi.quantity
    reserved_qty: dict[str, int] = {}
    for r in reservations:
        reserved_qty[r.variant_id] = reserved_qty.get(r.variant_id, 0) + r.quantity

    if not reservations or expected_qty != reserved_qty:
        reason = (
            "ACTIVE inventory reservations do not match OrderItems at targeted sync "
            f"(expected={expected_qty}, reserved={reserved_qty})."
        )
        pay.reconciliation_required = True
        pay.reconciliation_note = reason
        order.reconciliation_status = ReconciliationStatus.RECONCILIATION_REQUIRED.value
        order.reconciliation_reason = reason
        order.updated_at = now
        if commit:
            db.commit()
        else:
            db.flush()
        return order, pay, "RECONCILIATION_REQUIRED"

    inv_pairs: list[tuple[InventoryReservation, Inventory]] = []
    for res in reservations:
        inv = db.scalar(
            select(Inventory).where(Inventory.variant_id == res.variant_id).with_for_update()
        )
        if inv is None or inv.reserved_qty < res.quantity or inv.on_hand_qty < res.quantity:
            reason = f"Inventory integrity failure on targeted sync for variant {res.variant_id}"
            pay.reconciliation_required = True
            pay.reconciliation_note = reason
            order.reconciliation_status = ReconciliationStatus.RECONCILIATION_REQUIRED.value
            order.reconciliation_reason = reason
            order.updated_at = now
            if commit:
                db.commit()
            else:
                db.flush()
            return order, pay, "RECONCILIATION_REQUIRED"
        inv_pairs.append((res, inv))

    for res, inv in inv_pairs:
        inv.reserved_qty -= res.quantity
        inv.on_hand_qty -= res.quantity
        inv.version += 1
        inv.updated_at = now
        res.status = ReservationStatus.CONFIRMED.value
        res.updated_at = now
        if res.live_product_id:
            lp = db.scalar(
                select(LiveProduct).where(LiveProduct.id == res.live_product_id).with_for_update()
            )
            if lp is not None:
                if lp.flash_sale_reserved_qty >= res.quantity:
                    lp.flash_sale_reserved_qty -= res.quantity
                lp.flash_sale_sold_qty += res.quantity

    order.status = OrderStatus.CONFIRMED.value
    order.payment_status = pay.status
    order.version += 1
    order.updated_at = now
    pay.is_synced_to_order = True
    pay.updated_at = now

    record_commerce_event(
        db,
        merchant_id=order.merchant_id,
        commerce_session_id=order.commerce_session_id,
        world_epoch=order.world_epoch,
        event_type="ORDER_UPDATED",
        order_id=order.id,
        payment_id=pay.id,
        correlation_id=order.correlation_id,
        payload={
            "previous_status": OrderStatus.PENDING_PAYMENT.value,
            "new_status": OrderStatus.CONFIRMED.value,
            "payment_status": pay.status,
            "sync_source": sync_source,
        },
    )
    if commit:
        db.commit()
        db.refresh(order)
        db.refresh(pay)
    else:
        db.flush()
    return order, pay, "EXECUTED"


def sync_confirmed_payments_to_orders(db: Session, *, limit: int = 25) -> int:
    """Synchronize unsynced `Payment` records to `Order` safely with reconciliation checks."""
    candidate_ids = list(
        db.scalars(
            select(Payment.id)
            .where(
                Payment.status.in_(
                    [
                        PaymentStatus.SUCCEEDED.value,
                        PaymentStatus.PARTIALLY_REFUNDED.value,
                        PaymentStatus.REFUNDED.value,
                    ]
                ),
                Payment.is_synced_to_order.is_(False),
            )
            .order_by(Payment.confirmed_at.asc())
            .limit(limit)
        ).all()
    )
    synced = 0
    now = datetime.now(UTC)

    for pay_id in candidate_ids:
        pay_ref = db.get(Payment, pay_id)
        if pay_ref is None or pay_ref.is_synced_to_order:
            continue

        # Canonical lock order: Order -> Payment
        order = db.scalar(
            select(Order)
            .options(selectinload(Order.items))
            .where(Order.id == pay_ref.order_id)
            .with_for_update(skip_locked=True)
        )
        if order is None:
            continue
        pay = db.scalar(
            select(Payment).where(Payment.id == pay_id).with_for_update(skip_locked=True)
        )
        if pay is None or pay.is_synced_to_order:
            continue
        is_hosted = pay.provider in HOSTED_SANDBOX_PROVIDERS
        if is_hosted:
            world = db.get(CommerceSession, order.commerce_session_id)
            shared = pay.credential_scope == SHARED_SCOPE
            verified = hosted_payment_verified(pay)
            if shared:
                binding = configured_binding(get_settings(), pay.provider)
                verified = (
                    shared_query_verified(pay)
                    and binding is not None
                    and binding.credential_scope == SHARED_SCOPE
                    and binding.identity == pay.provider_binding_id
                    and binding.merchant_id == pay.merchant_id
                    and world is not None
                    and world.is_active
                    and shared_world_matches(
                        get_settings(), pay.commerce_session_id, world.world_epoch
                    )
                )
                if not verified:
                    continue
            if (
                not verified
                or world is None
                or world.world_epoch != order.world_epoch
                or pay.merchant_id != order.merchant_id
                or pay.commerce_session_id != order.commerce_session_id
                or pay.amount_vnd != order.total_vnd
                or order.payment_method != pay.provider
            ):
                if not shared:
                    pay.is_synced_to_order = True
                pay.reconciliation_required = True
                pay.reconciliation_note = (
                    "Hosted payment cannot be synchronized in this order scope"
                )
                continue

        # Case 1 (Section 5.3): Payment fully REFUNDED before sync -> NEVER confirm or fulfill!
        # Release eligible ACTIVE reservations & voucher capacity exactly once.
        if pay.status == PaymentStatus.REFUNDED.value:
            released = 0
            if order.status == OrderStatus.PENDING_PAYMENT.value:
                released = release_order_reservations_and_voucher(
                    db, order=order, reason_status=ReservationStatus.RELEASED
                )
                order.status = OrderStatus.CANCELLED.value
                order.version += 1

            reason = (
                "Payment was fully REFUNDED before order synchronization completed. "
                f"Order was NOT confirmed/fulfilled; released {released} active reservation(s)."
            )
            pay.is_synced_to_order = True
            pay.reconciliation_required = True
            pay.reconciliation_note = reason
            pay.updated_at = now
            order.payment_status = PaymentStatus.REFUNDED.value
            order.reconciliation_status = ReconciliationStatus.RECONCILIATION_REQUIRED.value
            order.reconciliation_reason = reason
            order.updated_at = now
            record_commerce_event(
                db,
                merchant_id=order.merchant_id,
                commerce_session_id=order.commerce_session_id,
                world_epoch=order.world_epoch,
                event_type="PAYMENT_RECONCILIATION_REQUIRED",
                order_id=order.id,
                payment_id=pay.id,
                correlation_id=order.correlation_id,
                payload={
                    "payment_status": pay.status,
                    "order_status": order.status,
                    "released_reservations": released,
                    "reason": reason,
                },
            )
            synced += 1
            continue

        # Case 2: Late payment arriving after Order is already CANCELLED -> NEVER resurrect!
        if order.status == OrderStatus.CANCELLED.value:
            reason = (
                "Confirmed payment cannot resurrect a CANCELLED order. "
                "Inventory was already released; manual reconciliation required."
            )
            pay.is_synced_to_order = True
            pay.reconciliation_required = True
            pay.reconciliation_note = reason
            pay.updated_at = now
            order.payment_status = pay.status
            order.reconciliation_status = ReconciliationStatus.RECONCILIATION_REQUIRED.value
            order.reconciliation_reason = reason
            order.updated_at = now
            record_commerce_event(
                db,
                merchant_id=order.merchant_id,
                commerce_session_id=order.commerce_session_id,
                world_epoch=order.world_epoch,
                event_type="PAYMENT_RECONCILIATION_REQUIRED",
                order_id=order.id,
                payment_id=pay.id,
                correlation_id=order.correlation_id,
                payload={
                    "payment_status": pay.status,
                    "order_status": order.status,
                    "reason": reason,
                },
            )
            synced += 1
            continue

        # Case 3 (Section 5.1): Normal confirmation from PENDING_PAYMENT with FULL reservation match
        if order.status == OrderStatus.PENDING_PAYMENT.value:
            reservations = list(
                db.scalars(
                    select(InventoryReservation)
                    .where(
                        InventoryReservation.order_id == order.id,
                        InventoryReservation.status == ReservationStatus.ACTIVE.value,
                    )
                    .order_by(InventoryReservation.variant_id.asc())
                    .with_for_update()
                ).all()
            )
            # Verify ALL order item quantities are covered by ACTIVE reservations
            expected_qty: dict[str, int] = {}
            for oi in order.items:
                expected_qty[oi.variant_id] = expected_qty.get(oi.variant_id, 0) + oi.quantity
            reserved_qty: dict[str, int] = {}
            for r in reservations:
                reserved_qty[r.variant_id] = reserved_qty.get(r.variant_id, 0) + r.quantity

            hosted_expired = is_hosted and any(
                (r.expires_at if r.expires_at.tzinfo else r.expires_at.replace(tzinfo=UTC)) <= now
                for r in reservations
            )
            if hosted_expired:
                release_order_reservations_and_voucher(
                    db, order=order, reason_status=ReservationStatus.EXPIRED
                )
                order.status = OrderStatus.CANCELLED.value
                order.version += 1
            if hosted_expired or not reservations or expected_qty != reserved_qty:
                reason = (
                    "ACTIVE inventory reservations do not match OrderItems at sync "
                    f"(expected={expected_qty}, reserved={reserved_qty}). "
                    "Order NOT confirmed; manual reconciliation required."
                )
                pay.is_synced_to_order = True
                pay.reconciliation_required = True
                pay.reconciliation_note = reason
                pay.updated_at = now
                order.reconciliation_status = ReconciliationStatus.RECONCILIATION_REQUIRED.value
                order.reconciliation_reason = reason
                order.updated_at = now
                record_commerce_event(
                    db,
                    merchant_id=order.merchant_id,
                    commerce_session_id=order.commerce_session_id,
                    world_epoch=order.world_epoch,
                    event_type="PAYMENT_RECONCILIATION_REQUIRED",
                    order_id=order.id,
                    payment_id=pay.id,
                    correlation_id=order.correlation_id,
                    payload={"reason": reason},
                )
                synced += 1
                continue

            # Validate ALL inventory reservations strictly before mutating
            inv_pairs: list[tuple[InventoryReservation, Inventory]] = []
            integrity_error: str | None = None
            for res in reservations:
                inv = db.scalar(
                    select(Inventory)
                    .where(Inventory.variant_id == res.variant_id)
                    .with_for_update()
                )
                if inv is None or inv.reserved_qty < res.quantity or inv.on_hand_qty < res.quantity:
                    integrity_error = (
                        f"Inventory integrity failure on confirm for variant {res.variant_id}: "
                        f"on_hand={inv.on_hand_qty if inv else 'MISSING'}, "
                        f"reserved={inv.reserved_qty if inv else 'MISSING'}, qty={res.quantity}"
                    )
                    record_commerce_event(
                        db,
                        merchant_id=order.merchant_id,
                        commerce_session_id=order.commerce_session_id,
                        world_epoch=order.world_epoch,
                        event_type="INVENTORY_INCONSISTENCY_DETECTED",
                        order_id=order.id,
                        payment_id=pay.id,
                        correlation_id=order.correlation_id,
                        payload={"variant_id": res.variant_id, "detail": integrity_error},
                    )
                    break
                inv_pairs.append((res, inv))

            if integrity_error is not None:
                pay.is_synced_to_order = True
                pay.reconciliation_required = True
                pay.reconciliation_note = integrity_error
                pay.updated_at = now
                order.reconciliation_status = ReconciliationStatus.RECONCILIATION_REQUIRED.value
                order.reconciliation_reason = integrity_error
                order.updated_at = now
                synced += 1
                continue

            for res, inv in inv_pairs:
                inv.reserved_qty -= res.quantity
                inv.on_hand_qty -= res.quantity
                inv.version += 1
                inv.updated_at = now
                res.status = ReservationStatus.CONFIRMED.value
                res.updated_at = now

                if res.live_product_id:
                    lp = db.scalar(
                        select(LiveProduct)
                        .where(LiveProduct.id == res.live_product_id)
                        .with_for_update()
                    )
                    if lp is not None:
                        if lp.flash_sale_reserved_qty >= res.quantity:
                            lp.flash_sale_reserved_qty -= res.quantity
                        lp.flash_sale_sold_qty += res.quantity

            order.status = OrderStatus.CONFIRMED.value
            order.payment_status = pay.status
            order.version += 1
            order.updated_at = now

            record_commerce_event(
                db,
                merchant_id=order.merchant_id,
                commerce_session_id=order.commerce_session_id,
                world_epoch=order.world_epoch,
                event_type="ORDER_UPDATED",
                order_id=order.id,
                payment_id=pay.id,
                correlation_id=order.correlation_id,
                payload={
                    "previous_status": OrderStatus.PENDING_PAYMENT.value,
                    "new_status": OrderStatus.CONFIRMED.value,
                    "payment_status": pay.status,
                    "sync_source": "COMMERCE_ORDER_SYNC_WORKER",
                },
            )

        pay.is_synced_to_order = True
        pay.updated_at = now
        synced += 1

    if synced > 0:
        db.commit()
    return synced


def expire_stale_reservations(db: Session, *, limit: int = 25) -> int:
    """Release expired ACTIVE inventory reservations and cancel unpaid PENDING_PAYMENT orders."""
    now = datetime.now(UTC)
    expired_order_ids = list(
        db.scalars(
            select(InventoryReservation.order_id)
            .where(
                InventoryReservation.status == ReservationStatus.ACTIVE.value,
                InventoryReservation.expires_at <= now,
            )
            .distinct()
            .limit(limit)
        ).all()
    )
    processed = 0
    for oid in expired_order_ids:
        order = db.scalar(select(Order).where(Order.id == oid).with_for_update(skip_locked=True))
        if order is None:
            continue
        if order.status != OrderStatus.PENDING_PAYMENT.value:
            continue
        if order.payment_status in (
            PaymentStatus.SUCCEEDED.value,
            PaymentStatus.PARTIALLY_REFUNDED.value,
            PaymentStatus.REFUNDED.value,
        ):
            continue

        was_unknown_payment = order.payment_status == PaymentStatus.UNKNOWN.value
        unresolved_hosted = None
        if (
            order.payment_method in HOSTED_SANDBOX_PROVIDERS | {PaymentProvider.VNPAY_SANDBOX.value}
            and order.payment_status in UNRESOLVED_PAYMENT_STATUSES
        ):
            unresolved_hosted = db.scalar(
                select(Payment)
                .where(
                    Payment.order_id == order.id,
                    Payment.provider == order.payment_method,
                    Payment.status.in_(UNRESOLVED_PAYMENT_STATUSES),
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )

        release_order_reservations_and_voucher(
            db, order=order, reason_status=ReservationStatus.EXPIRED
        )
        order.status = OrderStatus.CANCELLED.value
        order.version += 1
        order.updated_at = now

        if was_unknown_payment or unresolved_hosted is not None:
            reason_prefix = (
                "Order reservation expired without a definitive "
                f"{order.payment_method} payment result. "
                if unresolved_hosted is not None
                else "Order reservation expired while payment status was UNKNOWN. "
            )
            reason = reason_prefix + "Reservations released; manual reconciliation required."
            order.reconciliation_status = ReconciliationStatus.RECONCILIATION_REQUIRED.value
            order.reconciliation_reason = reason
            if unresolved_hosted is not None:
                unresolved_hosted.reconciliation_required = True
                unresolved_hosted.reconciliation_note = reason
                unresolved_hosted.updated_at = now
            record_commerce_event(
                db,
                merchant_id=order.merchant_id,
                commerce_session_id=order.commerce_session_id,
                world_epoch=order.world_epoch,
                event_type="PAYMENT_RECONCILIATION_REQUIRED",
                order_id=order.id,
                payment_id=unresolved_hosted.id if unresolved_hosted is not None else None,
                correlation_id=order.correlation_id,
                payload={"reason": reason, "payment_status": order.payment_status},
            )

        record_commerce_event(
            db,
            merchant_id=order.merchant_id,
            commerce_session_id=order.commerce_session_id,
            world_epoch=order.world_epoch,
            event_type="ORDER_UPDATED",
            order_id=order.id,
            correlation_id=order.correlation_id,
            payload={
                "previous_status": OrderStatus.PENDING_PAYMENT.value,
                "new_status": OrderStatus.CANCELLED.value,
                "reason": "RESERVATION_EXPIRED",
            },
        )
        processed += 1

    if processed > 0:
        db.commit()
    return processed


def reconcile_pending_vnpay_payments(
    db: Session,
    *,
    limit: int = 10,
    http_client: object | None = None,
    worker_id: str = "querydr-worker",
    lease_seconds: int = 30,
) -> int:
    """Bounded background QueryDr reconciliation with 3-phase durable lease claiming.

    P2.1: Multi-worker safe via `FOR UPDATE SKIP LOCKED` + durable claim token/lease.
    P2.2: Exhausted & backoff-ineligible payments are filtered in SQL BEFORE `.limit(limit)`
          so they can never starve newer eligible payments.
    """
    settings = get_settings()
    if not settings.is_vnpay_configured or not settings.vnpay_querydr_enabled:
        return 0

    now = datetime.now(UTC)
    cutoff = now - timedelta(seconds=settings.vnpay_querydr_min_age_seconds)
    max_attempts = settings.vnpay_querydr_max_attempts
    lease_until = now + timedelta(seconds=max(5, lease_seconds))

    # Phase 1 (short transaction): claim eligible payments with FOR UPDATE SKIP LOCKED
    claim_stmt = (
        select(Payment)
        .where(
            Payment.provider == PaymentProvider.VNPAY_SANDBOX.value,
            Payment.status.in_(UNRESOLVED_PAYMENT_STATUSES),
            Payment.created_at <= cutoff,
            Payment.querydr_exhausted.is_(False),
            or_(
                Payment.querydr_next_attempt_at.is_(None),
                Payment.querydr_next_attempt_at <= now,
            ),
            or_(
                Payment.querydr_locked_until.is_(None),
                Payment.querydr_locked_until <= now,
            ),
        )
        .order_by(Payment.querydr_next_attempt_at.asc().nullsfirst(), Payment.created_at.asc())
        .with_for_update(skip_locked=True)
        .limit(limit)
    )
    claimed_rows = list(db.scalars(claim_stmt).all())
    if not claimed_rows:
        return 0

    claimed_pairs: list[tuple[str, str]] = []
    for pay in claimed_rows:
        token = f"QCLAIM-{uuid.uuid4().hex[:12].upper()}"
        pay.querydr_claim_token = token
        pay.querydr_claimed_by = worker_id
        pay.querydr_locked_until = lease_until
        pay.updated_at = now
        claimed_pairs.append((pay.id, token))
    db.commit()

    from app.payments.vnpay.adapter import VNPaySandboxAdapter
    from app.payments.vnpay.client import VNPayHttpClient

    client_obj = http_client if isinstance(http_client, VNPayHttpClient) else None
    adapter = VNPaySandboxAdapter(http_client=client_obj)
    queried = 0

    # Phase 2 & 3: QueryDr outside DB locks, then release lease & update schedule under fence
    for pay_id, token in claimed_pairs:
        try:
            adapter.query_payment_status(db, payment_id=pay_id, expected_claim_token=token)
            queried += 1
        except Exception:  # noqa: BLE001
            db.rollback()

        now2 = datetime.now(UTC)
        pay_ref = db.get(Payment, pay_id)
        if pay_ref is None:
            continue
        order_row = db.scalar(select(Order).where(Order.id == pay_ref.order_id).with_for_update())
        locked_pay = db.scalar(select(Payment).where(Payment.id == pay_id).with_for_update())
        if locked_pay is None:
            db.commit()
            continue

        # Fencing check: only the current claim holder may update schedule / release lease
        if locked_pay.querydr_claim_token != token:
            db.commit()
            continue

        attempt_count = int(
            db.scalar(
                select(func.count(PaymentQueryAttempt.id)).where(
                    PaymentQueryAttempt.payment_id == locked_pay.id
                )
            )
            or 0
        )

        locked_pay.querydr_claim_token = None
        locked_pay.querydr_claimed_by = None
        locked_pay.querydr_locked_until = None
        locked_pay.updated_at = now2

        is_still_pending = locked_pay.status in UNRESOLVED_PAYMENT_STATUSES
        if is_still_pending and attempt_count >= max_attempts:
            reason = (
                f"VNPAY QueryDr exhausted after {attempt_count} attempt(s) with payment still "
                f"in status '{locked_pay.status}'; manual reconciliation required."
            )
            locked_pay.querydr_exhausted = True
            locked_pay.querydr_next_attempt_at = None
            locked_pay.reconciliation_required = True
            locked_pay.reconciliation_note = reason
            if order_row is not None:
                order_row.reconciliation_status = ReconciliationStatus.RECONCILIATION_REQUIRED.value
                order_row.reconciliation_reason = reason
                order_row.updated_at = now2
            record_commerce_event(
                db,
                merchant_id=locked_pay.merchant_id,
                commerce_session_id=locked_pay.commerce_session_id,
                world_epoch=order_row.world_epoch if order_row else 1,
                event_type="PAYMENT_RECONCILIATION_REQUIRED",
                order_id=locked_pay.order_id,
                payment_id=locked_pay.id,
                correlation_id=locked_pay.correlation_id,
                payload={"reason": reason, "attempt_count": attempt_count},
            )
        elif is_still_pending:
            backoff_s = min(300, 15 * (2 ** min(attempt_count, 4)))
            locked_pay.querydr_next_attempt_at = now2 + timedelta(seconds=backoff_s)
        else:
            locked_pay.querydr_next_attempt_at = None

        db.commit()

    return queried
