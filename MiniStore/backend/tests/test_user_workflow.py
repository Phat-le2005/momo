"""Source-backed checkout preview and recovery without dispatching a provider."""

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db.session import get_sessionmaker
from app.models.entities import EventOutbox, InventoryReservation, Order, Payment, VoucherRedemption

STORE = "/api/v1/store"
RECIPIENT = {
    "recipient_name": "Synthetic customer",
    "recipient_phone": "0900000024",
    "shipping_address": "Synthetic delivery address",
    "payment_method": "LOCAL_MOCK",
}


def guest(client: TestClient) -> dict[str, str]:
    result = client.post(f"{STORE}/customers/guest", json={"display_name": "UW01 test"})
    assert result.status_code == 201
    return {"X-Customer-Token": result.json()["session_token"]}


def counts() -> tuple[int, ...]:
    with get_sessionmaker()() as db:
        return tuple(
            db.scalar(select(func.count()).select_from(model)) or 0
            for model in (Order, Payment, InventoryReservation, VoucherRedemption, EventOutbox)
        )


def test_guest_and_checkout_reject_invalid_recipient_phones(client: TestClient) -> None:
    for phone in ("abcxyz", "0901234", "0000000000", "0912345678ext9"):
        result = client.post(
            f"{STORE}/customers/guest", json={"display_name": "Số điện thoại sai", "phone": phone}
        )
        assert result.status_code == 422

    headers = guest(client)
    headers["X-Idempotency-Key"] = "validate-recipient-phone"
    product = client.get(f"{STORE}/products", headers=headers).json()[0]
    variant = next(item for item in product["variants"] if item["available_qty"])
    payload = {**RECIPIENT, "direct_items": [{"variant_id": variant["id"], "quantity": 1}]}
    before = counts()
    invalid = client.post(
        f"{STORE}/checkout", headers=headers, json={**payload, "recipient_phone": "abcdef"}
    )
    assert invalid.status_code == 422
    assert counts() == before

    phone = "+84 90 123 4567"
    placed = client.post(
        f"{STORE}/checkout", headers=headers, json={**payload, "recipient_phone": phone}
    )
    assert placed.status_code == 201, placed.text
    assert placed.json()["order"]["recipient_phone"] == phone


def test_direct_live_quote_is_read_only_and_checkout_checks_total(client: TestClient) -> None:
    headers = guest(client)
    live = client.get(f"{STORE}/live", headers=headers).json()
    item = live["pinned_product"] or live["products"][0]
    line = {"variant_id": item["variant_id"], "quantity": 1, "live_session_id": live["id"]}
    before = counts()
    quote = client.post(f"{STORE}/checkout/quote", headers=headers, json={"direct_items": [line]})
    assert quote.is_success, quote.text
    total = quote.json()["total_vnd"]
    assert quote.json()["items"][0]["unit_price_vnd"] == item["effective_price_vnd"]
    assert counts() == before
    invalid_quantity = client.post(
        f"{STORE}/checkout/quote",
        headers=headers,
        json={"direct_items": [{**line, "quantity": 51}]},
    )
    assert invalid_quantity.status_code == 422
    unrelated_live = client.post(
        f"{STORE}/checkout/quote",
        headers=headers,
        json={"direct_items": [{**line, "live_session_id": "unrelated-live"}]},
    )
    assert unrelated_live.status_code == 409
    payload = {**RECIPIENT, "direct_items": [line], "expected_total_vnd": total + 1}
    headers["X-Idempotency-Key"] = "uw01-live-intent"
    assert client.post(f"{STORE}/checkout", headers=headers, json=payload).status_code == 400
    assert counts() == before
    payload["expected_total_vnd"] = total
    placed = client.post(f"{STORE}/checkout", headers=headers, json=payload)
    assert placed.status_code == 201, placed.text
    with get_sessionmaker()() as db:
        order = db.get(Order, placed.json()["order"]["id"])
        assert order is not None and order.live_session_id == live["id"]
    after = counts()
    assert tuple(new - old for old, new in zip(before, after, strict=True))[:4] == (1, 1, 1, 0)
    assert client.post(f"{STORE}/checkout", headers=headers, json=payload).status_code == 200
    assert counts() == after


def test_committed_cart_lookup_is_scoped_and_empty_cart_replay_checks_method(
    client: TestClient,
) -> None:
    headers = guest(client)
    product = client.get(f"{STORE}/products", headers=headers).json()[0]
    variant = next(item for item in product["variants"] if item["available_qty"] >= 2)
    cart = client.post(
        f"{STORE}/cart/items", headers=headers, json={"variant_id": variant["id"], "quantity": 2}
    )
    assert cart.is_success
    headers["X-Idempotency-Key"] = "uw01-cart-intent"
    lookup = f"{STORE}/checkout/lookup"
    assert client.get(lookup, headers=headers).status_code == 404
    payload = {
        **RECIPIENT,
        "expected_total_vnd": cart.json()["total_vnd"],
        "expected_cart_fingerprint": cart.json()["cart_fingerprint"],
    }
    changed = client.patch(
        f"{STORE}/cart/items/{variant['id']}", headers=headers, json={"quantity": 3}
    )
    assert changed.is_success
    before = counts()
    stale = client.post(
        f"{STORE}/checkout",
        headers=headers,
        json={**payload, "expected_total_vnd": changed.json()["total_vnd"]},
    )
    assert stale.status_code == 409
    assert counts() == before
    restored = client.patch(
        f"{STORE}/cart/items/{variant['id']}", headers=headers, json={"quantity": 2}
    )
    assert restored.json()["cart_fingerprint"] == payload["expected_cart_fingerprint"]
    placed = client.post(f"{STORE}/checkout", headers=headers, json=payload)
    assert placed.status_code == 201, placed.text
    after = counts()
    assert client.get(f"{STORE}/cart", headers=headers).json()["items"] == []
    lookup_result = client.get(lookup, headers=headers)
    assert lookup_result.json()["order"]["id"] == placed.json()["order"]["id"]
    assert lookup_result.headers["cache-control"] == "no-store"
    foreign_headers = {**guest(client), "X-Idempotency-Key": headers["X-Idempotency-Key"]}
    assert client.get(lookup, headers=foreign_headers).status_code == 404
    assert client.post(f"{STORE}/checkout", headers=headers, json=payload).status_code == 200
    mismatch = client.post(
        f"{STORE}/checkout", headers=headers, json={**payload, "payment_method": "STRIPE_SANDBOX"}
    )
    assert mismatch.status_code == 409, mismatch.text
    assert counts() == after
