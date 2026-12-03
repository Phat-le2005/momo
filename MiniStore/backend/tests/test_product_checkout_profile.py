"""Product checkout capability and mutation boundaries on Commerce PostgreSQL."""

from urllib.parse import parse_qs

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from test_commerce_acceptance import _create_guest_headers
from test_hosted_sandbox import ACCOUNT, _settings, _transport

from app.core.config import CommerceSettings, get_settings
from app.db.session import get_sessionmaker
from app.models.entities import CommerceEvent, InventoryReservation, Order, Payment
from app.payments.hosted_protocol import STRIPE, ZALOPAY
from app.payments.registry import list_payment_methods
from app.services.seed import DEFAULT_MERCHANT_ID


def _product(monkeypatch):
    for key, value in {
        "PRODUCT_PAYMENT_PROFILE": "true",
        "SOURCE_MODE": "SANDBOX",
        "ENABLE_MOCK_PAYMENT_TEST_API": "false",
        "CHAOS_ENABLED": "false",
    }.items():
        monkeypatch.setenv("COMMERCE_" + key, value)
    get_settings.cache_clear()


def _methods(client):
    data = client.get("/api/v1/store/bootstrap").json()
    assert data["payment_context"] == {
        "profile": "PRODUCT_TEST",
        "data_source_mode": "SANDBOX",
        "customer_test_controls": False,
    }
    return {method["id"] for method in data["payment_methods"] if method["available"]}


def _counts():
    with get_sessionmaker()() as db:
        return tuple(
            db.scalar(select(func.count()).select_from(model))
            for model in (Order, Payment, InventoryReservation, CommerceEvent)
        )


def _post(client, headers, key, method=None):
    body = {
        "recipient_name": "Khách kiểm thử",
        "recipient_phone": "0901234567",
        "shipping_address": "Synthetic fixture address",
        "direct_items": [{"variant_id": "VAR-FASH-01-M", "quantity": 1}],
    }
    if method is not None:
        body["payment_method"] = method
    return client.post(
        "/api/v1/store/checkout",
        headers=headers | {"X-Idempotency-Key": key},
        json=body,
    )


def test_product_profile_has_no_local_test_mutations_or_fallback(client, monkeypatch):
    headers = _create_guest_headers(client)
    legacy_order = _post(client, headers, "legacy-product-profile", "LOCAL_MOCK")
    assert legacy_order.status_code == 201
    order_id = legacy_order.json()["order"]["id"]
    _product(monkeypatch)

    assert _methods(client) == set()
    assert (
        client.post(
            "/api/v1/store/cart/items",
            headers=headers,
            json={"variant_id": "VAR-FASH-01-M", "quantity": 1},
        ).status_code
        == 200
    )
    cart = client.get("/api/v1/store/cart", headers=headers).json()
    assert cart["items"]
    before = _counts()
    for method, status in [(None, 403), ("LOCAL_MOCK", 403), (STRIPE, 503), (ZALOPAY, 503)]:
        response = _post(client, headers, "unavailable-product-profile", method)
        assert response.status_code == status, response.json()
    assert client.get("/api/v1/store/cart", headers=headers).json() == cart
    assert _counts() == before
    replay = _post(client, headers, "legacy-product-profile", "LOCAL_MOCK")
    assert replay.status_code == 200
    assert replay.json()["order"]["id"] == order_id
    assert client.post(
        f"/api/v1/store/orders/{order_id}/mock-pay",
        headers=headers,
        json={"outcome": "SUCCEEDED"},
    ).status_code in {403, 404}
    assert _counts() == before


def test_product_capability_requires_owned_checkout_and_query(client, monkeypatch):
    _settings(monkeypatch)
    _product(monkeypatch)
    assert _methods(client) == {STRIPE, ZALOPAY}
    assert not any(method["available"] for method in list_payment_methods("OTHER_MERCHANT"))
    monkeypatch.setenv("COMMERCE_ZALOPAY_QUERY_ENABLED", "false")
    get_settings.cache_clear()
    assert _methods(client) == {STRIPE}
    headers = _create_guest_headers(client)
    before = _counts()
    assert _post(client, headers, "no-zalo-query", ZALOPAY).status_code == 503
    assert _counts() == before
    monkeypatch.setenv("COMMERCE_HOSTED_SANDBOX_MERCHANT_ID", "OTHER_MERCHANT")
    get_settings.cache_clear()
    assert _methods(client) == set()
    assert _post(client, headers, "wrong-stripe-merchant", STRIPE).status_code == 503
    assert _counts() == before


