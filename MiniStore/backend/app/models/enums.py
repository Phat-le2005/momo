"""Domain enumerations and state machines for FinShop LIVE Commerce."""

from __future__ import annotations

from enum import StrEnum


class OrderStatus(StrEnum):
    PENDING_PAYMENT = "PENDING_PAYMENT"
    CONFIRMED = "CONFIRMED"
    PROCESSING = "PROCESSING"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


class ReconciliationStatus(StrEnum):
    NONE = "NONE"
    RECONCILIATION_REQUIRED = "RECONCILIATION_REQUIRED"
    RESOLVED = "RESOLVED"


class PaymentProvider(StrEnum):
    LOCAL_MOCK = "LOCAL_MOCK"
    VNPAY_SANDBOX = "VNPAY_SANDBOX"
    STRIPE_SANDBOX = "STRIPE_SANDBOX"
    ZALOPAY_SANDBOX = "ZALOPAY_SANDBOX"


class ObservationProvenance(StrEnum):
    LOCAL_MOCK = "LOCAL_MOCK"
    TEST_FIXTURE = "TEST_FIXTURE"
    VNPAY_SANDBOX = "VNPAY_SANDBOX"
    STRIPE_SANDBOX = "STRIPE_SANDBOX"
    ZALOPAY_SANDBOX = "ZALOPAY_SANDBOX"


HOSTED_SANDBOX_PROVIDERS = frozenset(
    {PaymentProvider.STRIPE_SANDBOX.value, PaymentProvider.ZALOPAY_SANDBOX.value}
)


class PaymentStatus(StrEnum):
    INITIATED = "INITIATED"
    PENDING = "PENDING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"
    PARTIALLY_REFUNDED = "PARTIALLY_REFUNDED"
    REFUNDED = "REFUNDED"


class ReservationStatus(StrEnum):
    ACTIVE = "ACTIVE"
    CONFIRMED = "CONFIRMED"
    RELEASED = "RELEASED"
    EXPIRED = "EXPIRED"


class RefundRequestStatus(StrEnum):
    REQUESTED = "REQUESTED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class RefundTransactionStatus(StrEnum):
    PENDING = "PENDING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


class VoucherDiscountType(StrEnum):
    FIXED_VND = "FIXED_VND"
    PERCENT = "PERCENT"


class LiveSessionStatus(StrEnum):
    SCHEDULED = "SCHEDULED"
    LIVE = "LIVE"
    ENDED = "ENDED"


class ComplaintStatus(StrEnum):
    OPEN = "OPEN"
    UNDER_REVIEW = "UNDER_REVIEW"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"


class OutboxStatus(StrEnum):
    PENDING = "PENDING"
    DELIVERED = "DELIVERED"
    SKIPPED_UNSUPPORTED = "SKIPPED_UNSUPPORTED"
    DEAD_LETTER = "DEAD_LETTER"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    FAILED = "FAILED"


class OutboxFailureCategory(StrEnum):
    TRANSIENT = "TRANSIENT"
    PERMANENT_AUTH = "PERMANENT_AUTH"
    PERMANENT_CONTRACT = "PERMANENT_CONTRACT"
    STALE_WORLD = "STALE_WORLD"


# Validated Order state machine transitions
ORDER_TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.PENDING_PAYMENT: frozenset({OrderStatus.CONFIRMED, OrderStatus.CANCELLED}),
    OrderStatus.CONFIRMED: frozenset({OrderStatus.PROCESSING, OrderStatus.CANCELLED}),
    OrderStatus.PROCESSING: frozenset({OrderStatus.SHIPPED, OrderStatus.CANCELLED}),
    OrderStatus.SHIPPED: frozenset({OrderStatus.DELIVERED}),
    OrderStatus.DELIVERED: frozenset(),
    OrderStatus.CANCELLED: frozenset(),
}

# Validated Payment state machine transitions
PAYMENT_TRANSITIONS: dict[PaymentStatus, frozenset[PaymentStatus]] = {
    PaymentStatus.INITIATED: frozenset(
        {
            PaymentStatus.PENDING,
            PaymentStatus.SUCCEEDED,
            PaymentStatus.FAILED,
            PaymentStatus.UNKNOWN,
        }
    ),
    PaymentStatus.PENDING: frozenset(
        {PaymentStatus.SUCCEEDED, PaymentStatus.FAILED, PaymentStatus.UNKNOWN}
    ),
    PaymentStatus.UNKNOWN: frozenset({PaymentStatus.SUCCEEDED, PaymentStatus.FAILED}),
    PaymentStatus.SUCCEEDED: frozenset({PaymentStatus.PARTIALLY_REFUNDED, PaymentStatus.REFUNDED}),
    PaymentStatus.PARTIALLY_REFUNDED: frozenset(
        {PaymentStatus.PARTIALLY_REFUNDED, PaymentStatus.REFUNDED}
    ),
    PaymentStatus.FAILED: frozenset(),
    PaymentStatus.REFUNDED: frozenset(),
}


def can_transition_order(current: OrderStatus, target: OrderStatus) -> bool:
    return target in ORDER_TRANSITIONS.get(current, frozenset())


def can_transition_payment(current: PaymentStatus, target: PaymentStatus) -> bool:
    return target in PAYMENT_TRANSITIONS.get(current, frozenset())
