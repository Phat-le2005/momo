"""Shared query trust and lifecycle on the Commerce PostgreSQL fixture."""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from test_commerce_acceptance import _create_guest_headers, _merchant_headers, _service_headers
from test_hosted_sandbox import K1, K2, _checkout, _transport, query_clock  # noqa: F401

from app.core.config import CommerceSettings, get_settings
from app.db.session import get_sessionmaker
from app.models.entities import (
    CommerceEvent,
    EventOutbox,
    Inventory,
    InventoryReservation,
    Order,
    Payment,
    PaymentQueryAttempt,
    ProviderNotification,
)
from app.payments.hosted import reconcile_hosted_payments
from app.payments.hosted_protocol import (
    OWNED_SCOPE,
    SHARED_METHOD,
    SHARED_QUERY_SOURCE,
    SHARED_SCOPE,
    ZALOPAY,
    HostedBinding,
    HostedClient,
    ProtocolError,
    configured_binding,
    mac,
    shared_checkout_url,
    zalo_create_mac,
    zalo_query_mac,
)
from app.services.seed import DEFAULT_MERCHANT_ID
from app.services.sync import expire_stale_reservations, sync_confirmed_payments_to_orders

SETTINGS = {
    "SOURCE_MODE": "SANDBOX",
    "HOSTED_SANDBOX_MERCHANT_ID": DEFAULT_MERCHANT_ID,
    "ZALOPAY_SHARED_DEMO_ENABLED": "true",
    "ZALOPAY_CREDENTIAL_SCOPE": SHARED_SCOPE,
    "ZALOPAY_APP_ID": "2554",
    "ZALOPAY_KEY1": K1,
    "ZALOPAY_CHECKOUT_ENABLED": "true",
    "ZALOPAY_QUERY_ENABLED": "true",
    "RECOVERY_WRITE_ENABLED": "false",
    "ENABLE_MOCK_PAYMENT_TEST_API": "false",
    "SERVICE_WRITE_API_KEY": "",
    "COMMAND_AUTH_SIGNING_SECRET": "",
}


@pytest.fixture
def shared_settings(monkeypatch, clean_commerce_db):
    monkeypatch.setattr(
        "app.payments.hosted_protocol.SHARED_KEY1_SHA256", hashlib.sha256(K1.encode()).hexdigest()
    )
    for key, value in SETTINGS.items():
        monkeypatch.setenv(f"COMMERCE_{key}", value)
    get_settings.cache_clear()
    return get_settings()


def test_shared_configuration_gate(shared_settings, monkeypatch):
    binding = configured_binding(shared_settings, ZALOPAY)
    assert binding and binding.credential_scope == SHARED_SCOPE and not binding.callback
    assert (
        binding.identity
        != HostedBinding(
            ZALOPAY,
            binding.merchant_id,
            binding.account,
            K1,
            "",
            binding.return_origin,
            True,
            True,
            False,
            credential_scope=OWNED_SCOPE,
        ).identity
    )
    assert configured_binding(CommerceSettings(zalopay_app_id=2553), ZALOPAY) is None
    assert configured_binding(CommerceSettings(zalopay_key1="other"), ZALOPAY) is None
    for conf in (
        {"zalopay_shared_demo_enabled": False},
        {"app_env": "production"},
        {"public_gateway_enabled": True},
        {"zalopay_callback_enabled": True},
        {"database_url": "postgresql+psycopg://example/finshop_commerce"},
        {"finresolve_api_base_url": "http://ordinary-finresolve"},
        {"recovery_write_enabled": True},
    ):
        with pytest.raises(ValidationError):
            CommerceSettings(**conf)
    monkeypatch.setattr(
        "app.payments.hosted_protocol.PUBLIC_ZALOPAY_KEY_DIGESTS",
        {hashlib.sha256(K1.encode()).hexdigest()},
    )
    owned = CommerceSettings(
        zalopay_shared_demo_enabled=False,
        zalopay_credential_scope=OWNED_SCOPE,
        zalopay_app_id=456789,
        zalopay_key2="other",
    )
    assert configured_binding(owned, ZALOPAY) is None


