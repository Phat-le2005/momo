"""Durable hosted checkout and scoped provider observations over the shared ledger."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import CommerceError, ErrorCode
from app.models.entities import (
    CommerceSession,
    Order,
    Payment,
    PaymentQueryAttempt,
    RefundRequest,
    RefundTransaction,
)
from app.models.enums import HOSTED_SANDBOX_PROVIDERS, OrderStatus, PaymentStatus
from app.payments.adapter import (
    PaymentCapabilities,
    PaymentObservation,
    apply_authoritative_payment_observation,
    build_payment_observation,
    ensure_no_active_payment_for_order,
)
from app.payments.hosted_protocol import (
    CALLBACK_METHOD,
    OWNED_SCOPE,
    QUERY_METHOD,
    SHARED_METHOD,
    SHARED_QUERY_SOURCE,
    SHARED_SCOPE,
    SOURCES,
    STRIPE,
    ZALOPAY,
    HostedBinding,
    HostedClient,
    ProtocolError,
    configured_binding,
    create_parameters,
    hosted_credential_scope,
    shared_world_matches,
    stripe_event,
    transaction_reference,
    zalo_event,
    zalo_transaction,
)

CLAIM_TTL = timedelta(seconds=45)
QUERY_MIN_INTERVAL = timedelta(minutes=1)
QUERY_WINDOW = timedelta(hours=48)
PRODUCT_SHARED_QUERY_OFFSETS = (*range(-14, 1), 1, 5, 30, 120)
PRODUCT_SHARED_REQUESTS_PER_MINUTE = 12
# Transaction advisory lock serializes admission across workers and merchant requests.
PRODUCT_SHARED_QUERY_ADMISSION = 25540001
# Offsets from the original provider deadline. At most one request consumes each checkpoint.
QUERY_OFFSETS = {
    STRIPE: (-30, -15, 0, 5, 30),
    ZALOPAY: (0, 1, 5, 30, 120),
}
PENDING = (PaymentStatus.INITIATED.value, PaymentStatus.PENDING.value, PaymentStatus.UNKNOWN.value)


def hosted_payment_verified(payment: Payment) -> bool:
    sources = SOURCES.get(payment.provider)
    if (
        not sources
        or hosted_credential_scope(payment) != OWNED_SCOPE
        or not payment.provider_binding_id
        or not payment.provider_txn_no
    ):
        return False
    return (
        payment.provider_environment == payment.provider
        and payment.status == PaymentStatus.SUCCEEDED.value
        and (
            payment.verification_method == QUERY_METHOD
            and not payment.signature_verified
            and payment.observation_source == sources[0]
            or payment.verification_method == CALLBACK_METHOD
            and payment.signature_verified
            and payment.observation_source in sources[1:]
        )
    )


def shared_query_verified(payment: Payment) -> bool:
    return (
        payment.credential_scope == SHARED_SCOPE
        and payment.provider == payment.provider_environment == ZALOPAY
        and payment.status == PaymentStatus.SUCCEEDED.value
        and bool(payment.provider_binding_id and payment.provider_txn_no)
        and not payment.signature_verified
        and payment.observation_source == SHARED_QUERY_SOURCE
        and payment.verification_method == SHARED_METHOD
    )


def hosted_evidence(payment: Payment) -> dict[str, Any]:
    demo_verified = shared_query_verified(payment)
    return {
        "verification_method": payment.verification_method,
        "verified_sources": hosted_verified_sources(payment),
        "credential_scope": hosted_credential_scope(payment),
        "authority_verified": hosted_payment_verified(payment),
        "demo_query_verified": demo_verified,
        "demo_observation_sources": [SHARED_QUERY_SOURCE] if demo_verified else [],
        "query_next_attempt_at": payment.querydr_next_attempt_at
        if payment.status in PENDING and not payment.querydr_exhausted
        else None,
    }


def hosted_verified_sources(payment: Payment) -> list[str]:
    if not hosted_payment_verified(payment):
        return []
    recorded = (payment.provider_payload_json or {}).get("hosted_observations", {})
    return [
        source
        for source in SOURCES[payment.provider]
        if source == payment.observation_source
        or (isinstance(recorded, dict) and source in recorded)
    ]


def _error(message: str, code: int = 409) -> CommerceError:
    if code == 503:
        error = ErrorCode.BAD_REQUEST
    elif code == 404:
        error = ErrorCode.NOT_FOUND
    else:
        error = ErrorCode.CONFLICT
    return CommerceError(error, message, status_code=code)


def _lock(db: Session, payment_id: str) -> tuple[Order, Payment]:
    order_id = db.scalar(select(Payment.order_id).where(Payment.id == payment_id))
    order = db.scalar(
        select(Order)
        .where(Order.id == order_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    payment = db.scalar(
        select(Payment)
        .where(Payment.id == payment_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if order is None or payment is None:
        raise _error("Hosted payment not found", 404)
    return order, payment


def _fingerprint(parameters: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(parameters, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def _time(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _checkout_expires(provider: str, parameters: dict[str, Any]) -> datetime:
    if provider == STRIPE:
        return datetime.fromtimestamp(parameters["expires_at"], UTC)
    return datetime.fromtimestamp(parameters["app_time"] / 1000, UTC) + timedelta(
        seconds=parameters["expire_duration_seconds"]
    )


def _next_query_checkpoint(
    provider: str,
    parameters: dict[str, Any],
    *,
    after: datetime | None = None,
    product_shared: bool = False,
) -> datetime | None:
    expires = _checkout_expires(provider, parameters)
    offsets = PRODUCT_SHARED_QUERY_OFFSETS if product_shared else QUERY_OFFSETS[provider]
    jitter = int(parameters["app_trans_id"][-2:], 16) % 6 if product_shared else 0
    for minutes in offsets:
        checkpoint = expires + timedelta(minutes=minutes, seconds=jitter)
        if after is None or checkpoint > after:
            return max(checkpoint, after + QUERY_MIN_INTERVAL) if after else checkpoint
    return None


class HostedSandboxAdapter:
    def __init__(self, provider: str, transport: httpx.BaseTransport | None = None):
        self.provider_name = provider
        self.binding = configured_binding(get_settings(), provider)
        self.transport = transport

    @property
    def capabilities(self) -> PaymentCapabilities:
        binding = self.binding
        return PaymentCapabilities(
            self.provider_name,
            bool(binding and binding.checkout),
            bool(binding and binding.callback),
            bool(binding and binding.query),
            False,
            False,
            False,
        )

    def _matches(self, payment: Payment) -> HostedBinding:
        binding = self.binding
        if (
            not binding
            or hosted_credential_scope(payment) != binding.credential_scope
            or payment.provider != binding.provider
            or payment.provider_binding_id != binding.identity
            or payment.provider_environment != binding.provider
            or payment.merchant_id != binding.merchant_id
        ):
            raise _error("Hosted sandbox credential binding unavailable", 503)
        return binding

    def shared_checkout_is_active(self, payment: Payment) -> bool:
        binding = self.binding
        parameters = (payment.hosted_create or {}).get("parameters")
        return bool(
            binding
            and binding.checkout
            and binding.credential_scope == SHARED_SCOPE
            and payment.provider_binding_id == binding.identity
            and isinstance(parameters, dict)
            and type(parameters.get("app_time")) is int
            and type(parameters.get("expire_duration_seconds")) is int
            and parameters["app_time"] + parameters["expire_duration_seconds"] * 1000
            > int(datetime.now(UTC).timestamp() * 1000)
        )

    def _assert_shared_world(self, db: Session, order: Order, binding: HostedBinding) -> None:
        if binding.credential_scope != SHARED_SCOPE:
            return
        world = db.get(CommerceSession, order.commerce_session_id)
        if (
            world is None
            or not world.is_active
            or not shared_world_matches(get_settings(), world.id, world.world_epoch)
            or world.merchant_id != binding.merchant_id
            or world.world_epoch != order.world_epoch
        ):
            raise _error("Hosted demo world unavailable")

    def create_payment(
        self,
        db: Session,
        *,
        order: Order,
        correlation_id: str,
        client_ip: str = "127.0.0.1",
        return_url: str | None = None,
    ) -> Payment:
        binding = self.binding
        if not binding or not binding.checkout or binding.merchant_id != order.merchant_id:
            raise _error("Hosted sandbox checkout unavailable", 503)
        self._assert_shared_world(db, order, binding)
        if order.total_vnd <= 0:
            raise _error("Hosted sandbox requires a positive VND total")
        ensure_no_active_payment_for_order(db, order_id=order.id)
        now = datetime.now(UTC)
        order_created = _time(order.created_at)
        ref = transaction_reference(binding.provider, uuid.uuid4().hex, order_created)
        parameters = create_parameters(binding, ref, order.id, order.total_vnd, order_created)
        payment = Payment(
            id=f"PAY-{uuid.uuid4().hex[:12].upper()}",
            order_id=order.id,
            merchant_id=order.merchant_id,
            commerce_session_id=order.commerce_session_id,
            provider=binding.provider,
            provider_environment=binding.provider,
            provider_ref=ref,
            provider_binding_id=binding.identity,
            credential_scope=binding.credential_scope,
            amount_vnd=order.total_vnd,
            correlation_id=correlation_id,
            status=PaymentStatus.INITIATED.value,
            hosted_create={
                "state": "INTENT",
                "parameters": parameters,
                "digest": _fingerprint(parameters),
                "dispatches": 0,
            },
            created_at=now,
        )
        db.add(payment)
        db.flush()
        return payment

    def dispatch_create(self, db: Session, *, payment_id: str) -> Payment:
        order, payment = _lock(db, payment_id)
        if self.binding is None or not self.binding.checkout:
            db.commit()
            return payment
        binding = self._matches(payment)
        self._assert_shared_world(db, order, binding)
        world = db.get(CommerceSession, order.commerce_session_id)
        intent = payment.hosted_create or {}
        dispatches = int(intent.get("dispatches", 0))
        now = datetime.now(UTC)
        fresh_claim = int(intent.get("claim_until", 0)) > int(now.timestamp())
        stripe_replay = (
            binding.provider == STRIPE
            and dispatches == 1
            and not fresh_claim
            and now - _time(order.created_at) < timedelta(minutes=3)
        )
        if (
            world is None
            or world.world_epoch != order.world_epoch
            or order.status != OrderStatus.PENDING_PAYMENT.value
            or payment.status not in PENDING
            or payment.remote_checkout_ref
            or fresh_claim
            or (dispatches and not stripe_replay)
        ):
            db.commit()
            return payment
        parameters = intent.get("parameters")
        if not isinstance(parameters, dict) or _fingerprint(parameters) != intent.get("digest"):
            raise _error("Hosted attempt parameters changed")
        # Stripe needs >=30 min remaining at creation. Leave room for account/HTTP latency.
        min_time = timedelta(minutes=32) if binding.provider == STRIPE else timedelta()
        if _checkout_expires(binding.provider, parameters) <= now + min_time:
            db.commit()
            return payment
        token, ref, amount = uuid.uuid4().hex, payment.provider_ref, payment.amount_vnd
        payment.hosted_create = intent | {
            "state": "IN_FLIGHT",
            "dispatches": dispatches + 1,
            "claim": token,
            "claim_until": int((now + CLAIM_TTL).timestamp()),
        }
        payment.status = PaymentStatus.UNKNOWN.value
        order.payment_status = PaymentStatus.UNKNOWN.value
        if payment.querydr_next_attempt_at is None:
            payment.querydr_next_attempt_at = _next_query_checkpoint(
                binding.provider,
                parameters,
                product_shared=get_settings().payment_product_demo_enabled
                and binding.credential_scope == SHARED_SCOPE,
            )
        db.commit()

        remote = None
        failure = None
        try:
            remote = HostedClient(binding, self.transport).create(ref, parameters, amount)
        except ProtocolError as exc:
            failure = str(exc)
        order, payment = _lock(db, payment_id)
        self._matches(payment)
        current = payment.hosted_create or {}
        if current.get("claim") != token:
            db.commit()
            return payment
        payment.hosted_create = current | {
            "state": "BOUND" if remote else "UNKNOWN",
            "claim": None,
            "claim_until": 0,
            "error": failure,
        }
        if remote:
            payment.remote_checkout_ref = remote.ref
            payment.redirect_url = (
                remote.url
                if order.status == OrderStatus.PENDING_PAYMENT.value and payment.status in PENDING
                else None
            )
            if (
                payment.status == PaymentStatus.UNKNOWN.value
                and payment.verification_method is None
            ):
                payment.status = PaymentStatus.PENDING.value
                order.payment_status = PaymentStatus.PENDING.value
        db.commit()
        return payment

    def _apply(
        self,
        db: Session,
        binding: HostedBinding,
        *,
        payment: Payment,
        transaction: str,
        source: str,
        method: str,
        event_id: str | None = None,
        lease: str | None = None,
    ) -> Payment:
        identity = (payment.provider_ref, payment.order_id, payment.amount_vnd)
        ref, order_id, amount = identity
        try:
            result, _ = apply_authoritative_payment_observation(
                db,
                expected_provider=binding.provider,
                provider_ref=ref,
                notification_id=event_id,
                merchant_id=binding.merchant_id,
                order_id=order_id,
                amount_vnd=amount,
                target_status=PaymentStatus.SUCCEEDED,
                observation_source=source,
                signature_verified=method == CALLBACK_METHOD,
                provider_environment=binding.provider,
                provider_txn_no=transaction,
                expected_provider_binding=binding.identity,
                verification_method=method,
                expected_querydr_claim_token=lease,
                commit=lease is None,
            )
        except IntegrityError as exc:
            db.rollback()
            raise _error("Hosted provider object already bound") from exc
        return result

    def handle_callback(self, db: Session, *, raw: bytes, header: str = "") -> None:
        binding = self.binding
        if not binding or not binding.callback:
            raise _error("Hosted callback disabled", 503)
        if binding.provider == STRIPE:
            event = stripe_event(raw, header, binding.callback_key)
            if "account" in event and event["account"] != binding.account:
                raise ProtocolError("STRIPE_EVENT_ACCOUNT_MISMATCH")
            if event.get("type") != "checkout.session.completed":
                return
            data = event.get("data")
            obj = data.get("object") if isinstance(data, dict) else None
            if not isinstance(obj, dict):
                raise ProtocolError("STRIPE_MALFORMED_EVENT")
            ref, event_id = obj.get("client_reference_id"), event.get("id")
            if not isinstance(event_id, str) or not re.fullmatch(
                r"evt_[A-Za-z0-9]{8,80}", event_id
            ):
                raise ProtocolError("STRIPE_INVALID_EVENT_ID")
        else:
            obj = zalo_event(raw, binding.callback_key)
            ref, event_id = obj.get("app_trans_id"), None
        if not isinstance(ref, str) or len(ref) > 128:
            raise ProtocolError("INVALID_REFERENCE")
        payment = db.scalar(
            select(Payment).where(
                Payment.provider_ref == ref,
                Payment.provider == binding.provider,
                Payment.provider_binding_id == binding.identity,
                Payment.merchant_id == binding.merchant_id,
            )
        )
        if payment is None:
            raise _error("Hosted payment not found", 404)
        self._matches(payment)
        intent = payment.hosted_create or {}
        if not intent.get("dispatches"):
            raise _error("Hosted intent has not been dispatched")
        if type(obj.get("amount_total" if binding.provider == STRIPE else "amount")) is not int:
            raise ProtocolError("INVALID_CALLBACK_AMOUNT")
        if binding.provider == STRIPE:
            remote, amount = payment.remote_checkout_ref, payment.amount_vnd
            if not remote:
                raise _error("Hosted checkout binding pending")
            if (
                obj.get("id") != remote
                or obj.get("amount_total") != amount
                or obj.get("livemode") is not False
                or obj.get("currency") != "vnd"
            ):
                raise ProtocolError("STRIPE_EVENT_MISMATCH")
            payment_id = payment.id
            db.rollback()
            observation = HostedClient(binding, self.transport).query(ref, remote, amount)
            if not observation.transaction or obj.get("payment_intent") != observation.transaction:
                raise ProtocolError("STRIPE_EVENT_NOT_CONFIRMED")
            payment = db.get(Payment, payment_id)
            if payment is None:
                raise _error("Hosted payment not found", 404)
            transaction = observation.transaction
            source = (
                "STRIPE_CLI_WEBHOOK"
                if binding.callback_transport == "CLI_FORWARDED"
                else "STRIPE_WEBHOOK"
            )
        else:
            if (
                type(obj.get("app_id")) is not int
                or obj["app_id"] != int(binding.account)
                or obj["amount"] != payment.amount_vnd
                or type(obj.get("discount_amount", 0)) is not int
                or obj.get("discount_amount", 0) != 0
                or ("app_time" in obj and obj["app_time"] != intent["parameters"]["app_time"])
                or ("app_user" in obj and obj["app_user"] != intent["parameters"]["app_user"])
            ):
                raise ProtocolError("ZALOPAY_CALLBACK_MISMATCH")
            transaction = zalo_transaction(obj.get("zp_trans_id"))
            source, event_id = "ZALOPAY_CALLBACK", f"{binding.identity[:32]}:{transaction}"
        self._apply(
            db,
            binding,
            payment=payment,
            transaction=transaction,
            source=source,
            method=CALLBACK_METHOD,
            event_id=event_id,
        )

    def query_payment_status(
        self,
        db: Session,
        *,
        payment_id: str,
        actor: str = "MERCHANT",
    ) -> PaymentObservation:
        if actor not in {"MERCHANT", "COMMERCE_WORKER"}:
            raise _error("Invalid hosted query actor")
        order, payment = _lock(db, payment_id)
        binding = self._matches(payment)
        self._assert_shared_world(db, order, binding)
        shared = binding.credential_scope == SHARED_SCOPE
        product_shared = shared and get_settings().payment_product_demo_enabled
        method = SHARED_METHOD if shared else QUERY_METHOD
        now = datetime.now(UTC)
        intent = payment.hosted_create or {}
        remote = payment.remote_checkout_ref or (
            payment.provider_ref if binding.provider == ZALOPAY else ""
        )
        if (
            not binding.query
            or not remote
            or not intent.get("dispatches")
            or payment.status not in PENDING
            or now - _time(payment.created_at) >= QUERY_WINDOW
            or (payment.querydr_exhausted and payment.querydr_next_attempt_at is None)
            or (
                product_shared
                and payment.querydr_next_attempt_at
                and _time(payment.querydr_next_attempt_at) > now
            )
            or (payment.querydr_locked_until and _time(payment.querydr_locked_until) > now)
        ):
            raise _error("Hosted payment query unavailable or not yet eligible")
        parameters = intent["parameters"]
        if shared and (
            payment.amount_vnd != order.total_vnd
            or order.payment_method != payment.provider
            or order.merchant_id != payment.merchant_id
            or order.commerce_session_id != payment.commerce_session_id
            or _fingerprint(parameters) != intent.get("digest")
            or parameters.get("app_trans_id") != payment.provider_ref
            or parameters.get("app_id") != int(binding.account)
        ):
            raise _error("Hosted query intent or order scope mismatch")
        last_attempt = db.scalar(
            select(func.max(PaymentQueryAttempt.created_at)).where(
                PaymentQueryAttempt.payment_id == payment.id,
                PaymentQueryAttempt.command == "hosted-query",
            )
        )
        due = _next_query_checkpoint(
            binding.provider,
            parameters,
            after=_time(last_attempt) if last_attempt else None,
            product_shared=product_shared,
        )
        if due is None or due > now:
            # Normalize legacy rows, including those whose old budget expired too early.
            payment.querydr_next_attempt_at = due
            payment.querydr_exhausted = due is None
            db.commit()
            raise _error("Hosted payment query unavailable or not yet eligible")
        if product_shared:
            if not db.scalar(
                select(func.pg_try_advisory_xact_lock(PRODUCT_SHARED_QUERY_ADMISSION))
            ):
                raise _error("Shared provider query capacity is busy", 429)
            recent = (
                db.scalar(
                    select(func.count())
                    .select_from(PaymentQueryAttempt)
                    .where(
                        PaymentQueryAttempt.provider == ZALOPAY,
                        PaymentQueryAttempt.command == "hosted-query",
                        PaymentQueryAttempt.observation_provenance == SHARED_SCOPE,
                        PaymentQueryAttempt.created_at > now - QUERY_MIN_INTERVAL,
                    )
                )
                or 0
            )
            if recent >= PRODUCT_SHARED_REQUESTS_PER_MINUTE:
                payment.querydr_next_attempt_at = now + QUERY_MIN_INTERVAL
                db.commit()
                raise _error("Shared provider query capacity exhausted", 429)
        token = uuid.uuid4().hex
        payment.querydr_claim_token = token
        payment.querydr_claimed_by = actor
        payment.querydr_locked_until = now + CLAIM_TTL
        payment.querydr_next_attempt_at = _next_query_checkpoint(
            binding.provider, parameters, after=now, product_shared=product_shared
        )
        payment.querydr_exhausted = payment.querydr_next_attempt_at is None
        attempt_id, ref, amount = "PQA-" + token, payment.provider_ref, payment.amount_vnd
        db.add(
            PaymentQueryAttempt(
                id=attempt_id,
                payment_id=payment.id,
                order_id=payment.order_id,
                merchant_id=payment.merchant_id,
                provider=binding.provider,
                request_id=token,
                command="hosted-query",
                observation_provenance=SHARED_SCOPE if shared else binding.provider,
                response_json={"actor": actor, "credential_scope": binding.credential_scope},
                error_message="IN_FLIGHT",
                created_at=now,
            )
        )
        db.commit()
        result = None
        error = None
        try:
            result = HostedClient(binding, self.transport).query(ref, remote, amount)
            if result.transaction:
                observed_payment = db.get(Payment, payment_id)
                if observed_payment is None:
                    raise _error("Hosted payment not found", 404)
                self._apply(
                    db,
                    binding,
                    payment=observed_payment,
                    transaction=result.transaction,
                    source=SHARED_QUERY_SOURCE if shared else SOURCES[binding.provider][0],
                    method=method,
                    lease=token,
                )
        except ProtocolError as exc:
            error = str(exc)
            db.rollback()
        except CommerceError:
            error = "LOCAL_BINDING_OR_LEASE_CONFLICT"
            db.rollback()
        _, payment = _lock(db, payment_id)
        attempt = db.get(PaymentQueryAttempt, attempt_id)
        if attempt is not None:
            attempt.error_message = error
            attempt.http_status = 200 if result is not None else None
            attempt.provider_response_code = result.code if result else None
            attempt.mapped_payment_status = (
                PaymentStatus.SUCCEEDED.value
                if result and result.transaction and not error
                else PaymentStatus.UNKNOWN.value
            )
            attempt.response_json = (attempt.response_json or {}) | (
                {"verification_method": method, **result.query_evidence} if result else {}
            )
        if payment.querydr_claim_token == token:
            payment.querydr_claim_token = None
            payment.querydr_claimed_by = None
            payment.querydr_locked_until = None
        db.commit()
        return build_payment_observation(db, payment=payment)

    def get_authoritative_observation(self, db: Session, *, payment_id: str) -> PaymentObservation:
        payment = db.get(Payment, payment_id)
        if payment is None or payment.provider != self.provider_name:
            raise _error("Hosted payment not found", 404)
        return build_payment_observation(db, payment=payment)

    def verify_provider_signature(self, *, payload: dict[str, Any], signature: str | None) -> bool:
        # The inherited dictionary verifier is intentionally unavailable for raw-byte protocols.
        return False

    def request_refund(
        self,
        db: Session,
        *,
        refund_request: RefundRequest,
        idempotency_key: str,
        operator_id: str = "merchant_operator",
        client_ip: str = "127.0.0.1",
    ) -> RefundTransaction:
        raise _error("Hosted sandbox refunds are disabled", 503)

    def query_refund_status(self, db: Session, *, refund_txn_id: str) -> RefundTransaction:
        raise _error("Hosted sandbox refunds are disabled", 503)


def reconcile_hosted_payments(db: Session, *, limit: int = 5) -> int:
    now = datetime.now(UTC)
    scopes = []
    for provider in sorted(HOSTED_SANDBOX_PROVIDERS):
        binding = HostedSandboxAdapter(provider).binding
        if binding is None or not binding.query:
            continue
        eligible = (
            Payment.remote_checkout_ref.is_not(None)
            if provider == STRIPE
            else Payment.created_at <= now
            if binding.credential_scope == SHARED_SCOPE
            and get_settings().payment_product_demo_enabled
            else Payment.created_at <= now - timedelta(minutes=15)
        )
        scopes.append(
            and_(
                Payment.provider == provider,
                Payment.provider_environment == provider,
                Payment.merchant_id == binding.merchant_id,
                Payment.provider_binding_id == binding.identity,
                eligible,
            )
        )
    if not scopes:
        return 0
    rows = db.execute(
        select(Payment.id, Payment.provider)
        .where(
            or_(*scopes),
            Payment.status.in_(PENDING),
            Payment.querydr_next_attempt_at <= now,
            Payment.created_at > now - QUERY_WINDOW,
            or_(Payment.querydr_locked_until.is_(None), Payment.querydr_locked_until <= now),
        )
        .order_by(Payment.querydr_next_attempt_at)
        .limit(limit)
    ).all()
    db.commit()
    count = 0
    for payment_id, provider in rows:
        try:
            HostedSandboxAdapter(provider).query_payment_status(
                db, payment_id=payment_id, actor="COMMERCE_WORKER"
            )
            count += 1
        except CommerceError:
            db.rollback()
    return count
