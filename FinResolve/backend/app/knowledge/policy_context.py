"""Translate already-authorized business observations into policy scope."""

from __future__ import annotations

from typing import Any

from app.ai_core.schemas import IntentCategory
from app.connectors.commerce import is_verified_hosted_payment
from app.knowledge.policy_lookup import PolicyContext
from app.knowledge.policy_registry import Operation


def operation_for_case(case_type: str, *, intent: IntentCategory) -> Operation:
    """Use the runtime's business intent to select advice; scope is bound separately."""
    if intent == IntentCategory.REFUND_DISPUTE:
        return "REFUND_REVIEW"
    if intent == IntentCategory.INVENTORY_OR_FULFILLMENT:
        return "INVENTORY_REVIEW"
    if intent == IntentCategory.GENERAL_EXCEPTION:
        if case_type in {"REFUND", "REFUND_DISPUTE", "REFUND_REQUEST", "REFUND_RISK"}:
            return "REFUND_REVIEW"
        if case_type in {"INVENTORY", "INVENTORY_OR_FULFILLMENT"}:
            return "INVENTORY_REVIEW"
    return "PAYMENT_VERIFY"


def context_from_payment(
    *,
    operation: Operation,
    simulator: bool,
    order: dict[str, Any] | None = None,
    payment: dict[str, Any] | None = None,
    query_enabled: bool | None = None,
) -> PolicyContext:
    order = order or {}
    payment = payment or {}
    order_id = order.get("order_id") or order.get("id")
    if not order_id or payment.get("order_id") != order_id:
        payment = {}
    if order.get("merchant_id") and payment.get("merchant_id") != order["merchant_id"]:
        payment = {}
    provider = payment.get("provider")
    environment = payment.get("provider_environment")
    facts = {
        "order_status": order.get("status"),
        "payment_status": payment.get("status"),
    }
    if simulator or (provider == "LOCAL_MOCK" and environment == "LOCAL_MOCK"):
        return PolicyContext(
            operation=operation,
            payment_provider="LOCAL_MOCK",
            environment="LOCAL_MOCK",
            facts={**facts, "verified_payment": payment.get("authoritative_success")},
        )
    if provider == "VNPAY_SANDBOX" and environment == "VNPAY_SANDBOX":
        return PolicyContext(
            operation=operation,
            payment_provider="VNPAY",
            product="PAY_2_1_0",
            environment="VNPAY_SANDBOX",
            query_enabled=query_enabled,
            facts={
                **facts,
                "signature_valid": payment.get("signature_verified"),
                "verified_payment": payment.get("signature_verified") is True
                and payment.get("status") == "SUCCEEDED"
                and payment.get("observation_source") in {"VNPAY_IPN", "VNPAY_QUERYDR"},
            },
        )
    if provider == environment and provider in ("STRIPE_SANDBOX", "ZALOPAY_SANDBOX"):
        return PolicyContext(
            operation=operation,
            payment_provider="STRIPE" if provider == "STRIPE_SANDBOX" else "ZALOPAY",
            product="V2_CHECKOUT" if provider == "ZALOPAY_SANDBOX" else None,
            environment=provider,
            query_enabled=query_enabled,
            facts={**facts, "verified_payment": is_verified_hosted_payment(payment)},
        )
    return PolicyContext(operation=operation, facts=facts)