@pytest.mark.parametrize(
    "url,valid",
    [
        ("https://qcgateway.zalopay.vn/openinapp?order=test", True),
        ("https://sbgateway.zalopay.vn/openinapp?order=test", True),
        ("https://qcgateway.zalopay.vn.evil.invalid/openinapp?order=test", False),
        ("https://qcgateway.zalopay.vn@evil.invalid/openinapp?order=test", False),
        ("https://qcgateway.zalopay.vn:443/openinapp?order=test", False),
        ("https://qcgateway.zalopay.vn/openinapp?order=test#x", False),
        ("https://qcgateway.zalopay.vn/redirect?order=test", False),
        ("https://qcgateway.zalopay.vn/openinapp?order=ab\\cd", False),
        ("https://qcgateway.zalopay.vn/openinapp?order=test\x01", False),
        ("http://qcgateway.zalopay.vn/openinapp?order=test", False),
    ],
)
def test_shared_strict_checkout_url(url, valid):
    assert shared_checkout_url(url) is valid


PAID = {
    "return_code": 1,
    "sub_return_code": 1,
    "is_processing": False,
    "amount": 50000,
    "discount_amount": 0,
    "zp_trans_id": 4611686018427387904,
}
REF = "261130_" + "a" * 32


@pytest.mark.parametrize(
    "overrides",
    [
        {"is_processing": 0},
        {"is_processing": True},
        {"amount": 50000.0},
        {"amount": 49999},
        {"discount_amount": 1},
        {"discount_amount": None},
        {"zp_trans_id": True},
        {"zp_trans_id": 2**63},
        {"sub_return_code": True},
        {"app_id": 2553},
        {"app_trans_id": "other"},
    ],
)
def test_shared_query_rejects_mismatch(shared_settings, overrides):
    binding = configured_binding(shared_settings, ZALOPAY)
    source = httpx.MockTransport(lambda _: httpx.Response(200, json=PAID | overrides))
    with pytest.raises(ProtocolError):
        HostedClient(binding, source).query(REF, REF, 50000)


def test_shared_query_success_and_expiry():
    binding = HostedBinding(
        ZALOPAY,
        DEFAULT_MERCHANT_ID,
        "2554",
        K1,
        "",
        "http://localhost:3100",
        True,
        True,
        False,
        credential_scope=SHARED_SCOPE,
    )

    def query(response: httpx.Response):
        def send(request):
            assert str(request.url) == "https://sb-openapi.zalopay.vn/v2/query"
            assert json.loads(request.content) == {
                "app_id": 2554,
                "app_trans_id": REF,
                "mac": zalo_query_mac(K1, "2554", REF),
            }
            return response

        return HostedClient(binding, httpx.MockTransport(send)).query(REF, REF, 50000)

    result = query(httpx.Response(200, json=PAID))
    assert result.transaction == str(PAID["zp_trans_id"])
    assert result.query_evidence["app_id_echo_present"] is False
    assert result.query_evidence["app_trans_id_echo_present"] is False
    expired = query(httpx.Response(200, json={"return_code": 2, "sub_return_code": -54}))
    assert expired.code == "-54" and expired.transaction is None
    for response in (
        httpx.Response(503),
        httpx.Response(200, content=b'{"amount":1,"amount":2}'),
        httpx.Response(
            200, json={key: value for key, value in PAID.items() if key != "discount_amount"}
        ),
    ):
        with pytest.raises(ProtocolError):
            query(response)


