"""Integrated controlled payment demo with an offline transport."""

import base64
import hashlib
import json

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import select
from test_commerce_acceptance import _merchant_headers, _service_headers
from test_hosted_sandbox import K1, K2, _checkout, _settings, _transport, query_clock  # noqa: F401
from test_zalopay_shared_sandbox import PAID, SETTINGS

from app.core.config import CommerceSettings, get_settings
from app.db.session import get_sessionmaker
from app.models.entities import CommerceEvent, EventOutbox, Inventory, Order, Payment
from app.payments.hosted import reconcile_hosted_payments
from app.payments.hosted_protocol import SHARED_SCOPE, STRIPE, ZALOPAY, mac
from app.services.sync import sync_confirmed_payments_to_orders


@pytest.fixture
def admitted_demo(monkeypatch):
    _settings(monkeypatch)
    password = "synthetic-admission-fixture-" * 2
    values = SETTINGS | {
        "PAYMENT_PRODUCT_DEMO_ENABLED": "true",
        "PAYMENT_PRODUCT_DEMO_PASSWORD": password,
        "PRODUCT_PAYMENT_PROFILE": "true",
        "HOSTED_SANDBOX_RETURN_ORIGIN": "https://shop.example.test",
        "ZALOPAY_SHARED_DEMO_ENABLED": "false",
        "ZALOPAY_CALLBACK_ENABLED": "false",
        "ZALOPAY_CALLBACK_URL": "",
        "ZALOPAY_KEY2": K2,
    }
    for name, value in values.items():
        monkeypatch.setenv(f"COMMERCE_{name}", value)
    monkeypatch.setattr(
        "app.payments.hosted_protocol.SHARED_KEY1_SHA256", hashlib.sha256(K1.encode()).hexdigest()
    )
    monkeypatch.setattr(
        "app.payments.hosted_protocol.SHARED_KEY2_SHA256", hashlib.sha256(K2.encode()).hexdigest()
    )
    get_settings.cache_clear()
    yield {"Authorization": "Basic " + base64.b64encode(f"demo:{password}".encode()).decode()}
    get_settings.cache_clear()
    return password


def test_product_shared_configuration_fail_closed(admitted_demo):
    settings = get_settings()
    assert settings.payment_product_demo_enabled
    for patch in (
        {"payment_product_demo_enabled": False},
        {"zalopay_callback_enabled": True},
        {"zalopay_key2": "different-key"},
        {"stripe_checkout_enabled": False, "zalopay_key1": "different-key"},
        {"recovery_write_enabled": True},
        {"database_url": "postgresql+psycopg://test@localhost/existing_shop"},
    ):
        with pytest.raises(ValidationError):
            CommerceSettings(**patch)