def test_production_product_profile_requires_stripe_test_credentials_and_https_signing(monkeypatch):
    config = {
        "app_env": "production",
        "product_payment_profile": True,
        "source_mode": "SANDBOX",
        "enable_mock_payment_test_api": False,
        "recovery_write_enabled": False,
        "vnpay_querydr_enabled": False,
        "auth_secret": "a" * 32,
        "service_api_key": "b" * 32,
        "mock_provider_secret": "c" * 32,
        "test_merchant_password": "d" * 32,
        "stripe_checkout_enabled": True,
        "stripe_query_enabled": True,
        "stripe_account_id": ACCOUNT,
        "stripe_secret_key": "sk_test_" + "e" * 32,
        "hosted_sandbox_merchant_id": DEFAULT_MERCHANT_ID,
        "hosted_sandbox_return_origin": "https://shop.example.test",
    }
    settings = CommerceSettings.model_validate(config)
    monkeypatch.setattr("app.payments.registry.get_settings", lambda: settings)
    methods = list_payment_methods(DEFAULT_MERCHANT_ID)
    assert [(method["id"], method["available"]) for method in methods] == [(STRIPE, True)]

    for override in (
        {"stripe_secret_key": "sk_" + "live_" + "e" * 32},
        {"vnpay_enabled": True},
        {"vnpay_querydr_enabled": True},
        {"zalopay_query_enabled": True},
        {"stripe_query_enabled": False},
        {"stripe_callback_enabled": True},
        {"stripe_callback_enabled": True, "stripe_webhook_secret": "whsec_fixture"},
    ):
        with pytest.raises(ValidationError):
            CommerceSettings.model_validate(config | override)
    webhook_settings = CommerceSettings.model_validate(
        config | {"stripe_callback_enabled": True, "stripe_webhook_secret": "whsec_" + "f" * 32}
    )
    assert webhook_settings.stripe_callback_enabled


def test_product_replays_checkout_without_redispatch(client, monkeypatch):
    _settings(monkeypatch)
    _product(monkeypatch)
    assert get_settings().hosted_sandbox_merchant_id == DEFAULT_MERCHANT_ID
    headers = _create_guest_headers(client)
    requests = []

    def fixture(request):
        requests.append(request.url.path)
        if request.url.path == "/v1/account":
            return httpx.Response(200, json={"id": ACCOUNT})
        fields = parse_qs(request.content.decode())
        ref = fields["client_reference_id"][0]
        amount = int(fields["line_items[0][price_data][unit_amount]"][0])
        return httpx.Response(
            200,
            json={
                "id": "cs_test_prpefixture",
                "url": "https://checkout.stripe.com/c/pay/cs_test_prpefixture",
                "metadata": {"attempt_ref": ref},
                "client_reference_id": ref,
                "payment_intent": "pi_prpefixture",
                "mode": "payment",
                "livemode": False,
                "currency": "vnd",
                "amount_total": amount,
            },
        )

    monkeypatch.setattr(
        "app.payments.hosted.HostedClient", lambda binding, _: _transport(binding, fixture)
    )
    create = _post(client, headers, "product-stripe-fixture", STRIPE)
    assert create.status_code == 201, create.json()
    before = _counts()
    monkeypatch.setenv("COMMERCE_STRIPE_CHECKOUT_ENABLED", "false")
    get_settings.cache_clear()
    assert STRIPE not in _methods(client)
    replay = _post(client, headers, "product-stripe-fixture", STRIPE)
    assert replay.status_code == 200, replay.json()
    assert replay.json()["payment"]["id"] == create.json()["payment"]["id"]
    assert requests == ["/v1/account", "/v1/checkout/sessions"]
    assert _counts() == before


def test_product_configuration_fails_closed_without_disabling_test_mutations():
    with pytest.raises(ValidationError, match="Product payments require Sandbox"):
        CommerceSettings(product_payment_profile=True)
