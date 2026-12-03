"""Offline Sandbox protocol and ledger tests with isolated HTTP transports."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Event
from unittest.mock import patch
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_commerce_acceptance import _create_guest_headers, _merchant_headers, _service_headers

from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.gateway import create_gateway_app
from app.models.entities import (
    CommerceEvent,
    InventoryReservation,
    Payment,
    PaymentQueryAttempt,
    ProviderNotification,
)
from app.payments.hosted import HostedSandboxAdapter, reconcile_hosted_payments
from app.payments.hosted_protocol import (
    STRIPE,
    STRIPE_VERSION,
    ZALOPAY,
    ProtocolError,
    configured_binding,
    mac,
    stripe_event,
    transaction_reference,
    zalo_create_mac,
    zalo_event,
    zalo_query_mac,
)
from app.services.seed import DEFAULT_MERCHANT_ID
from app.services.sync import expire_stale_reservations, sync_confirmed_payments_to_orders

ACCOUNT = "acct_FixtureAccount"
WEBHOOK = "whsec_fixture_only"
K1 = "FIXTURE_ONLY_KEY1_NOT_A_PROVIDER_CREDENTIAL"
K2 = "FIXTURE_ONLY_KEY2_NOT_A_PROVIDER_CREDENTIAL"


def _settings(monkeypatch: pytest.MonkeyPatch) -> None:
    values = {
        "HOSTED_SANDBOX_MERCHANT_ID": DEFAULT_MERCHANT_ID,
        "STRIPE_ACCOUNT_ID": ACCOUNT,
        "STRIPE_SECRET_KEY": "sk_test_fixture_only",
        "STRIPE_WEBHOOK_SECRET": WEBHOOK,
        "STRIPE_CALLBACK_TRANSPORT": "CLI_FORWARDED",
        "ZALOPAY_CREDENTIAL_SCOPE": "OWNED_SANDBOX",
        "ZALOPAY_APP_ID": "999999",
        "ZALOPAY_KEY1": K1,
        "ZALOPAY_KEY2": K2,
        "HOSTED_CALLBACK_GATEWAY_HOST": "callback.example.test",
        "ZALOPAY_CALLBACK_URL": "https://callback.example.test/api/v1/payments/zalopay/callback",
    }
    for provider in ("STRIPE", "ZALOPAY"):
        for capability in ("CHECKOUT", "QUERY", "CALLBACK"):
            values[f"{provider}_{capability}_ENABLED"] = "true"
    for name, value in values.items():
        monkeypatch.setenv("COMMERCE_" + name, value)
    get_settings.cache_clear()


def _checkout(client: TestClient, provider: str, headers: dict[str, str], key: str):
    return client.post(
        "/api/v1/store/checkout",
        headers=headers | {"X-Idempotency-Key": key},
        json={
            "recipient_name": "Người kiểm thử",
            "recipient_phone": "0901234567",
            "shipping_address": "Synthetic address, test only",
            "direct_items": [{"variant_id": "VAR-FASH-01-M", "quantity": 1}],
            "payment_method": provider,
        },
    )


@pytest.fixture
def query_clock(monkeypatch: pytest.MonkeyPatch) -> Callable[[int], None]:
    start = now = datetime.now(UTC)

    class QueryClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now

    def advance_to(minutes: int) -> None:
        nonlocal now
        now = start + timedelta(minutes=minutes)

    monkeypatch.setattr("app.payments.hosted.datetime", QueryClock)
    monkeypatch.setattr("app.services.sync.datetime", QueryClock)
    return advance_to


def test_vectors_and_raw_body_guards() -> None:
    data = {
        "app_id": 999999,
        "app_trans_id": "261130_fixture_a1b2c3",
        "app_user": "fixture-user",
        "amount": 104000,
        "app_time": 1795972200000,
        "embed_data": '{"note":"thử nghiệm"}',
        "item": '[{"itemid":"fixture-sku","quantity":1}]',
    }
    assert (
        zalo_create_mac(K1, data)
        == "c3a985500b8d4ec40894a39a5d091624108fe5c589f5c34781d965f9636f09c0"
    )
    assert zalo_query_mac(K1, "999999", data["app_trans_id"]) == (
        "6ccc247006b2e647622b97106eb67271dea8cc0c1a2a99715fc23042138d4da4"
    )
    raw = (
        '{"app_id":999999, "app_trans_id":"261130_fixture_a1b2c3", "amount":104000,'
        '"zp_trans_id":987654321,"app_user":"fixture-user","app_time":1795972200000}'
    )
    signature = "fee4d701b1968ae1558e976832ae292deb4cae45851126506c3fa326a1147c2b"
    assert (
        zalo_event(json.dumps({"type": 1, "data": raw, "mac": signature}).encode(), K2)["amount"]
        == 104000
    )
    with pytest.raises(ProtocolError):
        zalo_event(json.dumps({"type": 1, "data": raw + " ", "mac": signature}).encode(), K2)
    stripe_raw = (
        '{"id":"evt_fixture_only","livemode":false,"type":"checkout.session.completed",'
        '"data":{"object":{"id":"cs_test_fixture_only","payment_status":"paid",'
        '"amount_total":104000,"currency":"vnd"}}}'
    )
    assert mac("FIXTURE_ONLY_STRIPE_SIGNING_SECRET", "1795972200." + stripe_raw) == (
        "57dfcd3afbebdeda517c6fed9d6fc7ea4fb2424aeb5b4b54bc3849a3cd46715d"
    )
    now = 1795972200
    raw_event = json.dumps({"livemode": False, "api_version": STRIPE_VERSION}).encode()
    signed = f"t={now},v1=" + mac(WEBHOOK, f"{now}.".encode() + raw_event)
    assert stripe_event(raw_event, signed, WEBHOOK, now=now)["livemode"] is False
    for version, accepted in (("2026-11-18.endive", True), ("2099-01-01.unknown", False)):
        versioned = json.dumps({"livemode": False, "api_version": version}).encode()
        signature = f"t={now},v1=" + mac(WEBHOOK, f"{now}.".encode() + versioned)
        if accepted:
            assert stripe_event(versioned, signature, WEBHOOK, now=now)["api_version"] == version
        else:
            with pytest.raises(ProtocolError, match="INVALID_EVENT_ENVIRONMENT"):
                stripe_event(versioned, signature, WEBHOOK, now=now)
    for body, secret, clock in [
        (raw_event + b" ", WEBHOOK, now),
        (raw_event, K2, now),
        (raw_event, WEBHOOK, now + 301),
    ]:
        with pytest.raises(ProtocolError):
            stripe_event(body, signed, secret, now=clock)
    rollover = datetime(2026, 11, 29, 17, 0, tzinfo=UTC)
    assert transaction_reference(ZALOPAY, "abcd", rollover) == "261130_abcd"


def test_live_stripe_key_rejected_and_public_zalopay_is_query_only(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    methods = {
        method["id"]: method["available"]
        for method in client.get("/api/v1/store/bootstrap").json()["payment_methods"]
    }
    assert methods["LOCAL_MOCK"] and not methods[STRIPE] and not methods[ZALOPAY]
    customer = _create_guest_headers(client)
    assert _checkout(
        client, "WRONG_PROVIDER", customer, "fixture-unknown-disabled"
    ).status_code in {400, 422}
    assert _checkout(client, STRIPE, customer, "fixture-stripe-disabled").status_code == 503
    _settings(monkeypatch)
    monkeypatch.setenv("COMMERCE_STRIPE_SECRET_KEY", "sk_live_fixture_rejected")
    monkeypatch.setenv("COMMERCE_ZALOPAY_APP_ID", "2554")
    get_settings.cache_clear()
    assert configured_binding(get_settings(), STRIPE) is None
    binding = configured_binding(get_settings(), ZALOPAY)
    assert binding is not None and binding.query and not binding.callback


@pytest.mark.parametrize(
    ("callback_transport", "source"),
    [("CLI_FORWARDED", "STRIPE_CLI_WEBHOOK"), ("SANDBOX_HTTPS", "STRIPE_WEBHOOK")],
)
def test_stripe_exact_resume_query_and_signed_event(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    query_clock: Callable[[int], None],
    callback_transport: str,
    source: str,
) -> None:
    _settings(monkeypatch)
    monkeypatch.setenv("COMMERCE_STRIPE_CALLBACK_TRANSPORT", callback_transport)
    get_settings.cache_clear()
    customer = _create_guest_headers(client)
    other_customer = _create_guest_headers(client, "Khách thứ hai")
    create_bytes: list[bytes] = []
    objects: dict[str, dict] = {}
    simulate_unpaid = True

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.stripe.com"
        assert request.headers["stripe-version"] == STRIPE_VERSION
        if request.url.path == "/v1/account":
            return httpx.Response(200, json={"id": ACCOUNT})
        if request.method == "POST":
            form = parse_qs(request.content.decode())
            ref = form["client_reference_id"][0]
            assert request.headers["idempotency-key"] == ref
            assert form["allowed_payment_method_types[]"] == ["card"]
            assert "payment_method_types[]" not in form
            create_bytes.append(request.content)
            if len(create_bytes) == 1:
                raise httpx.ReadTimeout("fixture lost response")
            sid = "cs_test_" + ref[3:]
            obj = {
                "id": sid,
                "client_reference_id": ref,
                "metadata": {"attempt_ref": ref},
                "livemode": False,
                "mode": "payment",
                "currency": "vnd",
                "amount_total": int(form["line_items[0][price_data][unit_amount]"][0]),
                "url": "https://checkout.stripe.com/c/pay/" + sid,
                "payment_intent": "pi_" + ref[3:],
            }
            objects[sid] = obj
            return httpx.Response(200, json=obj)
        if request.url.path.startswith("/v1/checkout/sessions/"):
            obj = objects[request.url.path.split("/")[-1]]
            return httpx.Response(
                200,
                json=obj
                | {
                    "status": "complete",
                    "payment_status": "unpaid" if simulate_unpaid else "paid",
                },
            )
        ref = "FS-" + request.url.path.split("/")[-1][3:]
        obj = objects["cs_test_" + ref[3:]]
        return httpx.Response(
            200,
            json={
                "id": obj["payment_intent"],
                "metadata": {"attempt_ref": ref},
                "livemode": False,
                "currency": "vnd",
                "amount_received": obj["amount_total"],
                "status": "succeeded",
            },
        )

    with patch(
        "app.payments.hosted.HostedClient",
        side_effect=lambda binding, _: _transport(binding, handler),
    ):
        first = _checkout(client, STRIPE, customer, "fixture-stripe-resume")
        assert first.status_code == 201, first.json()
        order, payment = first.json()["order"], first.json()["payment"]
        assert payment["status"] == "UNKNOWN"
        status = f"/api/v1/store/orders/{order['id']}/hosted-payment"
        assert client.get(status, headers=other_customer).status_code == 404
        assert (
            client.get(status + "?success=true", headers=customer).json()["payment"]["status"]
            == "UNKNOWN"
        )
        assert len(create_bytes) == 1
        assert (
            client.post(status + "/resume", headers=customer).json()["payment"]["status"]
            == "PENDING"
        )
        assert create_bytes[0] == create_bytes[1]
        replay = _checkout(client, STRIPE, customer, "fixture-stripe-resume")
        assert replay.status_code == 200 and replay.json()["payment"]["id"] == payment["id"]
        assert _checkout(client, ZALOPAY, customer, "fixture-stripe-resume").status_code == 409
        merchant_query = f"/api/v1/merchant/payments/{payment['id']}/observe"
        assert client.post(merchant_query).status_code in {401, 403}
        merchant = _merchant_headers(client)
        query_clock(4)
        assert client.post(merchant_query, headers=merchant).status_code == 409
        query_clock(6)
        assert client.post(merchant_query, headers=merchant).json()["status"] == "PENDING"
        assert client.post(merchant_query, headers=merchant).status_code == 409
        query_clock(21)
        assert client.post(merchant_query, headers=merchant).json()["status"] == "PENDING"
        query_clock(34)
        assert client.post(merchant_query, headers=merchant).status_code == 409
        with get_sessionmaker()() as db:
            reservation = db.scalar(
                select(InventoryReservation).where(InventoryReservation.order_id == order["id"])
            )
            assert reservation is not None
            provider_deadline = datetime.fromtimestamp(
                int(parse_qs(create_bytes[0].decode())["expires_at"][0]), UTC
            )
            assert reservation.expires_at >= provider_deadline + timedelta(minutes=3)

        simulate_unpaid = False
        query_clock(36)
        with get_sessionmaker()() as db:
            assert expire_stale_reservations(db) == 0
        observed = client.post(merchant_query, headers=merchant).json()
        assert observed["authority_verified"]
        assert observed["verification_method"] == "AUTHENTICATED_PROVIDER_API"
        verified = client.get(
            f"/api/v1/service/payments/{payment['id']}", headers=_service_headers()
        ).json()
        assert (
            verified["signature_verified"] is False
            and verified["observation_source"] == "STRIPE_QUERY"
        )
        assert client.get(
            f"/api/v1/service/payments/{payment['id']}", headers=_service_headers(world_epoch="2")
        ).status_code in {403, 404, 409}
        history = client.get(
            f"/api/v1/service/payments/{payment['id']}/queries", headers=_service_headers()
        ).json()
        assert (
            history[0]["http_status"] == 200 and history[0]["mapped_payment_status"] == "SUCCEEDED"
        )
        with get_sessionmaker()() as db:
            assert sync_confirmed_payments_to_orders(db) == 1
            assert sync_confirmed_payments_to_orders(db) == 0
        assert client.get(status, headers=customer).json()["order_status"] == "CONFIRMED"

        sid = "cs_test_" + payment["provider_ref"][3:]
        obj = objects[sid]
        body = json.dumps(
            {
                "api_version": STRIPE_VERSION,
                "livemode": False,
                "id": "evt_CallbackFixture",
                "type": "checkout.session.completed",
                "data": {"object": obj},
            }
        ).encode()
        timestamp = str(int(time.time()))
        event_headers = {
            "Stripe-Signature": f"t={timestamp},v1="
            + mac(WEBHOOK, timestamp.encode() + b"." + body)
        }
        hook = "/api/v1/payments/stripe/webhook"
        assert client.post(hook, content=body + b" ", headers=event_headers).status_code == 400
        assert client.post(hook, content=body, headers=event_headers).status_code == 204
        assert client.post(hook, content=body, headers=event_headers).status_code == 204
        verified = client.get(
            f"/api/v1/service/payments/{payment['id']}", headers=_service_headers()
        ).json()
        assert verified["observation_source"] == "STRIPE_QUERY"
        assert not verified["signature_verified"]
        assert verified["verified_sources"] == ["STRIPE_QUERY", source]
        capabilities = client.get(
            "/api/v1/service/payment-capabilities", headers=_service_headers()
        ).json()["hosted_sandbox"]
        assert set(capabilities[STRIPE]["verified_sources"]) == set(verified["verified_sources"])
        payments = client.get("/api/v1/merchant/payments", headers=merchant).json()
        assert payments[0]["verified_sources"] == verified["verified_sources"]
        with get_sessionmaker()() as db:
            notifications = db.scalars(
                select(ProviderNotification).where(
                    ProviderNotification.payment_id == payment["id"],
                )
            ).all()
            assert len(notifications) == 1
            assert notifications[0].response_json["verification_method"] == "SIGNED_CALLBACK"
            assert sync_confirmed_payments_to_orders(db) == 0
            assert (
                len(
                    db.scalars(
                        select(CommerceEvent).where(
                            CommerceEvent.payment_id == payment["id"],
                            CommerceEvent.event_type == "PAYMENT_SUCCEEDED",
                        )
                    ).all()
                )
                == 1
            )

        query_clock(0)
        late = _checkout(client, STRIPE, customer, "fixture-stripe-legacy-schedule")
        assert late.status_code == 201, late.json()
        late_id = late.json()["payment"]["id"]
        late_order = late.json()["order"]["id"]
        with get_sessionmaker()() as db:
            legacy = db.get(Payment, late_id)
            assert legacy is not None
            first_checkpoint = legacy.querydr_next_attempt_at
            assert first_checkpoint is not None
            for minute in range(1, 6):
                db.add(
                    PaymentQueryAttempt(
                        id=f"legacy-{minute}",
                        request_id=f"legacy-{minute}",
                        command="hosted-query",
                        payment_id=late_id,
                        order_id=late_order,
                        merchant_id=legacy.merchant_id,
                        provider=STRIPE,
                        observation_provenance=STRIPE,
                        created_at=first_checkpoint + timedelta(minutes=minute - 5, seconds=1),
                    )
                )
            legacy.querydr_exhausted = True
            legacy.querydr_next_attempt_at = legacy.created_at + timedelta(minutes=6)
            db.commit()
        query = f"/api/v1/merchant/payments/{late_id}/observe"
        query_clock(7)
        assert client.post(query, headers=merchant).status_code == 409
        simulate_unpaid = True
        for minute in (21, 36):
            query_clock(minute)
            assert client.post(query, headers=merchant).json()["status"] == "PENDING"
        query_clock(39)
        with get_sessionmaker()() as db:
            assert expire_stale_reservations(db) == 1
        query_clock(41)
        assert client.post(query, headers=merchant).json()["status"] == "PENDING"
        simulate_unpaid = False
        query_clock(66)
        with get_sessionmaker()() as db:
            assert reconcile_hosted_payments(db, limit=1) == 1
        result = client.get(
            f"/api/v1/store/orders/{late_order}/hosted-payment", headers=customer
        ).json()
        assert (
            result["order_status"] == "CANCELLED" and result["payment"]["reconciliation_required"]
        )
        assert result["payment"]["status"] == "SUCCEEDED"
        assert result["payment"]["observation_source"] == "STRIPE_QUERY"
        with get_sessionmaker()() as db:
            assert sync_confirmed_payments_to_orders(db) == 0


def _transport(binding, handler):
    from app.payments.hosted_protocol import HostedClient

    return HostedClient(binding, httpx.MockTransport(handler))


def test_checkout_replay_and_same_stock_progress_while_provider_waits(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _settings(monkeypatch)
    customer = _create_guest_headers(client)
    other = _create_guest_headers(client, "Second Fixture Buyer")
    remote_started = Event()
    release_remote = Event()
    creates = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal creates
        if request.method == "GET":
            return httpx.Response(200, json={"id": ACCOUNT})
        creates += 1
        remote_started.set()
        assert release_remote.wait(12)
        return httpx.Response(500)

    with (
        patch(
            "app.payments.hosted.HostedClient",
            side_effect=lambda binding, _: _transport(binding, handler),
        ),
        ThreadPoolExecutor(max_workers=3) as pool,
    ):
        first = pool.submit(_checkout, client, STRIPE, customer, "concurrent-fixture-stripe")
        try:
            assert remote_started.wait(8)
            replay = pool.submit(_checkout, client, STRIPE, customer, "concurrent-fixture-stripe")
            competing = pool.submit(
                _checkout, client, "LOCAL_MOCK", other, "concurrent-fixture-mock"
            )
            replay_response = replay.result(timeout=8)
            assert competing.result(timeout=8).status_code == 201
            assert replay_response.status_code == 200
            assert replay_response.json()["payment"]["status"] == "UNKNOWN"
        finally:
            release_remote.set()
        initial = first.result(timeout=8)
        assert initial.status_code == 201
        assert initial.json()["payment"]["id"] == replay_response.json()["payment"]["id"]
        assert creates == 1


def test_zalopay_timeout_query_original_reference_and_late_callback(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    query_clock: Callable[[int], None],
) -> None:
    _settings(monkeypatch)
    customer = _create_guest_headers(client)
    sent: list[dict] = []
    original: dict[str, dict] = {}
    reply = {"return_code": 3, "is_processing": True}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "sb-openapi.zalopay.vn"
        body = json.loads(request.content)
        sent.append(body)
        ref = body["app_trans_id"]
        if request.url.path == "/v2/create":
            assert body["mac"] == zalo_create_mac(K1, body)
            original[ref] = body
            if len(original) == 1:
                raise httpx.ReadTimeout("fixture lost response")
            return httpx.Response(
                200, json={"return_code": 1, "order_url": "https://sbgateway.zalopay.vn/pay"}
            )
        assert request.url.path == "/v2/query" and ref in original
        assert body["mac"] == zalo_query_mac(K1, "999999", ref)
        return httpx.Response(200, json=reply)

    with patch(
        "app.payments.hosted.HostedClient",
        side_effect=lambda binding, _: _transport(binding, handler),
    ):
        response = _checkout(client, ZALOPAY, customer, "fixture-zalopay-unknown")
        assert response.status_code == 201, response.json()
        payment = response.json()["payment"]
        assert payment["status"] == "UNKNOWN"
        path = f"/api/v1/store/orders/{payment['order_id']}/hosted-payment/resume"
        assert client.post(path, headers=customer).json()["payment"]["status"] == "UNKNOWN"
        assert len(sent) == 1
        merchant = _merchant_headers(client)
        query = f"/api/v1/merchant/payments/{payment['id']}/observe"
        assert client.post(query, headers=merchant).status_code == 409
        assert len(sent) == 1
        query_clock(2)
        assert client.post(query, headers=merchant).json()["status"] == "UNKNOWN"
        assert client.post(query, headers=merchant).status_code == 409
        reply = {"return_code": 2, "sub_return_code": -123}
        query_clock(4)
        assert client.post(query, headers=merchant).json()["status"] == "UNKNOWN"
        reply = {
            "return_code": 1,
            "is_processing": False,
            "amount": payment["amount_vnd"] + 1,
            "zp_trans_id": 7777,
        }
        query_clock(6)
        assert client.post(query, headers=merchant).json()["status"] == "UNKNOWN"
        reply["amount"] = payment["amount_vnd"]
        query_clock(8)
        assert client.post(query, headers=merchant).json()["observation_source"] == "ZALOPAY_QUERY"
        assert all(item["app_trans_id"] == payment["provider_ref"] for item in sent)
        callback = "/api/v1/payments/zalopay/callback"
        data = json.dumps(
            {
                "app_id": 999999,
                "app_trans_id": payment["provider_ref"],
                "amount": payment["amount_vnd"],
                "zp_trans_id": reply["zp_trans_id"],
            }
        )
        body = {"data": data, "mac": mac(K2, data), "type": 1}
        for _ in range(2):
            assert client.post(callback, json=body).json()["return_code"] == 1
        evidence = client.get(
            f"/api/v1/service/payments/{payment['id']}", headers=_service_headers()
        ).json()
        assert evidence["observation_source"] == "ZALOPAY_QUERY"
        assert evidence["verified_sources"] == ["ZALOPAY_QUERY", "ZALOPAY_CALLBACK"]

        query_clock(0)
        response = _checkout(client, ZALOPAY, customer, "fixture-zalopay-callback")
        assert response.status_code == 201, response.json()
        other = response.json()["payment"]
        with get_sessionmaker()() as db:
            reservation = db.scalar(
                select(InventoryReservation).where(
                    InventoryReservation.order_id == other["order_id"],
                )
            )
            assert reservation is not None
            reservation.expires_at = datetime.now(UTC) - timedelta(minutes=1)
            db.commit()
            assert expire_stale_reservations(db) == 1
        payload = {
            "app_id": 999999,
            "app_trans_id": other["provider_ref"],
            "amount": other["amount_vnd"],
            "zp_trans_id": 8888,
            "app_time": original[other["provider_ref"]]["app_time"],
        }
        callback = "/api/v1/payments/zalopay/callback"
        for overrides, event_type, code in [
            ({"app_id": 999998}, 1, 2),
            ({}, 2, 2),
            ({"amount": 1}, 1, 2),
            ({"discount_amount": 1}, 1, 2),
            ({}, 1, 1),
            ({}, 1, 1),
            ({"zp_trans_id": 9999}, 1, 2),
        ]:
            data = json.dumps(payload | overrides)
            assert (
                client.post(
                    callback, json={"data": data, "mac": mac(K2, data), "type": event_type}
                ).json()["return_code"]
                == code
            )
        with get_sessionmaker()() as db:
            assert sync_confirmed_payments_to_orders(db) == 1
            assert sync_confirmed_payments_to_orders(db) == 0
        status = client.get(
            f"/api/v1/store/orders/{other['order_id']}/hosted-payment", headers=customer
        ).json()
        assert (
            status["order_status"] == "CANCELLED" and status["payment"]["reconciliation_required"]
        )
        assert status["payment"]["verification_method"] == "SIGNED_CALLBACK"


def test_gateway_exact_signed_callback_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COMMERCE_PUBLIC_GATEWAY_ENABLED", "true")
    monkeypatch.setenv("COMMERCE_PUBLIC_BASE_URL", "https://shop.example.test")
    monkeypatch.setenv("COMMERCE_HOSTED_CALLBACK_GATEWAY_HOST", "callback.example.test")
    get_settings.cache_clear()
    calls: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        return httpx.Response(204)

    with TestClient(
        create_gateway_app(api_transport=httpx.MockTransport(handler)),
        base_url="https://callback.example.test",
    ) as gateway:
        path = "/api/v1/payments/stripe/webhook"
        assert gateway.post(path, content=b"{}").status_code == 403
        monkeypatch.setenv("COMMERCE_HOSTED_CALLBACK_GATEWAY_ENABLED", "true")
        monkeypatch.setenv("COMMERCE_STRIPE_CALLBACK_ENABLED", "false")
        get_settings.cache_clear()
        assert gateway.post(path, headers={"Stripe-Signature": "fixture"}).status_code == 403
        monkeypatch.setenv("COMMERCE_STRIPE_CALLBACK_ENABLED", "true")
        monkeypatch.setenv("COMMERCE_STRIPE_CALLBACK_TRANSPORT", "SANDBOX_HTTPS")
        get_settings.cache_clear()
        assert gateway.get(path).status_code == 403
        assert gateway.post(path.replace("webhook", "%77ebhook")).status_code == 403
        assert gateway.post(path + "?fake=1").status_code == 400
        assert gateway.post(path, content=b"{}").status_code == 400
        monkeypatch.setenv("COMMERCE_STRIPE_CALLBACK_TRANSPORT", "CLI_FORWARDED")
        get_settings.cache_clear()
        assert gateway.post(path, headers={"Stripe-Signature": "fixture"}).status_code == 403
        monkeypatch.setenv("COMMERCE_STRIPE_CALLBACK_TRANSPORT", "SANDBOX_HTTPS")
        get_settings.cache_clear()
        assert gateway.post(path, headers={"Host": "evil.example.test"}).status_code == 403
        assert gateway.get("/api/v1/store/bootstrap").status_code == 403
        assert gateway.get("/api/v1/service/payments").status_code == 403
        assert (
            gateway.post(
                path,
                content=b'{ "raw": true }',
                headers={
                    "Stripe-Signature": "fixture",
                    "Authorization": "discard",
                    "X-Customer-Token": "discard",
                    "Cookie": "discard",
                    "X-Forwarded-For": "discard",
                },
            ).status_code
            == 204
        )
        assert len(calls) == 1
        assert calls[0].content == b'{ "raw": true }'
        assert calls[0].headers["stripe-signature"] == "fixture"
        assert not set(calls[0].headers) & {
            "authorization",
            "x-customer-token",
            "cookie",
            "x-forwarded-for",
        }


def test_gateway_allows_hosted_customer_routes_without_public_callbacks(monkeypatch):
    for key, value in {
        "PUBLIC_GATEWAY_ENABLED": "true",
        "PUBLIC_BASE_URL": "https://shop.example.test",
        "HOSTED_CALLBACK_GATEWAY_HOST": "callback.example.test",
        "HOSTED_CALLBACK_GATEWAY_ENABLED": "false",
        "STRIPE_CHECKOUT_ENABLED": "true",
        "STRIPE_QUERY_ENABLED": "true",
        "ZALOPAY_CHECKOUT_ENABLED": "false",
        "ZALOPAY_QUERY_ENABLED": "false",
    }.items():
        monkeypatch.setenv("COMMERCE_" + key, value)
    get_settings.cache_clear()
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(204)

    transport = httpx.MockTransport(handler)
    read = "/api/v1/store/orders/ORD-1/hosted-payment"
    with TestClient(
        create_gateway_app(api_transport=transport, web_transport=transport),
        base_url="https://shop.example.test",
    ) as gateway:
        assert gateway.get("/payment/stripe/return?order_id=ORD-1").status_code == 204
        assert gateway.get("/payment/zalopay/return").status_code == 403
        assert gateway.get(read).status_code == 204
        assert gateway.post(read + "/resume").status_code == 204
        assert gateway.post("/api/v1/store/checkout/quote").status_code == 204
        assert gateway.get("/api/v1/store/checkout/lookup").status_code == 204
        assert gateway.get(read + "/resume").status_code == 403
        assert gateway.get(read, headers={"Host": "callback.example.test"}).status_code == 403
        assert gateway.get(read, headers={"Host": "other.example.test"}).status_code == 403
        assert (
            gateway.post(
                "/api/v1/payments/stripe/webhook",
                headers={"Host": "callback.example.test", "Stripe-Signature": "fixture"},
            ).status_code
            == 403
        )
        monkeypatch.setenv("COMMERCE_STRIPE_CHECKOUT_ENABLED", "false")
        monkeypatch.setenv("COMMERCE_STRIPE_QUERY_ENABLED", "false")
        get_settings.cache_clear()
        assert gateway.get(read).status_code == 403
    assert calls == [
        "/payment/stripe/return",
        read,
        read + "/resume",
        "/api/v1/store/checkout/quote",
        "/api/v1/store/checkout/lookup",
    ]
    get_settings.cache_clear()


def test_late_lease_and_bounded_worker_query(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    query_clock: Callable[[int], None],
) -> None:
    _settings(monkeypatch)
    customer = _create_guest_headers(client)
    payment_id = ""
    count = 0
    amount = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal amount, count
        body = json.loads(request.content)
        if request.url.path == "/v2/create":
            amount = body["amount"]
            return httpx.Response(
                200, json={"return_code": 1, "order_url": "https://sbgateway.zalopay.vn/pay"}
            )
        count += 1
        if count == 1:
            with get_sessionmaker()() as db:
                active = db.get(Payment, payment_id)
                assert active and active.querydr_claim_token
                active.querydr_locked_until = datetime.now(UTC) - timedelta(seconds=1)
                db.commit()
            return httpx.Response(
                200,
                json={
                    "return_code": 1,
                    "is_processing": False,
                    "amount": amount,
                    "zp_trans_id": 91234,
                },
            )
        return httpx.Response(503, json={"message": "fixture outage"})

    with patch(
        "app.payments.hosted.HostedClient",
        side_effect=lambda binding, _: _transport(binding, handler),
    ):
        response = _checkout(client, ZALOPAY, customer, "fixture-zalopay-budget")
        assert response.status_code == 201, response.json()
        payment_id = response.json()["payment"]["id"]
        with get_sessionmaker()() as db:
            assert reconcile_hosted_payments(db, limit=1) == 0
        query_clock(2881)
        with get_sessionmaker()() as db:
            assert reconcile_hosted_payments(db, limit=1) == 0
        for minute in (16, 18, 21, 46, 136):
            query_clock(minute)
            with get_sessionmaker()() as db:
                assert reconcile_hosted_payments(db, limit=1) == 1
                assert reconcile_hosted_payments(db, limit=1) == 0
        query_clock(200)
        with get_sessionmaker()() as db:
            assert reconcile_hosted_payments(db, limit=1) == 0
            entry = db.get(Payment, payment_id)
            assert entry and entry.status == "PENDING" and entry.querydr_exhausted
        assert count == 5
        history = client.get(
            f"/api/v1/service/payments/{payment_id}/queries", headers=_service_headers()
        ).json()
        assert len(history) == 5
        assert history[-1]["error_message"] == "LOCAL_BINDING_OR_LEASE_CONFLICT"
        assert history[0]["error_message"] == "HTTP_503"
    assert not HostedSandboxAdapter(STRIPE).capabilities.supports_refund
    assert not HostedSandboxAdapter(ZALOPAY).capabilities.supports_refund