def test_shared_durable_race_authority_and_inventory(
    client,
    shared_settings,
    monkeypatch,
    query_clock,  # noqa: F811
):
    shopper = _create_guest_headers(client)
    merchant = _merchant_headers(client)
    service = _service_headers()
    dispatch_done = Event()
    allow_response = Event()
    requests = []

    def handler(request):
        body = json.loads(request.content)
        requests.append(request.url.path)
        if request.url.path == "/v2/create":
            assert body["app_id"] == 2554 and body["bank_code"] == ""
            assert "callback_url" not in body
            assert json.loads(body["embed_data"])["preferred_payment_method"] == [
                "international_card"
            ]
            assert body["mac"] == zalo_create_mac(K1, body)
            with get_sessionmaker()() as db:
                intent = db.scalar(
                    select(Payment).where(Payment.provider_ref == body["app_trans_id"])
                )
                assert intent.credential_scope == SHARED_SCOPE
                assert intent.hosted_create["dispatches"] == 1
                assert db.get(Order, intent.order_id).status == "PENDING_PAYMENT"
            return httpx.Response(
                200,
                json={
                    "return_code": 1,
                    "sub_return_code": 1,
                    "order_url": "https://qcgateway.zalopay.vn/openinapp?order=test",
                },
            )
        dispatch_done.set()
        assert allow_response.wait(10)
        return httpx.Response(200, json=PAID | {"amount": amount})

    def worker_query():
        with get_sessionmaker()() as db:
            return reconcile_hosted_payments(db)

    with patch(
        "app.payments.hosted.HostedClient", lambda binding, *_: _transport(binding, handler)
    ):
        created = _checkout(client, ZALOPAY, shopper, "shared-race")
        assert created.status_code == 201, created.text
        payment = created.json()["payment"]
        amount = payment["amount_vnd"]
        payment_id = payment["id"]
        path = f"/api/v1/merchant/payments/{payment_id}/observe"
        assert payment["credential_scope"] == SHARED_SCOPE and not payment["authority_verified"]
        assert client.post(path, headers=merchant).status_code == 409
        data = json.dumps(
            {"app_id": 2554, "app_trans_id": payment["provider_ref"], "amount": amount}
        )
        client.post(
            "/api/v1/payments/zalopay/callback",
            json={"type": 1, "data": data, "mac": mac(K2, data)},
        )
        query_clock(16)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(worker_query)
            try:
                assert dispatch_done.wait(10)
                assert client.post(path, headers=merchant).status_code == 409
            finally:
                allow_response.set()
            assert future.result(timeout=10) == 1
        assert requests == ["/v2/create", "/v2/query"]
        assert client.post(path, headers=merchant).status_code == 409

    readback = client.get(f"/api/v1/service/payments/{payment_id}", headers=service).json()
    assert readback["status"] == "SUCCEEDED"
    assert readback["demo_query_verified"] and not readback["authority_verified"]
    assert readback["verified_sources"] == [] and readback["demo_observation_sources"] == [
        SHARED_QUERY_SOURCE
    ]
    assert readback["authoritative_success"] is False
    assert readback["verification_method"] == SHARED_METHOD and not readback["signature_verified"]
    rejected = client.post(
        f"/api/v1/store/orders/{payment['order_id']}/refund-requests",
        headers=shopper,
        json={"requested_amount_vnd": 1000, "reason": "Fixture refund must stay disabled"},
    )
    assert rejected.status_code == 403
    assert client.get(
        f"/api/v1/service/payments/{payment_id}",
        headers=service | {"X-World-Epoch": "2"},
    ).status_code in {403, 404, 409}
    assert client.post(
        "/api/v1/service/recovery/execute",
        headers=service | {"X-Commerce-Write-Key": service["X-Commerce-Service-Key"]},
        json={},
    ).status_code in {401, 403}
    assert (
        client.post(
            f"/api/v1/merchant/orders/{payment['order_id']}/reconciliation/resolve",
            headers=merchant,
            json={"resolution_note": "Fixture Shared reconciliation"},
        ).status_code
        == 403
    )
    with monkeypatch.context() as disabled, get_sessionmaker()() as db:
        disabled.setenv("COMMERCE_ZALOPAY_SHARED_DEMO_ENABLED", "false")
        disabled.setenv("COMMERCE_ZALOPAY_CREDENTIAL_SCOPE", "NONE")
        get_settings.cache_clear()
        assert worker_query() == 0
        assert sync_confirmed_payments_to_orders(db) == 0
        assert not db.get(Payment, payment_id).is_synced_to_order
    get_settings.cache_clear()
    assert worker_query() == 0
    with get_sessionmaker()() as db:
        assert db.scalar(select(func.count(ProviderNotification.id))) == 0
        attempt = db.scalar(
            select(PaymentQueryAttempt).where(PaymentQueryAttempt.payment_id == payment_id)
        )
        assert attempt.response_json["actor"] == "COMMERCE_WORKER"
        assert attempt.mapped_payment_status == "SUCCEEDED"
        order = db.get(Order, payment["order_id"])
        reservation = db.scalar(
            select(InventoryReservation).where(InventoryReservation.order_id == order.id)
        )
        inventory = db.scalar(
            select(Inventory).where(Inventory.variant_id == reservation.variant_id)
        )
        version, on_hand = order.version, inventory.on_hand_qty
        with pytest.raises(DBAPIError), db.begin_nested():
            db.execute(
                text("UPDATE payments SET credential_scope='OWNED_SANDBOX' WHERE id=:id"),
                {"id": payment_id},
            )
        assert sync_confirmed_payments_to_orders(db) == 1
        assert order.status == "CONFIRMED" and order.version == version + 1
        assert inventory.on_hand_qty == on_hand - reservation.quantity
        assert reservation.status == "CONFIRMED" and sync_confirmed_payments_to_orders(db) == 0
        assert (
            db.scalar(
                select(func.count(CommerceEvent.id)).where(
                    CommerceEvent.event_type == "DEMO_PAYMENT_CONFIRMED",
                    CommerceEvent.source_mode == SHARED_SCOPE,
                )
            )
            == 1
        )
        assert (
            db.scalar(select(func.count(EventOutbox.id)).where(EventOutbox.status == "PENDING"))
            == 0
        )
    assert (
        client.patch(
            f"/api/v1/merchant/orders/{payment['order_id']}/status",
            headers=merchant,
            json={"status": "PROCESSING"},
        ).status_code
        == 403
    )
    metrics = client.get("/api/v1/merchant/overview", headers=merchant).json()
    assert metrics["confirmed_revenue_vnd"] == 0 and metrics["pending_fulfillment"] == 0


