#!/usr/bin/env python3
"""Exercise the business portals on isolated production QA."""

from __future__ import annotations

import argparse
import json
import os
import socket
import ssl
import uuid
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

import httpx

APEX = "finresolve.online"
ADMIN = f"admin.{APEX}"
MERCHANT = f"merchant.{APEX}"
SHOP = f"shop.{APEX}"
PAYMENT = f"payment.{APEX}"


def expect(response: httpx.Response, status: int) -> httpx.Response:
    assert response.status_code == status, (
        response.request.method,
        response.request.url.host,
        response.request.url.path,
        response.status_code,
        status,
    )
    return response


def assert_cookie_only(
    response: httpx.Response, cookie: str, marker: str | None, same_site: str
) -> None:
    value = response.cookies[cookie]
    attributes = response.headers["set-cookie"].lower()
    assert len(value) >= 32 and value != marker
    assert all(
        flag in attributes
        for flag in ("; httponly", "; secure", f"; samesite={same_site}")
    )
    assert (
        "; domain=" not in attributes
        and "no-store" in response.headers["cache-control"]
    )


def run(port: int, certificate: Path, *, stripe_webhook_enabled: bool = False) -> None:
    original_lookup = socket.getaddrinfo
    tls = ssl.create_default_context(cafile=str(certificate))

    def local_lookup(host, *args, **kwargs):
        if host in {APEX, ADMIN, MERCHANT, SHOP, PAYMENT}:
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
        admin = client(ADMIN)
        platform = client(ADMIN, ("platform", os.environ["UOI_PLATFORM_PASSWORD"]))
        expect(apex.get("/"), 200)
        assert expect(apex.get("/demo"), 302).headers["location"] == f"https://{ADMIN}/demo"
        assert expect(apex.get("/api/v1/public/policies/meta"), 302).headers["location"] == (
            f"https://{SHOP}/api/v1/public/policies/meta"
        )
        expect(shop.get("/"), 200)
        expect(shop.get("/live"), 200)
        video = expect(
            shop.get("/videos/finshop-live.mp4", headers={"Range": "bytes=0-1023"}), 206
        )
        assert len(video.content) == 1024
        expect(shop.get("/api/v1/merchant/overview"), 404)
        expect(merchant.get("/"), 302)
        expect(merchant.get("/merchant"), 200)
        expect(merchant.get("/api/v1/service/orders"), 404)
        expect(merchant.get("/api/v1/merchant/overview"), 401)
        target = "/demo?tab=mission-control&source=workspace"
        redirect = expect(admin_public.get(target), 302)
        location = urlsplit(redirect.headers["location"])
        assert location.path == "/login" and location.netloc in {"", ADMIN, f"{ADMIN}:{port}"}
        assert parse_qs(location.query)["next"] == [target]
        assert "www-authenticate" not in redirect.headers
        expect(admin_public.get("/login"), 200)
        legacy = expect(admin_public.get("/platform"), 308)
        assert legacy.headers["location"].endswith("/experience/operations")
        expect(admin_public.get("/experience/operations"), 302)
        expect(admin_public.get("/api/v1/platform/summary"), 401)
        denied = expect(admin_public.get("/api/v1/experience/overview"), 401)
        assert "www-authenticate" not in denied.headers
        expect(admin_public.get("/api/v1/portal/auth/session"), 404)
        login = expect(admin.post("/api/v1/portal/auth/login", json={
            "username": os.environ["EDGE_QA_ADMIN"], "password": os.environ["EDGE_QA_PASSWORD"],
        }), 204)
        assert_cookie_only(login, "__Host-finresolve_portal", None, "lax")
        expect(admin.get("/experience"), 200)
        expect(admin_public.get("/api/v1/platform/commerce-overview"), 401)
        lab_redirect = expect(admin.get("/experience/sandbox?view=workflow"), 307)
        location = urlsplit(lab_redirect.headers["location"])
        assert location.path == "/demo"
        assert parse_qs(location.query)["tab"] == ["mission-control"]
        expect(admin.get("/api/v1/public/policies/meta"), 200)
        expect(admin.get("/experience/operations"), 200)
        summary = expect(admin.get("/api/v1/platform/summary"), 200).json()
        assert set(summary) == {"overview", "services"}
        assert "host" not in summary["services"]
        expect(platform.get("/experience"), 302)
        expect(platform.get("/experience/operations"), 302)
        status = expect(platform.get("/api/v1/platform/status"), 200)
        assert status.json()["finresolve_database"] == "READY"
        for view in ("overview", "agents", "commerce", "gateway", "benchmark", "costs", "safety",
                     "resources", "audit", "settings", "cases"):
            anonymous = expect(admin_public.get(f"/api/v1/platform/status?view={view}"), 401)
            assert "www-authenticate" not in anonymous.headers
            expect(admin.get(f"/api/v1/platform/status?view={view}"), 401)
            expect(platform.get(f"/api/v1/platform/status?view={view}"), 200)
        expect(shop.get("/api/v1/platform/status?view=resources"), 404)
        expect(merchant.get("/api/v1/platform/status?view=resources"), 404)
        expect(shop.get("/api/v1/service/operations-register"), 404)
        expect(merchant.get("/api/v1/service/operations-register"), 404)
        expect(admin.get("/api/v1/internal/merchant-operations"), 404)
        expect(admin.get("/api/v1/admin/gemini-gateway/status"), 401)
        expect(admin.post("/api/v1/portal/auth/logout"), 204)
        expect(admin.get("/experience"), 302)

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
        assert auth.json().get("merchant_token") is None
        assert_cookie_only(auth, "__Host-finshop_merchant", None, "strict")
        assert (
            expect(merchant.get("/api/v1/merchant/auth/me"), 200).json()["role"]
            == "MERCHANT_OWNER"
        )
        expect(merchant.get("/api/v1/merchant/overview"), 200)
        connection = expect(merchant.get("/api/v1/merchant/operations/connection"), 200)
        assert connection.json()["data"]["status"] == "ACTIVE"
        expect(merchant.get("/api/v1/merchant/operations/work"), 200)
        expect(merchant.post("/api/v1/merchant/payments/sync-now"), 404)
        expect(
            merchant.get(
                "/api/v1/merchant/overview", headers={"Origin": f"https://{SHOP}"}
            ),
            403,
        )

        stripe_webhook = "/api/v1/payments/stripe/webhook"
        expect(shop.get(stripe_webhook), 404)
        expect(shop.post(stripe_webhook, content=b"{}"), 404)
        if stripe_webhook_enabled:
            payment = client(PAYMENT)
            payment.headers.pop("Origin")
            expect(payment.get(stripe_webhook), 405)
            expect(
                payment.post(stripe_webhook, content=b"{}"),
                400 if stripe_webhook_enabled else 404,
            )
            expect(
                payment.post("/api/v1/payments/zalopay/callback", content=b"{}"), 404
            )
        expect(shop.post("/api/v1/payments/zalopay/callback", content=b"{}"), 404)
        for retired in ("/api/v1/payments/vnpay/ipn", "/payment/vnpay/return", "/payment/zalopay/return"):
            expect(shop.get(retired), 404)
        methods = expect(shop.get("/api/v1/store/bootstrap"), 200).json()[
            "payment_methods"
        ]
        assert [method["id"] for method in methods if method["available"]] == [
            "STRIPE_SANDBOX"
        ]

        guest_path = "/api/v1/store/customers/guest"
        payload = {"display_name": "Synthetic HTTPS QA"}
        guest = expect(shop.post(guest_path, json=payload), 201)
        assert_cookie_only(
            guest, "finshop_customer_token", guest.json()["session_token"], "lax"
        )
        second = expect(other.post(guest_path, json=payload), 201)
        profile = expect(shop.get("/api/v1/store/customers/me"), 200)
        assert profile.json()["id"] == guest.json()["id"] != second.json()["id"]
        expect(
            shop.post(
                "/api/v1/store/customers/logout",
                headers={"Origin": f"https://{MERCHANT}"},
            ),
            403,
        )
        request_without_origin = shop.build_request(
            "POST", "/api/v1/store/customers/logout"
        )
        request_without_origin.headers.pop("origin")
        expect(shop.send(request_without_origin), 403)

        products = expect(shop.get("/api/v1/store/products"), 200).json()
        variant = next(row["id"] for product in products for row in product["variants"])
        expect(
            shop.post(
                "/api/v1/store/cart/items", json={"variant_id": variant, "quantity": 1}
            ),
            200,
        )
        test_checkout = expect(
            shop.post(
                "/api/v1/store/checkout",
                headers={"X-Idempotency-Key": str(uuid.uuid4())},
                json={
                    "recipient_name": "Synthetic HTTPS QA",
                    "recipient_phone": "0900000000",
                    "shipping_address": "Synthetic local test only",
                    "payment_method": "LOCAL_MOCK",
                },
            ),
            403,
        )
        assert test_checkout.json()["error"]["code"] == "FORBIDDEN"
        assert expect(shop.get("/api/v1/store/orders"), 200).json() == []

        expect(shop.post("/api/v1/store/customers/logout"), 200)
        expect(shop.get("/api/v1/store/customers/me"), 401)
        expect(merchant.post("/api/v1/merchant/auth/logout"), 200)
        expect(merchant.get("/api/v1/merchant/auth/me"), 401)
        print(
            json.dumps(
                {
                    "routing": "pass",
                    "live_video_range": "pass",
                    "roles": "pass",
                    "cookie_csrf": "pass",
                    "merchant_workspace": "pass",
                    "stripe_checkout": "pass",
                    "platform_admin": "pass",
                    "prod_test_payment_denied": "pass",
                }
            )
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--ca", type=Path, required=True)
    parser.add_argument("--stripe-webhook-enabled", action="store_true")
    options = parser.parse_args()
    run(options.port, options.ca, stripe_webhook_enabled=options.stripe_webhook_enabled)
