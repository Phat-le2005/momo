"""Server-side Payment Provider Registry for FinShop LIVE.

Enforces explicit provider selection (`LOCAL_MOCK` vs `VNPAY_SANDBOX`), capability checks,
and strict isolation so VNPAY failures NEVER silently fall back to LOCAL_MOCK.
"""

from __future__ import annotations

from typing import Any

from app.core.config import get_settings
from app.core.errors import CommerceError, ErrorCode
from app.models.enums import HOSTED_SANDBOX_PROVIDERS, PaymentProvider
from app.payments.adapter import PaymentAdapter
from app.payments.hosted import HostedSandboxAdapter
from app.payments.hosted_protocol import (
    OWNED_SCOPE,
    SHARED_SCOPE,
    STRIPE,
    ZALOPAY,
    configured_binding,
)
from app.payments.mock import MockPaymentAdapter
from app.payments.vnpay.adapter import VNPaySandboxAdapter
from app.payments.vnpay.client import VNPayHttpClient


def get_payment_adapter(
    provider: str,
    *,
    vnpay_http_client: VNPayHttpClient | None = None,
) -> PaymentAdapter:
    """Resolve the authoritative PaymentAdapter for a validated provider name."""
    norm = provider.strip().upper()
    if norm == PaymentProvider.LOCAL_MOCK.value:
        return MockPaymentAdapter()
    if norm == PaymentProvider.VNPAY_SANDBOX.value:
        return VNPaySandboxAdapter(http_client=vnpay_http_client)
    if norm in HOSTED_SANDBOX_PROVIDERS:
        return HostedSandboxAdapter(norm)
    raise CommerceError(
        ErrorCode.BAD_REQUEST,
        "Unsupported payment provider.",
        status_code=400,
    )


_METHOD_LABELS = {
    PaymentProvider.LOCAL_MOCK.value: ("Thanh toán mô phỏng nội bộ", "INTERNAL"),
    PaymentProvider.VNPAY_SANDBOX.value: ("VNPAY", "HOSTED"),
    STRIPE: ("Thẻ qua Stripe", "CARD"),
    ZALOPAY: ("ZaloPay", "HOSTED"),
}


def payment_context() -> dict[str, str | bool]:
    settings = get_settings()
    profile = (
        "PRODUCT_TEST"
        if settings.product_payment_profile
        else "SHARED_TEST"
        if settings.zalopay_shared_demo_enabled
        else "INTERNAL"
    )
    return {
        "profile": profile,
        "data_source_mode": settings.source_mode,
        "customer_test_controls": settings.customer_mock_payment_available,
        **({"controlled_demo": True} if settings.payment_product_demo_enabled else {}),
    }


def _checkout_disabled(provider: str) -> bool:
    settings = get_settings()
    return (
        (settings.production_stripe_only and provider != STRIPE)
        or (settings.vnpay_only_checkout and provider != PaymentProvider.VNPAY_SANDBOX.value)
        or (settings.zalopay_shared_demo_enabled and provider != ZALOPAY)
        or (settings.product_payment_profile and provider not in HOSTED_SANDBOX_PROVIDERS)
        or (
            provider == PaymentProvider.LOCAL_MOCK.value
            and not settings.customer_mock_payment_available
        )
    )


def _checkout_availability(provider: str, merchant_id: str | None) -> tuple[bool, str | None]:
    settings = get_settings()
    if provider == PaymentProvider.LOCAL_MOCK.value:
        return not _checkout_disabled(provider), None
    if provider == PaymentProvider.VNPAY_SANDBOX.value:
        return not _checkout_disabled(provider) and settings.is_vnpay_configured, OWNED_SCOPE
    binding = configured_binding(settings, provider)
    if not binding:
        return False, None
    available = (
        binding.checkout
        and binding.merchant_id == merchant_id
        and (
            not settings.product_payment_profile
            or (
                binding.query
                and (
                    binding.credential_scope == OWNED_SCOPE
                    or settings.payment_product_demo_enabled
                    and binding.credential_scope == SHARED_SCOPE
                )
            )
        )
    )
    return available and not _checkout_disabled(provider), binding.credential_scope


def require_checkout_method(provider: str, merchant_id: str) -> None:
    # Only new attempts are subject to these checks. An exact idempotent replay
    # can still return its own stored order without dispatching a new payment.
    if _checkout_disabled(provider):
        raise CommerceError(
            ErrorCode.FORBIDDEN,
            "Phương thức thanh toán không được bật trong môi trường này.",
            status_code=403,
        )
    available, _ = _checkout_availability(provider, merchant_id)
    if not available:
        reason = "VNPAY_NOT_CONFIGURED: " if provider == PaymentProvider.VNPAY_SANDBOX.value else ""
        raise CommerceError(
            ErrorCode.BAD_REQUEST,
            reason + "Phương thức thanh toán hiện chưa khả dụng.",
            status_code=503,
        )


def list_payment_methods(merchant_id: str | None = None) -> list[dict[str, Any]]:
    """Publish the same local capability that gates a new checkout."""
    settings = get_settings()
    methods: list[dict[str, Any]] = []
    for provider, (label, kind) in _METHOD_LABELS.items():
        if settings.production_stripe_only and provider != STRIPE:
            continue
        if settings.vnpay_only_checkout and provider in HOSTED_SANDBOX_PROVIDERS:
            continue
        available, scope = _checkout_availability(provider, merchant_id)
        is_mock = provider == PaymentProvider.LOCAL_MOCK.value
        methods.append(
            {
                "id": provider,
                "label_vi": label,
                "kind": kind,
                "available": available,
                "is_mock": is_mock,
                "supports_redirect": available and not is_mock,
                "credential_scope": scope,
                "refund_enabled": (
                    available
                    and provider == PaymentProvider.VNPAY_SANDBOX.value
                    and settings.vnpay_refund_enabled
                ),
                "test_payment": True,
            }
        )
    return methods
