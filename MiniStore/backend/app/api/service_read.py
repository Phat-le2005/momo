"""Authenticated Scoped Service Read APIs for FinResolve Read Connectors (Prompt 10.1).

Protected strictly by `X-Commerce-Service-Key` (validated against `service_credentials` bound
to merchant_id & commerce_session_id) + `X-Merchant-Id` + `X-Commerce-Session-Id` + required
`X-World-Epoch`. Browser clients NEVER receive service credentials.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, or_, select, tuple_
from sqlalchemy.orm import Session, selectinload

from app.core.auth import ServicePrincipal, get_service_principal
from app.core.config import get_settings
from app.core.errors import CommerceError, ErrorCode
from app.db.session import get_db
from app.models.entities import (
    CommerceEvent,
    Complaint,
    EventOutbox,
    Inventory,
    InventoryReservation,
    LiveSession,
    MerchantAccount,
    Order,
    Payment,
    PaymentQueryAttempt,
    ProductVariant,
    RefundRequest,
    RefundTransaction,
    VoucherRedemption,
)
from app.models.enums import (
    HOSTED_SANDBOX_PROVIDERS,
    ObservationProvenance,
    OrderStatus,
    OutboxStatus,
    PaymentProvider,
    PaymentStatus,
    ReconciliationStatus,
)
from app.payments.adapter import build_payment_observation
from app.payments.hosted import (
    HostedSandboxAdapter,
    hosted_evidence,
    hosted_verified_sources,
    shared_query_verified,
)
from app.payments.hosted_protocol import SHARED_QUERY_SOURCE, SHARED_SCOPE

router = APIRouter(prefix="/service", tags=["service-read-connectors"])


@router.get("/payment-capabilities")
def service_payment_capabilities(
    principal: ServicePrincipal = Depends(get_service_principal),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Read local configuration and accepted Sandbox evidence in the caller's scope."""
    settings = get_settings()
    provider = PaymentProvider.VNPAY_SANDBOX.value
    provenance = ObservationProvenance.VNPAY_SANDBOX.value
    scoped_payment = (
        Payment.merchant_id == principal.merchant_id,
        Payment.commerce_session_id == principal.commerce_session_id,
        Order.merchant_id == principal.merchant_id,
        Order.commerce_session_id == principal.commerce_session_id,
        Order.world_epoch == principal.world_epoch,
        Payment.provider == provider,
        Payment.provider_environment == provenance,
    )
    sources: list[Literal["VNPAY_IPN", "VNPAY_QUERYDR"]] = []
    if db.scalar(
        select(Payment.id)
        .join(Order, Payment.order_id == Order.id)
        .where(
            *scoped_payment,
            Payment.signature_verified.is_(True),
            Payment.observation_source == "VNPAY_IPN",
        )
        .limit(1)
    ):
        sources.append("VNPAY_IPN")
    if db.scalar(
        select(PaymentQueryAttempt.id)
        .join(Payment, PaymentQueryAttempt.payment_id == Payment.id)
        .join(Order, Payment.order_id == Order.id)
        .where(
            *scoped_payment,
            PaymentQueryAttempt.order_id == Order.id,
            PaymentQueryAttempt.merchant_id == principal.merchant_id,
            PaymentQueryAttempt.provider == provider,
            PaymentQueryAttempt.observation_provenance == provenance,
            PaymentQueryAttempt.command == "querydr",
            PaymentQueryAttempt.http_status == 200,
            PaymentQueryAttempt.provider_response_code == "00",
            PaymentQueryAttempt.signature_verified.is_(True),
            PaymentQueryAttempt.mapped_payment_status.is_not(None),
            PaymentQueryAttempt.error_message.is_(None),
        )
        .limit(1)
    ):
        sources.append("VNPAY_QUERYDR")
    hosted = {}
    for name in sorted(HOSTED_SANDBOX_PROVIDERS):
        binding = HostedSandboxAdapter(name).binding
        if binding is not None and binding.merchant_id != principal.merchant_id:
            binding = None
        recent = db.scalars(
            select(Payment)
            .join(Order, Payment.order_id == Order.id)
            .where(
                Payment.provider == name,
                Payment.merchant_id == principal.merchant_id,
                Payment.commerce_session_id == principal.commerce_session_id,
                Order.world_epoch == principal.world_epoch,
                Payment.status == PaymentStatus.SUCCEEDED.value,
            )
            .order_by(Payment.confirmed_at.desc())
            .limit(100)
        ).all()
        hosted[name] = {
            "configured": binding is not None,
            "credential_scope": binding.credential_scope if binding else None,
            "demo_observation_sources": [SHARED_QUERY_SOURCE]
            if any(shared_query_verified(row) for row in recent)
            else [],
            "checkout_enabled": bool(binding and binding.checkout),
            "query_enabled": bool(binding and binding.query),
            "callback_enabled": bool(binding and binding.callback),
            "verified_sources": sorted(
                {source for row in recent for source in hosted_verified_sources(row)}
            ),
            "refund_enabled": False,
        }
    return {
        "vnpay_configured": settings.is_vnpay_configured,
        "vnpay_querydr_available": settings.is_vnpay_configured and settings.vnpay_querydr_enabled,
        "vnpay_evidence_sources": sources,
        "hosted_sandbox": hosted,
    }