def test_shared_late_query_preserves_cancellation(client, shared_settings, query_clock):  # noqa: F811
    def handler(request):
        if request.url.path == "/v2/create":
            raise httpx.ReadTimeout("fixture only")
        return httpx.Response(200, json=PAID | {"amount": payment["amount_vnd"]})

    shopper = _create_guest_headers(client)
    merchant = _merchant_headers(client)
    with patch(
        "app.payments.hosted.HostedClient", lambda binding, *_: _transport(binding, handler)
    ):
        created = _checkout(client, ZALOPAY, shopper, "shared-late")
        assert created.status_code == 201
        payment = created.json()["payment"]
        assert payment["hosted_create_state"] == "UNKNOWN"
        replay = _checkout(client, ZALOPAY, shopper, "shared-late").json()
        assert (
            replay["payment"]["id"] == payment["id"] and replay["payment"]["redirect_url"] is None
        )
        query_clock(20)
        with get_sessionmaker()() as db:
            assert expire_stale_reservations(db) == 1
            persisted = db.get(Payment, payment["id"])
            assert persisted.hosted_create["dispatches"] == 1
        observed = client.post(
            f"/api/v1/merchant/payments/{payment['id']}/observe", headers=merchant
        )
        assert observed.status_code == 200 and observed.json()["demo_query_verified"]
    with get_sessionmaker()() as db:
        assert db.get(Order, payment["order_id"]).status == "CANCELLED"
        row = db.get(Payment, payment["id"])
        assert row.status == "SUCCEEDED" and row.reconciliation_required
        assert sync_confirmed_payments_to_orders(db) == 0
