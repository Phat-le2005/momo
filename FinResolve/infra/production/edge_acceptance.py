"""Exercise the four production hostnames on an isolated LOCAL_MOCK stack."""

from __future__ import annotations

import argparse
import json
import os
import socket
import ssl
import time
import uuid
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import httpx

APEX = "finresolve.online"
ADMIN = f"admin.{APEX}"
MERCHANT = f"merchant.{APEX}"
SHOP = f"shop.{APEX}"


def expect(response: httpx.Response, status: int) -> httpx.Response:
    assert response.status_code == status, (
        response.request.method,
        response.request.url.host,
        response.request.url.path,
        response.status_code,
        status,
    )
    return response


def assert_cookie_only(response: httpx.Response, cookie: str, marker: str) -> None:
    value = response.cookies[cookie]
    attributes = response.headers["set-cookie"].lower()
    assert len(value) >= 32 and value != marker
    assert all(flag in attributes for flag in ("; httponly", "; secure", "; samesite=lax"))
    assert "; domain=" not in attributes and "no-store" in response.headers["cache-control"]


def run(port: int, certificate: Path) -> None:
    original_lookup = socket.getaddrinfo
    tls = ssl.create_default_context(cafile=str(certificate))

    def local_lookup(host, *args, **kwargs):
        if host in {APEX, ADMIN, MERCHANT, SHOP}:
            host = "127.0.0.1"
        return original_lookup(host, *args, **kwargs)

    with patch.object(socket, "getaddrinfo", local_lookup), ExitStack() as stack:
        def client(host: str, auth=None) -> httpx.Client:
            return stack.enter_context(
                httpx.Client(
                    base_url=f"https://{host}:{port}",
                    verify=tls,
                    trust_env=False,
                    auth=auth,
                    timeout=20,
                    headers={"Origin": f"https://{host}"},
                )
            )

        apex = client(APEX)
        shop = client(SHOP)
        other = client(SHOP)
        merchant = client(MERCHANT)
        admin_public = client(ADMIN)
        admin = client(ADMIN, (os.environ["EDGE_QA_ADMIN"], os.environ["EDGE_QA_PASSWORD"]))
        expect(apex.get("/"), 200)
        expect(apex.get("/api/v1/public/policies/meta"), 200)
        expect(apex.get("/api/v1/experience/overview"), 404)
        expect(shop.get("/"), 200)
        expect(shop.get("/api/v1/merchant/overview"), 404)
        expect(merchant.get("/"), 302)
        expect(merchant.get("/merchant"), 200)
        expect(merchant.get("/api/v1/service/orders"), 404)
        expect(merchant.get("/api/v1/merchant/overview"), 401)
        expect(admin_public.get("/experience"), 401)
        expect(admin_public.get("/api/v1/experience/overview"), 401)
        expect(admin.get("/experience"), 200)
        expect(admin.get("/api/v1/admin/gemini-gateway/status"), 401)

        auth = expect(
            merchant.post(
                "/api/v1/merchant/auth/login",
                json={
                    "username": os.environ["COMMERCE_TEST_MERCHANT_USERNAME"],
                    "password": os.environ["COMMERCE_TEST_MERCHANT_PASSWORD"],
                },
            ),
            200,
        )
        assert_cookie_only(auth, "finshop_merchant_token", auth.json()["merchant_token"])
        assert expect(merchant.get("/api/v1/merchant/auth/me"), 200).json()["role"] == "MERCHANT_OWNER"
        expect(merchant.get("/api/v1/merchant/overview"), 200)
        expect(
            merchant.get("/api/v1/merchant/overview", headers={"Origin": f"https://{SHOP}"}),
            403,
        )

        guest_path = "/api/v1/store/customers/guest"
        payload = {"display_name": "Synthetic HTTPS QA"}
        guest = expect(shop.post(guest_path, json=payload), 201)
        assert_cookie_only(guest, "finshop_customer_token", guest.json()["session_token"])
        expect(other.post(guest_path, json=payload), 201)
        expect(shop.get("/api/v1/store/customers/me"), 200)
        expect(
            shop.post(
                "/api/v1/store/customers/logout", headers={"Origin": f"https://{MERCHANT}"}
            ),
            403,
        )
        request_without_origin = shop.build_request("POST", "/api/v1/store/customers/logout")
        request_without_origin.headers.pop("origin")
        expect(shop.send(request_without_origin), 403)

        products = expect(shop.get("/api/v1/store/products"), 200).json()
        variant = next(row["id"] for product in products for row in product["variants"])
        expect(shop.post("/api/v1/store/cart/items", json={"variant_id": variant, "quantity": 1}), 200)
        checkout = expect(
            shop.post(
                "/api/v1/store/checkout",
                json={
                    "recipient_name": "Synthetic HTTPS QA",
                    "recipient_phone": "0900000000",
                    "shipping_address": "Synthetic local test only",
                    "payment_method": "LOCAL_MOCK",
                    "idempotency_key": f"edge-qa-{uuid.uuid4().hex}",
                },
            ),
            201,
        ).json()
        order_path = f"/api/v1/store/orders/{checkout['order']['id']}"
        expect(other.get(order_path), 404)
        payment = expect(
            shop.post(f"{order_path}/mock-pay", json={"outcome": "SUCCEEDED", "auto_sync_order": True}),
            200,
        ).json()
        assert payment["payment"]["status"] == "SUCCEEDED"
        deadline = time.monotonic() + 15
        while True:
            order = expect(shop.get(order_path), 200).json()["order"]
            if order["status"] == "CONFIRMED":
                break
            assert time.monotonic() < deadline, order["status"]
            time.sleep(1)

        expect(shop.post("/api/v1/store/customers/logout"), 200)
        expect(shop.get("/api/v1/store/customers/me"), 401)
        expect(merchant.post("/api/v1/merchant/auth/logout"), 200)
        expect(merchant.get("/api/v1/merchant/auth/me"), 401)
        print(json.dumps({"routing": "pass", "roles": "pass", "cookie_csrf": "pass", "mock_payment": "pass"}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--ca", type=Path, required=True)
    options = parser.parse_args()
    run(options.port, options.ca)