@router.get("/operations-register")
def operations_register(
    days: Literal["1", "7", "30"] = "7",
    principal: ServicePrincipal = Depends(get_service_principal),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Minimal Stripe register for the authenticated commerce scope."""
    if not {"payments:read", "refunds:read", "metrics:read"} <= principal.allowed_scopes:
        raise CommerceError(ErrorCode.FORBIDDEN, "Insufficient service scope", status_code=403)
    since = datetime.now(UTC) - timedelta(days=int(days))
    scope = (
        Order.world_epoch == principal.world_epoch,
        Order.merchant_id == principal.merchant_id,
        Order.commerce_session_id == principal.commerce_session_id,
        Payment.merchant_id == principal.merchant_id,
        Payment.commerce_session_id == principal.commerce_session_id,
        Payment.provider == PaymentProvider.STRIPE_SANDBOX.value,
    )
    payments = (
        select(
            Payment.id,
            Payment.status,
            Payment.amount_vnd,
            Payment.refunded_amount_vnd,
            Order.reconciliation_status,
            Payment.created_at,
        )
        .join(Order, Payment.order_id == Order.id)
        .where(*scope, Payment.created_at >= since)
        .order_by(Payment.created_at.desc())
        .limit(50)
    )
    refunds = (
        select(
            RefundRequest.id,
            RefundRequest.status,
            RefundRequest.requested_amount_vnd,
            RefundRequest.created_at,
        )
        .join(Order, RefundRequest.order_id == Order.id)
        .join(Payment, RefundRequest.payment_id == Payment.id)
        .where(
            *scope,
            Payment.order_id == Order.id,
            RefundRequest.merchant_id == principal.merchant_id,
            RefundRequest.commerce_session_id == principal.commerce_session_id,
            RefundRequest.created_at >= since,
        )
        .order_by(RefundRequest.created_at.desc())
        .limit(50)
    )
    roles = (
        select(MerchantAccount.role, MerchantAccount.is_active, func.count().label("count"))
        .where(MerchantAccount.merchant_id == principal.merchant_id)
        .group_by(MerchantAccount.role, MerchantAccount.is_active)
    )
    return {
        name: [dict(r) for r in db.execute(query).mappings()]
        for name, query in (("payments", payments), ("refunds", refunds), ("roles", roles))
    }


@router.get("/orders")
def service_list_orders(
    status: str | None = Query(default=None, max_length=32),
    reconciliation_status: str | None = Query(default=None, max_length=32),
    after_id: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=50, ge=1, le=200),
    newest_first: bool = False,
    principal: ServicePrincipal = Depends(get_service_principal),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    from app.api.storefront import _to_order_response

    stmt = (
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.payments))
        .where(
            Order.merchant_id == principal.merchant_id,
            Order.commerce_session_id == principal.commerce_session_id,
            Order.world_epoch == principal.world_epoch,
        )
    )
    if status:
        stmt = stmt.where(Order.status == status.strip().upper())
    if reconciliation_status:
        stmt = stmt.where(Order.reconciliation_status == reconciliation_status.strip().upper())
    if after_id:
        anchor = db.scalar(
            select(Order).where(
                Order.id == after_id,
                Order.merchant_id == principal.merchant_id,
                Order.commerce_session_id == principal.commerce_session_id,
                Order.world_epoch == principal.world_epoch,
            )
        )
        if anchor is None:
            raise CommerceError(
                ErrorCode.BAD_REQUEST,
                f"Invalid order cursor after_id '{after_id}'",
                status_code=400,
            )
        cursor = tuple_(Order.created_at, Order.id)
        boundary = (anchor.created_at, anchor.id)
        stmt = stmt.where(cursor < boundary if newest_first else cursor > boundary)
    ordering = (
        (Order.created_at.desc(), Order.id.desc())
        if newest_first
        else (
            Order.created_at.asc(),
            Order.id.asc(),
        )
    )
    rows = db.scalars(stmt.order_by(*ordering).limit(limit)).all()
    return [_to_order_response(o).model_dump() for o in rows]


@router.get("/orders/{order_id}")
def service_get_order(
    order_id: str,
    principal: ServicePrincipal = Depends(get_service_principal),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.api.storefront import _to_order_response

    order = db.scalar(
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.payments))
        .where(
            Order.id == order_id,
            Order.merchant_id == principal.merchant_id,
            Order.commerce_session_id == principal.commerce_session_id,
            Order.world_epoch == principal.world_epoch,
        )
    )
    if order is None:
        raise CommerceError(
            ErrorCode.NOT_FOUND, "Order not found in service scope", status_code=404
        )
    return _to_order_response(order).model_dump()


@router.get("/payments")
def service_list_payments(
    status: str | None = Query(default=None, max_length=32),
    order_id: str | None = Query(default=None, max_length=64),
    is_synced: bool | None = Query(default=None),
    reconciliation_required: bool | None = Query(default=None),
    after_id: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=50, ge=1, le=200),
    principal: ServicePrincipal = Depends(get_service_principal),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = (
        select(Payment)
        .join(Order, Payment.order_id == Order.id)
        .where(
            Payment.merchant_id == principal.merchant_id,
            Payment.commerce_session_id == principal.commerce_session_id,
            Order.world_epoch == principal.world_epoch,
        )
    )
    if status:
        stmt = stmt.where(Payment.status == status.strip().upper())
    if order_id:
        stmt = stmt.where(Payment.order_id == order_id.strip())
    if is_synced is not None:
        stmt = stmt.where(Payment.is_synced_to_order.is_(is_synced))
    if reconciliation_required is not None:
        stmt = stmt.where(Payment.reconciliation_required.is_(reconciliation_required))
    if after_id:
        anchor = db.scalar(
            select(Payment)
            .join(Order, Payment.order_id == Order.id)
            .where(
                Payment.id == after_id,
                Payment.merchant_id == principal.merchant_id,
                Payment.commerce_session_id == principal.commerce_session_id,
                Order.world_epoch == principal.world_epoch,
            )
        )
        if anchor is None:
            raise CommerceError(
                ErrorCode.BAD_REQUEST,
                f"Invalid payment cursor after_id '{after_id}'",
                status_code=400,
            )
        stmt = stmt.where(
            or_(
                Payment.created_at > anchor.created_at,
                and_(Payment.created_at == anchor.created_at, Payment.id > anchor.id),
            )
        )
    rows = list(
        db.scalars(stmt.order_by(Payment.created_at.asc(), Payment.id.asc()).limit(limit)).all()
    )
    result: list[dict[str, Any]] = []
    for payment in rows:
        obs = build_payment_observation(db, payment=payment)
        result.append(
            {
                "payment_id": obs.payment_id,
                "order_id": obs.order_id,
                "merchant_id": obs.merchant_id,
                "provider": obs.provider,
                "provider_environment": obs.provider_environment,
                "provider_ref": obs.provider_ref,
                "provider_txn_no": obs.provider_txn_no,
                "provider_txn_date": obs.provider_txn_date,
                "provider_response_code": obs.provider_response_code,
                "provider_transaction_status": obs.provider_transaction_status,
                "observation_source": obs.observation_source,
                "signature_verified": obs.signature_verified,
                "status": obs.status,
                "amount_vnd": obs.amount_vnd,
                "refunded_amount_vnd": obs.refunded_amount_vnd,
                "pending_refund_amount_vnd": obs.pending_refund_amount_vnd,
                "unknown_refund_amount_vnd": obs.unknown_refund_amount_vnd,
                "refundable_remaining_vnd": obs.refundable_remaining_vnd,
                "is_synced_to_order": obs.is_synced_to_order,
                "reconciliation_required": obs.reconciliation_required,
                "reconciliation_note": obs.reconciliation_note,
                "confirmed_at": obs.confirmed_at.isoformat() if obs.confirmed_at else None,
                "last_observed_at": (
                    obs.last_observed_at.isoformat() if obs.last_observed_at else None
                ),
                "observed_at": obs.observed_at.isoformat(),
                "authoritative_provenance": obs.authoritative_provenance,
                **_hosted_evidence(payment),
            }
        )
    return result


@router.get("/payments/{payment_id}")
def service_get_payment_observation(
    payment_id: str,
    principal: ServicePrincipal = Depends(get_service_principal),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    payment = db.scalar(
        select(Payment)
        .join(Order, Payment.order_id == Order.id)
        .where(
            Payment.id == payment_id,
            Payment.merchant_id == principal.merchant_id,
            Payment.commerce_session_id == principal.commerce_session_id,
            Order.world_epoch == principal.world_epoch,
        )
    )
    if payment is None:
        raise CommerceError(
            ErrorCode.NOT_FOUND, "Payment not found in service scope", status_code=404
        )
    obs = build_payment_observation(db, payment=payment)
    return {
        "payment_id": obs.payment_id,
        "order_id": obs.order_id,
        "merchant_id": obs.merchant_id,
        "provider": obs.provider,
        "provider_environment": obs.provider_environment,
        "provider_ref": obs.provider_ref,
        "provider_txn_no": obs.provider_txn_no,
        "provider_txn_date": obs.provider_txn_date,
        "provider_response_code": obs.provider_response_code,
        "provider_transaction_status": obs.provider_transaction_status,
        "observation_source": obs.observation_source,
        "signature_verified": obs.signature_verified,
        "status": obs.status,
        "amount_vnd": obs.amount_vnd,
        "refunded_amount_vnd": obs.refunded_amount_vnd,
        "pending_refund_amount_vnd": obs.pending_refund_amount_vnd,
        "unknown_refund_amount_vnd": obs.unknown_refund_amount_vnd,
        "refundable_remaining_vnd": obs.refundable_remaining_vnd,
        "is_synced_to_order": obs.is_synced_to_order,
        "reconciliation_required": obs.reconciliation_required,
        "reconciliation_note": obs.reconciliation_note,
        "confirmed_at": obs.confirmed_at.isoformat() if obs.confirmed_at else None,
        "last_observed_at": obs.last_observed_at.isoformat() if obs.last_observed_at else None,
        "observed_at": obs.observed_at.isoformat(),
        "authoritative_provenance": obs.authoritative_provenance,
        **_hosted_evidence(payment),
    }


@router.get("/payments/{payment_id}/investigation-snapshot")
def service_investigation_snapshot(
    payment_id: str,
    principal: ServicePrincipal = Depends(get_service_principal),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Read one coherent scoped payment/order revision with no customer fields."""
    with Session(bind=db.get_bind()) as snapshot:
        if snapshot.get_bind().dialect.name == "postgresql":
            snapshot.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        payment = service_get_payment_observation(payment_id, principal, snapshot)
        order = snapshot.scalar(
            select(Order).where(
                Order.id == payment["order_id"],
                Order.merchant_id == principal.merchant_id,
                Order.commerce_session_id == principal.commerce_session_id,
                Order.world_epoch == principal.world_epoch,
            )
        )
        if order is None:
            raise CommerceError(ErrorCode.NOT_FOUND, "Scoped order missing", status_code=404)
        reservations = snapshot.scalars(
            select(InventoryReservation)
            .where(
                InventoryReservation.order_id == order.id,
                InventoryReservation.merchant_id == principal.merchant_id,
                InventoryReservation.commerce_session_id == principal.commerce_session_id,
            )
            .order_by(InventoryReservation.id)
            .limit(33)
        ).all()
        request_scope = (
            RefundRequest.order_id == order.id,
            RefundRequest.merchant_id == principal.merchant_id,
            RefundRequest.commerce_session_id == principal.commerce_session_id,
        )
        requests = snapshot.scalar(
            select(func.count()).select_from(RefundRequest).where(*request_scope)
        )
        transactions = snapshot.scalar(
            select(func.count())
            .select_from(RefundTransaction)
            .join(RefundRequest, RefundRequest.id == RefundTransaction.refund_request_id)
            .where(*request_scope)
        )
        data = {
            "merchant_id": principal.merchant_id,
            "commerce_session_id": principal.commerce_session_id,
            "world_epoch": principal.world_epoch,
            "order": {
                "order_id": order.id,
                "version": order.version,
                "status": order.status,
                "payment_status": order.payment_status,
                "reconciliation_status": order.reconciliation_status,
                "amount": order.total_vnd,
                "currency": "VND",
                "reservation_coverage": "COMPLETE" if len(reservations) <= 32 else "INCOMPLETE",
                "reservations": [
                    {
                        "id": row.id,
                        "status": row.status,
                        "quantity": row.quantity,
                        "expires_at": row.expires_at.isoformat(),
                    }
                    for row in reservations[:32]
                ],
            },
            "payment": {
                key: payment[key]
                for key in (
                    "payment_id",
                    "order_id",
                    "status",
                    "amount_vnd",
                    "provider",
                    "provider_environment",
                    "confirmed_at",
                    "is_synced_to_order",
                    "reconciliation_required",
                    "observation_source",
                    "signature_verified",
                )
            },
            "refunds": {
                "order_id": order.id,
                "payment_id": payment_id,
                "request_count": requests or 0,
                "transaction_count": transactions or 0,
                "completed_minor": payment["refunded_amount_vnd"],
                "pending_minor": payment["pending_refund_amount_vnd"],
                "unknown_minor": payment["unknown_refund_amount_vnd"],
            },
        }
        serial = json.dumps(data, sort_keys=True, separators=(",", ":"))
        return {"revision": hashlib.sha256(serial.encode()).hexdigest(), **data}


def _hosted_evidence(payment: Payment) -> dict[str, Any]:
    if payment.provider not in HOSTED_SANDBOX_PROVIDERS:
        return {}
    evidence = hosted_evidence(payment)
    due = evidence["query_next_attempt_at"]
    evidence["query_next_attempt_at"] = due.isoformat() if due else None
    if payment.credential_scope == SHARED_SCOPE:
        evidence["authoritative_success"] = False
    return evidence


@router.get("/payments/{payment_id}/queries")
def service_get_payment_query_history(
    payment_id: str,
    principal: ServicePrincipal = Depends(get_service_principal),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(PaymentQueryAttempt)
            .join(Order, PaymentQueryAttempt.order_id == Order.id)
            .where(
                PaymentQueryAttempt.payment_id == payment_id,
                PaymentQueryAttempt.merchant_id == principal.merchant_id,
                Order.commerce_session_id == principal.commerce_session_id,
                Order.world_epoch == principal.world_epoch,
            )
            .order_by(PaymentQueryAttempt.created_at.desc())
            .limit(50)
        ).all()
    )
    return [
        {
            "id": r.id,
            "payment_id": r.payment_id,
            "order_id": r.order_id,
            "provider": r.provider,
            "request_id": r.request_id,
            "command": r.command,
            "http_status": r.http_status,
            "provider_response_code": r.provider_response_code,
            "provider_transaction_status": r.provider_transaction_status,
            "signature_verified": r.signature_verified,
            "mapped_payment_status": r.mapped_payment_status,
            "observation_provenance": r.observation_provenance,
            "actor": (r.response_json or {}).get("actor"),
            "credential_scope": (r.response_json or {}).get("credential_scope"),
            "error_message": r.error_message,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.get("/orders/{order_id}/reservations")
def service_get_order_reservations(
    order_id: str,
    principal: ServicePrincipal = Depends(get_service_principal),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(InventoryReservation)
            .join(Order, InventoryReservation.order_id == Order.id)
            .where(
                InventoryReservation.order_id == order_id,
                InventoryReservation.merchant_id == principal.merchant_id,
                InventoryReservation.commerce_session_id == principal.commerce_session_id,
                Order.world_epoch == principal.world_epoch,
            )
            .order_by(InventoryReservation.variant_id.asc())
        ).all()
    )
    return [
        {
            "id": r.id,
            "order_id": r.order_id,
            "variant_id": r.variant_id,
            "live_product_id": r.live_product_id,
            "quantity": r.quantity,
            "status": r.status,
            "expires_at": r.expires_at.isoformat(),
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.get("/payments/{payment_id}/refunds")
def service_get_refund_history(
    payment_id: str,
    principal: ServicePrincipal = Depends(get_service_principal),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(RefundTransaction)
            .join(Payment, RefundTransaction.payment_id == Payment.id)
            .join(Order, Payment.order_id == Order.id)
            .where(
                RefundTransaction.payment_id == payment_id,
                RefundTransaction.merchant_id == principal.merchant_id,
                Order.commerce_session_id == principal.commerce_session_id,
                Order.world_epoch == principal.world_epoch,
            )
            .order_by(RefundTransaction.created_at.asc())
        ).all()
    )
    return [
        {
            "id": r.id,
            "refund_request_id": r.refund_request_id,
            "payment_id": r.payment_id,
            "provider": r.provider,
            "provider_refund_ref": r.provider_refund_ref,
            "amount_vnd": r.amount_vnd,
            "status": r.status,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.get("/refunds")
def service_list_refunds(
    status: str | None = Query(default=None, max_length=32),
    order_id: str | None = Query(default=None, max_length=64),
    after_id: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=50, ge=1, le=200),
    principal: ServicePrincipal = Depends(get_service_principal),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = (
        select(RefundTransaction, Payment.order_id)
        .join(Payment, RefundTransaction.payment_id == Payment.id)
        .join(Order, Payment.order_id == Order.id)
        .where(
            RefundTransaction.merchant_id == principal.merchant_id,
            Order.commerce_session_id == principal.commerce_session_id,
            Order.world_epoch == principal.world_epoch,
        )
    )
    if status:
        stmt = stmt.where(RefundTransaction.status == status.strip().upper())
    if order_id:
        stmt = stmt.where(Payment.order_id == order_id.strip())
    if after_id:
        anchor = db.scalar(
            select(RefundTransaction)
            .join(Payment, RefundTransaction.payment_id == Payment.id)
            .join(Order, Payment.order_id == Order.id)
            .where(
                RefundTransaction.id == after_id,
                RefundTransaction.merchant_id == principal.merchant_id,
                Order.commerce_session_id == principal.commerce_session_id,
                Order.world_epoch == principal.world_epoch,
            )
        )
        if anchor is None:
            raise CommerceError(
                ErrorCode.BAD_REQUEST,
                f"Invalid refund cursor after_id '{after_id}'",
                status_code=400,
            )
        stmt = stmt.where(
            or_(
                RefundTransaction.created_at > anchor.created_at,
                and_(
                    RefundTransaction.created_at == anchor.created_at,
                    RefundTransaction.id > anchor.id,
                ),
            )
        )
    rows = list(
        db.execute(
            stmt.order_by(RefundTransaction.created_at.asc(), RefundTransaction.id.asc()).limit(
                limit
            )
        ).all()
    )
    return [
        {
            "id": r.id,
            "refund_request_id": r.refund_request_id,
            "payment_id": r.payment_id,
            "order_id": oid,
            "provider": r.provider,
            "provider_refund_ref": r.provider_refund_ref,
            "amount_vnd": r.amount_vnd,
            "status": r.status,
            "created_at": r.created_at.isoformat(),
        }
        for r, oid in rows
    ]


@router.get("/inventory")
def service_get_inventory(
    variant_id: str | None = Query(default=None),
    principal: ServicePrincipal = Depends(get_service_principal),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = (
        select(Inventory)
        .options(selectinload(Inventory.variant))
        .where(Inventory.merchant_id == principal.merchant_id)
        .order_by(Inventory.variant_id.asc())
    )
    if variant_id:
        stmt = stmt.where(Inventory.variant_id == variant_id)
    rows = list(db.scalars(stmt).all())
    return [
        {
            "variant_id": i.variant_id,
            "sku": i.variant.sku if isinstance(i.variant, ProductVariant) else "",
            "on_hand_qty": i.on_hand_qty,
            "reserved_qty": i.reserved_qty,
            "available_qty": i.available_qty,
            "low_stock_threshold": i.low_stock_threshold,
            "version": i.version,
            "scope": "MERCHANT_SHARED",
        }
        for i in rows
    ]


@router.get("/events")
def service_get_recent_events(
    after_id: str | None = Query(default=None, max_length=64),
    since: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    principal: ServicePrincipal = Depends(get_service_principal),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Cursor-based paginated commerce event stream ordered stably by `(occurred_at, id)`.

    Supports `since` (bounded timestamp overlap window) alongside `after_id` so pull collectors
    can recover late-committed out-of-order rows safely using durable deduplication.
    """
    stmt = select(CommerceEvent).where(
        CommerceEvent.merchant_id == principal.merchant_id,
        CommerceEvent.commerce_session_id == principal.commerce_session_id,
        CommerceEvent.world_epoch == principal.world_epoch,
    )
    if since is not None:
        stmt = stmt.where(CommerceEvent.occurred_at >= since)
    elif after_id:
        anchor = db.scalar(
            select(CommerceEvent).where(
                CommerceEvent.id == after_id,
                CommerceEvent.merchant_id == principal.merchant_id,
                CommerceEvent.commerce_session_id == principal.commerce_session_id,
                CommerceEvent.world_epoch == principal.world_epoch,
            )
        )
        if anchor is None:
            raise CommerceError(
                ErrorCode.BAD_REQUEST,
                f"Invalid cursor after_id '{after_id}'",
                status_code=400,
            )
        stmt = stmt.where(
            or_(
                CommerceEvent.occurred_at > anchor.occurred_at,
                and_(
                    CommerceEvent.occurred_at == anchor.occurred_at,
                    CommerceEvent.id > anchor.id,
                ),
            )
        )

    rows = list(
        db.scalars(
            stmt.order_by(CommerceEvent.occurred_at.asc(), CommerceEvent.id.asc()).limit(limit + 1)
        ).all()
    )
    has_more = len(rows) > limit
    page = rows[:limit]
    next_cursor = page[-1].id if has_more and page else None

    return {
        "items": [
            {
                "id": e.id,
                "event_id": e.event_id,
                "event_type": e.event_type,
                "source": e.source,
                "source_mode": e.source_mode,
                "world_epoch": e.world_epoch,
                "order_id": e.order_id,
                "payment_id": e.payment_id,
                "correlation_id": e.correlation_id,
                "occurred_at": e.occurred_at.isoformat(),
                "payload": e.payload_json,
            }
            for e in page
        ],
        "next_cursor": next_cursor,
        "has_more": has_more,
    }


@router.get("/delivery-batch-receipts/{batch_id}")
def service_delivery_batch_receipt(
    batch_id: str,
    principal: ServicePrincipal = Depends(get_service_principal),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    event = db.scalar(
        select(CommerceEvent).where(
            CommerceEvent.event_id == batch_id,
            CommerceEvent.event_type == "OUTBOX_BATCH_DESTINATION_FAILURE",
            CommerceEvent.source_mode == "MOCK",
            CommerceEvent.merchant_id == principal.merchant_id,
            CommerceEvent.commerce_session_id == principal.commerce_session_id,
            CommerceEvent.world_epoch == principal.world_epoch,
        )
    )
    if event is None:
        raise CommerceError(ErrorCode.NOT_FOUND, "Batch receipt unavailable", status_code=404)
    return {
        "event_id": event.event_id,
        "event_type": event.event_type,
        "source_mode": event.source_mode,
        "world_epoch": event.world_epoch,
        "payload": event.payload_json,
    }


@router.get("/redelivery-events")
def service_redelivery_events(
    event_id: str | None = Query(default=None, max_length=128),
    principal: ServicePrincipal = Depends(get_service_principal),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Expose exact retryable outbox entries without event payload or customer fields."""
    from app.services.events import redelivery_revision

    stmt = (
        select(CommerceEvent, EventOutbox)
        .join(EventOutbox, EventOutbox.commerce_event_id == CommerceEvent.id)
        .where(
            CommerceEvent.merchant_id == principal.merchant_id,
            CommerceEvent.commerce_session_id == principal.commerce_session_id,
            CommerceEvent.world_epoch == principal.world_epoch,
            CommerceEvent.source_mode == "MOCK",
            EventOutbox.status == OutboxStatus.FAILED.value,
            EventOutbox.claim_token.is_(None),
            EventOutbox.finresolve_mapped_type.is_not(None),
            EventOutbox.target_finresolve_world_epoch == principal.world_epoch,
        )
    )
    if event_id is not None:
        stmt = stmt.where(CommerceEvent.event_id == event_id)
    rows = db.execute(stmt.order_by(EventOutbox.updated_at, EventOutbox.id).limit(51)).all()
    return {
        "complete": len(rows) <= 50,
        "items": [
            {
                "event_id": event.event_id,
                "event_type": event.event_type,
                "occurred_at": event.occurred_at.isoformat(),
                "revision": redelivery_revision(row),
            }
            for event, row in rows[:50]
        ],
    }


@router.get("/business-window")
def service_business_window(
    start: datetime,
    end: datetime,
    principal: ServicePrincipal = Depends(get_service_principal),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return aggregate LOCAL_MOCK business evidence from a completed UTC minute."""
    if (
        start.utcoffset() is None
        or end.utcoffset() is None
        or int(start.timestamp()) % 60
        or start.microsecond
        or end - start != timedelta(minutes=1)
        or end > datetime.now(UTC)
    ):
        raise CommerceError(ErrorCode.BAD_REQUEST, "Completed minute required", status_code=400)
    terminal_types = ("PAYMENT_SUCCEEDED", "PAYMENT_FAILED")
    refund_types = ("REFUND_COMPLETED", "REFUND_SUCCEEDED")
    statement = (
        select(CommerceEvent, Payment)
        .join(Payment, CommerceEvent.payment_id == Payment.id)
        .where(
            CommerceEvent.merchant_id == principal.merchant_id,
            CommerceEvent.commerce_session_id == principal.commerce_session_id,
            CommerceEvent.world_epoch == principal.world_epoch,
            CommerceEvent.source_mode == "MOCK",
            Payment.merchant_id == principal.merchant_id,
            Payment.commerce_session_id == principal.commerce_session_id,
            Payment.provider == "LOCAL_MOCK",
            Payment.provider_environment == "LOCAL_MOCK",
            CommerceEvent.occurred_at >= start,
            CommerceEvent.occurred_at < end,
            CommerceEvent.event_type.in_((*terminal_types, *refund_types)),
        )
        .order_by(CommerceEvent.occurred_at, CommerceEvent.id)
        .limit(2001)
    )
    rows = db.execute(statement).all()
    terminal: dict[str, str] = {}
    refunded: set[str] = set()
    for event, payment in rows:
        if event.order_id != payment.order_id:
            return {"complete": False, "reason": "SOURCE_LINK_CONFLICT"}
        if event.event_type in terminal_types:
            terminal[payment.id] = event.event_type
        elif event.event_type in refund_types:
            refunded.add(payment.id)
    paid = {key for key, status in terminal.items() if status == "PAYMENT_SUCCEEDED"}
    return {
        "complete": len(rows) <= 2000,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "terminal": len(terminal),
        "failed": len(terminal) - len(paid),
        "paid": len(paid),
        "refunded_in_paid_cohort": len(paid & refunded),
        "refund_activity_payments": len(refunded),
        "event_count": len(rows),
        "revision": hashlib.sha256(
            json.dumps([(row.event_id, row.event_type) for row, _ in rows]).encode()
        ).hexdigest(),
    }


@router.get("/orders/{order_id}/timeline")
def service_get_order_timeline(
    order_id: str,
    principal: ServicePrincipal = Depends(get_service_principal),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(CommerceEvent)
            .where(
                CommerceEvent.order_id == order_id,
                CommerceEvent.merchant_id == principal.merchant_id,
                CommerceEvent.commerce_session_id == principal.commerce_session_id,
                CommerceEvent.world_epoch == principal.world_epoch,
            )
            .order_by(CommerceEvent.occurred_at.asc(), CommerceEvent.id.asc())
        ).all()
    )
    return [
        {
            "id": e.id,
            "event_id": e.event_id,
            "event_type": e.event_type,
            "occurred_at": e.occurred_at.isoformat(),
            "payload": e.payload_json,
        }
        for e in rows
    ]


@router.get("/vouchers/redemptions")
def service_get_voucher_redemptions(
    principal: ServicePrincipal = Depends(get_service_principal),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(VoucherRedemption)
            .where(VoucherRedemption.merchant_id == principal.merchant_id)
            .order_by(VoucherRedemption.created_at.desc())
            .limit(100)
        ).all()
    )
    return [
        {
            "id": r.id,
            "voucher_id": r.voucher_id,
            "customer_id": r.customer_id,
            "order_id": r.order_id,
            "discount_vnd": r.discount_vnd,
            "status": r.status,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.get("/live-sessions")
def service_get_live_sessions(
    principal: ServicePrincipal = Depends(get_service_principal),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(LiveSession)
            .options(selectinload(LiveSession.live_products))
            .where(
                LiveSession.merchant_id == principal.merchant_id,
                LiveSession.commerce_session_id == principal.commerce_session_id,
            )
        ).all()
    )
    return [
        {
            "id": ls.id,
            "title": ls.title,
            "status": ls.status,
            "is_simulated_stream": ls.is_simulated_stream,
            "products_count": len(ls.live_products),
            "starts_at": ls.starts_at.isoformat(),
            "ends_at": ls.ends_at.isoformat(),
        }
        for ls in rows
    ]


@router.get("/metrics")
def service_get_operational_metrics(
    principal: ServicePrincipal = Depends(get_service_principal),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    mid = principal.merchant_id
    sid = principal.commerce_session_id
    orders_total = int(
        db.scalar(
            select(func.count(Order.id)).where(
                Order.merchant_id == mid, Order.commerce_session_id == sid
            )
        )
        or 0
    )
    pending_orders = int(
        db.scalar(
            select(func.count(Order.id)).where(
                Order.merchant_id == mid,
                Order.commerce_session_id == sid,
                Order.status == OrderStatus.PENDING_PAYMENT.value,
            )
        )
        or 0
    )
    reconciliation_required_orders = int(
        db.scalar(
            select(func.count(Order.id)).where(
                Order.merchant_id == mid,
                Order.commerce_session_id == sid,
                Order.reconciliation_status == ReconciliationStatus.RECONCILIATION_REQUIRED.value,
            )
        )
        or 0
    )
    succeeded_payments = int(
        db.scalar(
            select(func.count(Payment.id)).where(
                Payment.merchant_id == mid,
                Payment.commerce_session_id == sid,
                Payment.status == PaymentStatus.SUCCEEDED.value,
                Payment.credential_scope.is_distinct_from(SHARED_SCOPE),
            )
        )
        or 0
    )
    unsynced_payments = int(
        db.scalar(
            select(func.count(Payment.id)).where(
                Payment.merchant_id == mid,
                Payment.commerce_session_id == sid,
                Payment.status == PaymentStatus.SUCCEEDED.value,
                Payment.credential_scope.is_distinct_from(SHARED_SCOPE),
                Payment.is_synced_to_order.is_(False),
            )
        )
        or 0
    )
    outbox_lag_count = int(
        db.scalar(
            select(func.count(EventOutbox.id)).where(
                EventOutbox.status == OutboxStatus.PENDING.value
            )
        )
        or 0
    )
    return {
        "merchant_id": mid,
        "commerce_session_id": sid,
        "world_epoch": principal.world_epoch,
        "orders_total": orders_total,
        "pending_payment_orders": pending_orders,
        "reconciliation_required_orders": reconciliation_required_orders,
        "succeeded_payments": succeeded_payments,
        "unsynced_payments": unsynced_payments,
        "outbox_lag_count": outbox_lag_count,
    }


@router.get("/telemetry")
def service_get_operational_telemetry(
    principal: ServicePrincipal = Depends(get_service_principal),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Authenticated rolling-window HTTP & queue telemetry measured from real requests."""
    from app.core.telemetry import get_telemetry_collector

    metrics = service_get_operational_metrics(principal=principal, db=db)
    tel = get_telemetry_collector().snapshot_all()
    return {
        "merchant_id": principal.merchant_id,
        "commerce_session_id": principal.commerce_session_id,
        "world_epoch": principal.world_epoch,
        "measured_from_real_requests": True,
        "windows": tel["windows"],
        "queue_metrics": metrics,
    }


@router.get("/complaints/{complaint_id}/investigation-candidates")
def service_complaint_candidates(
    complaint_id: str,
    principal: ServicePrincipal = Depends(get_service_principal),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Search only the submitting customer's current-world LOCAL_MOCK payments."""
    complaint = db.scalar(
        select(Complaint)
        .join(Order, Complaint.order_id == Order.id)
        .where(
            Complaint.id == complaint_id,
            Complaint.merchant_id == principal.merchant_id,
            Complaint.commerce_session_id == principal.commerce_session_id,
            Complaint.category == "PAYMENT_OR_ORDER",
            Complaint.status == "OPEN",
            Order.world_epoch == principal.world_epoch,
            Order.merchant_id == principal.merchant_id,
            Order.commerce_session_id == principal.commerce_session_id,
            Order.customer_id == Complaint.customer_id,
        )
    )
    if complaint is None:
        raise CommerceError(ErrorCode.NOT_FOUND, "COMPLAINT_SCOPE_UNAVAILABLE", status_code=404)
    scope = (
        Order.customer_id == complaint.customer_id,
        Order.merchant_id == principal.merchant_id,
        Order.commerce_session_id == principal.commerce_session_id,
        Order.world_epoch == principal.world_epoch,
        Payment.provider == PaymentProvider.LOCAL_MOCK.value,
        Payment.merchant_id == principal.merchant_id,
        Payment.commerce_session_id == principal.commerce_session_id,
    )
    base = select(Payment).join(Order, Payment.order_id == Order.id).where(*scope)
    claim = complaint.claimed_receipt_ref
    if claim:
        selected = list(
            db.scalars(
                base.where(
                    or_(
                        Payment.id == claim,
                        Payment.provider_ref == claim,
                        Payment.provider_txn_no == claim,
                    )
                ).limit(2)
            )
        )
    else:
        selected = []
    rows = list(db.scalars(base.order_by(Payment.created_at.desc(), Payment.id).limit(9)))
    if not claim and len(rows) == 1:
        selected = rows
    exact = selected[0] if len(selected) == 1 else None
    return {
        "complaint_id": complaint.id,
        "revision": complaint.updated_at.isoformat(),
        "coverage": "BOUNDED_SAMPLE" if len(rows) > 8 else "COMPLETE",
        "identity": "EXACT" if exact else "AMBIGUOUS" if rows else "UNAVAILABLE",
        "exact": {"order_id": exact.order_id, "payment_id": exact.id} if exact else None,
        "candidates": [
            {"order_id": payment.order_id, "payment_id": payment.id} for payment in rows[:8]
        ],
    }