def test_dual_demo_shared_query_once_scoped(client, admitted_demo, monkeypatch, query_clock):  # noqa: F811
    methods = client.get("/api/v1/store/bootstrap").json()["payment_methods"]
    assert {x["id"] for x in methods if x["available"]} == {STRIPE, ZALOPAY}
    guest_path = "/api/v1/store/customers/guest"
    guest_data = {"display_name": "Not persisted", "phone": "0777777777"}
    assert client.get("/api/v1/store/demo-access").status_code == 401
    assert client.get("/api/v1/store/demo-access", headers=admitted_demo).status_code == 204
    assert client.post(guest_path, json=guest_data).status_code == 401
    guest = client.post(guest_path, json=guest_data, headers=admitted_demo).json()
    assert guest["display_name"] != guest_data["display_name"]
    shopper = admitted_demo | {"X-Customer-Token": guest["session_token"]}
    merchant = _merchant_headers(client)
    service = _service_headers()
    requests = []

    def mock(request):
        requests.append(request.url.path)
        body = json.loads(request.content)
        if request.url.path == "/v2/create":
            assert body["app_id"] == 2554
            assert "callback_url" not in body
            return httpx.Response(
                200,
                json={
                    "return_code": 1,
                    "sub_return_code": 1,
                    "order_url": "https://qcgateway.zalopay.vn/openinapp?order=test",
                },
            )
        return httpx.Response(200, json=PAID | {"amount": amount})

    monkeypatch.setattr(
        "app.payments.hosted.HostedClient", lambda binding, *_: _transport(binding, mock)
    )
    blocked = _checkout(client, ZALOPAY, {"X-Customer-Token": guest["session_token"]}, "no-basic")
    assert blocked.status_code == 401
    created = _checkout(client, ZALOPAY, shopper, "product-shared")
    assert created.status_code == 201, created.text
    record = created.json()["payment"]
    amount, pid, oid = record["amount_vnd"], record["id"], record["order_id"]
    for _ in range(3):
        read = client.get(f"/api/v1/store/orders/{oid}/hosted-payment?status=1", headers=shopper)
        assert read.json()["payment"]["status"] == "PENDING"
    assert requests == ["/v2/create"]
    callback = json.dumps(
        {"app_id": 2554, "app_trans_id": record["provider_ref"], "amount": amount}
    )
    rejected = client.post(
        "/api/v1/payments/zalopay/callback",
        json={"type": 1, "data": callback, "mac": mac(K2, callback)},
    )
    assert rejected.json()["return_code"] != 1
    with get_sessionmaker()() as db:
        assert reconcile_hosted_payments(db) == 0
        variant = db.scalar(select(Inventory).where(Inventory.variant_id == "VAR-FASH-01-M"))
        stock_before = variant.on_hand_qty
    query_clock(2)
    with get_sessionmaker()() as db:
        assert reconcile_hosted_payments(db) == 1
        assert sync_confirmed_payments_to_orders(db) == 1
        assert sync_confirmed_payments_to_orders(db) == 0
        assert reconcile_hosted_payments(db) == 0
        assert db.get(Payment, pid).credential_scope == SHARED_SCOPE
        order = db.get(Order, oid)
        assert order.status == "CONFIRMED" and order.recipient_phone == "0900000000"
        assert (
            db.scalar(select(Inventory).where(Inventory.variant_id == "VAR-FASH-01-M")).on_hand_qty
            == stock_before - 1
        )
        events = db.execute(
            select(CommerceEvent, EventOutbox)
            .join(EventOutbox, EventOutbox.commerce_event_id == CommerceEvent.id)
            .where(CommerceEvent.order_id == oid)
        ).all()
        assert events and all(
            row.source_mode == SHARED_SCOPE and not outbox.finresolve_mapped_type
            for row, outbox in events
        )
    assert requests == ["/v2/create", "/v2/query"]
    payment = client.get(f"/api/v1/service/payments/{pid}", headers=service).json()
    assert payment["demo_query_verified"] is True
    assert payment["authoritative_success"] is False and payment["authority_verified"] is False
    assert (
        client.get(f"/api/v1/merchant/payments/{pid}/query-history", headers=merchant).status_code
        == 200
    )


def test_ec2_production_opt_in_preserves_provider_binding(admitted_demo):
    from app.payments.hosted_protocol import configured_binding

    settings = CommerceSettings(
        app_env="production",
        database_url="postgresql+psycopg://fixture@localhost/finshop_payment_demo",
        auth_secret="fixture-auth-" * 4,
        service_api_key="fixture-read-" * 4,
        mock_provider_secret="fixture-mock-" * 4,
        test_merchant_password="fixture-merchant-" * 2,
        vnpay_querydr_enabled=False,
        stripe_callback_transport="SANDBOX_HTTPS",
    )
    assert settings.browser_cookie_only and not settings.production_stripe_only
    stripe = configured_binding(settings, STRIPE)
    zalo = configured_binding(settings, ZALOPAY)
    assert stripe is not None and stripe.checkout and stripe.callback
    assert zalo is not None and zalo.checkout and zalo.query and not zalo.callback
