"""Stripe hosted Checkout and ZaloPay v2 Gateway protocol boundaries."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode, urlsplit

import httpx

from app.core.config import CommerceSettings
from app.models.enums import PaymentProvider

if TYPE_CHECKING:
    from app.models.entities import Payment

STRIPE = PaymentProvider.STRIPE_SANDBOX.value
ZALOPAY = PaymentProvider.ZALOPAY_SANDBOX.value
QUERY_METHOD = "AUTHENTICATED_PROVIDER_API"
CALLBACK_METHOD = "SIGNED_CALLBACK"
OWNED_SCOPE = "OWNED_SANDBOX"
SHARED_SCOPE = "SHARED_SANDBOX"
SHARED_METHOD = "SHARED_PROVIDER_API"
SHARED_QUERY_SOURCE = "ZALOPAY_SHARED_QUERY"
SHARED_APP_ID = 2554
SHARED_SESSION_ID = "CSESS_FINSHOP_DEFAULT_01"
# Public SHA-256 fingerprints, not credentials (ZaloPay v2 Start, A.VI).
SHARED_KEY1_SHA256 = (
    "ba3a99a11b045643dfbda90bb5fd8e5ed71e508b3f4b81229175201dc9bb7b94"  # gitleaks:allow
)
SHARED_KEY2_SHA256 = (
    "5055cb27326dea2d6e18cff5afdfcceee489b8dd27a472d4bcd54ee04b19acc2"  # gitleaks:allow
)
PUBLIC_ZALOPAY_KEY_DIGESTS = frozenset(
    {
        SHARED_KEY1_SHA256,
        SHARED_KEY2_SHA256,
    }
)
SOURCES = {
    STRIPE: ("STRIPE_QUERY", "STRIPE_WEBHOOK", "STRIPE_CLI_WEBHOOK"),
    ZALOPAY: ("ZALOPAY_QUERY", "ZALOPAY_CALLBACK"),
}
STRIPE_VERSION = "2026-09-30.endive"
STRIPE_WEBHOOK_VERSIONS = frozenset({STRIPE_VERSION, "2026-11-18.endive"})
HOSTED_TTL_SECONDS = {STRIPE: 2100, ZALOPAY: 900}
HOSTED_SETTLEMENT_GRACE_SECONDS = 180
STRIPE_API = "https://api.stripe.com"
ZALOPAY_API = "https://sb-openapi.zalopay.vn"
VIETNAM_TZ = timezone(timedelta(hours=7))
# Public trial identifiers from the v2 Start page and older FAQ.
PUBLIC_ZALOPAY_APPS = frozenset({3, 553, 554, 2553, 2554})


class ProtocolError(Exception):
    """Safe diagnostic label. Never include provider bodies, URLs or key material."""


@dataclass(frozen=True)
class HostedBinding:
    provider: str
    merchant_id: str
    account: str
    api_key: str = field(repr=False)
    callback_key: str = field(repr=False)
    return_origin: str
    checkout: bool
    query: bool
    callback: bool
    callback_url: str = ""
    callback_transport: str = "SANDBOX_HTTPS"
    credential_scope: str = OWNED_SCOPE

    @property
    def identity(self) -> str:
        parts: tuple[str, ...] = (self.provider, self.account, self.merchant_id)
        if self.credential_scope == SHARED_SCOPE:
            parts = (SHARED_SCOPE, *parts)
        return _binding_digest(parts)


def _binding_digest(parts: tuple[str, ...]) -> str:
    return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()


def hosted_credential_scope(payment: Payment) -> str | None:
    if payment.credential_scope is not None:
        return payment.credential_scope
    # Pre-scope rows could only be created by the old owned adapter. Require its
    # original durable intent and binding evidence rather than a terminal status.
    if not re.fullmatch(r"[a-f0-9]{64}", payment.provider_binding_id or ""):
        return None
    parameters = (payment.hosted_create or {}).get("parameters")
    if not isinstance(parameters, dict):
        return None
    if (
        payment.provider == STRIPE
        and parameters.get("mode") == "payment"
        and parameters.get("client_reference_id") == payment.provider_ref
        and parameters.get("metadata[attempt_ref]") == payment.provider_ref
    ):
        return OWNED_SCOPE
    app = parameters.get("app_id")
    if (
        payment.provider == ZALOPAY
        and type(app) is int
        and app > 0
        and app not in PUBLIC_ZALOPAY_APPS
        and parameters.get("app_trans_id") == payment.provider_ref
        and payment.provider_binding_id == _binding_digest((ZALOPAY, str(app), payment.merchant_id))
    ):
        return OWNED_SCOPE
    return None


@dataclass(frozen=True)
class RemoteCheckout:
    ref: str
    url: str


@dataclass(frozen=True)
class RemoteObservation:
    transaction: str | None
    code: str
    query_evidence: dict[str, Any] = field(default_factory=dict)


def mac(key: str, text: str | bytes) -> str:
    return hmac.new(
        key.encode("utf-8"), text.encode("utf-8") if isinstance(text, str) else text, "sha256"
    ).hexdigest()


def _url(value: str, *, hosts: set[str] | None = None, loopback: bool = False) -> bool:
    try:
        url = urlsplit(value)
        return bool(
            url.hostname
            and not url.username
            and not url.password
            and (hosts is not None or not url.fragment)
            and not any(c.isspace() or c == "\\" for c in value)
            and (hosts is None or url.netloc in hosts)
            and (
                url.scheme == "https"
                or loopback
                and url.scheme == "http"
                and url.hostname in {"localhost", "127.0.0.1"}
            )
        )
    except ValueError:
        return False


def shared_trial_keys_match(settings: CommerceSettings) -> bool:
    key1 = settings.zalopay_key1.get_secret_value()
    key2 = settings.zalopay_key2.get_secret_value()
    return hashlib.sha256(key1.encode()).hexdigest() == SHARED_KEY1_SHA256 and (
        not key2 or hashlib.sha256(key2.encode()).hexdigest() == SHARED_KEY2_SHA256
    )


def shared_world_matches(settings: CommerceSettings, session: str, epoch: int) -> bool:
    return session == SHARED_SESSION_ID and (
        not settings.payment_product_demo_enabled or epoch == settings.payment_product_demo_epoch
    )


def configured_binding(settings: CommerceSettings, provider: str) -> HostedBinding | None:
    merchant = settings.hosted_sandbox_merchant_id.strip()
    origin = settings.hosted_sandbox_return_origin.rstrip("/")
    if settings.vnpay_only_checkout or not merchant or not _url(origin, loopback=True):
        return None
    if urlsplit(origin).path or urlsplit(origin).query:
        return None
    if settings.zalopay_shared_demo_enabled or (
        settings.payment_product_demo_enabled
        and provider == ZALOPAY
        and settings.zalopay_credential_scope == SHARED_SCOPE
    ):
        key = settings.zalopay_key1.get_secret_value()
        if (
            provider != ZALOPAY
            or settings.zalopay_credential_scope != SHARED_SCOPE
            or settings.zalopay_app_id != SHARED_APP_ID
            or not shared_trial_keys_match(settings)
        ):
            return None
        return HostedBinding(
            provider,
            merchant,
            str(SHARED_APP_ID),
            key,
            "",
            origin,
            settings.zalopay_checkout_enabled and settings.zalopay_query_enabled,
            settings.zalopay_query_enabled,
            False,
            credential_scope=SHARED_SCOPE,
        )
    if provider == STRIPE:
        key = settings.stripe_secret_key.get_secret_value()
        callback = settings.stripe_webhook_secret.get_secret_value()
        account = settings.stripe_account_id
        if not key.startswith(("sk_test_", "rk_test_", "rkcs_test_")) or not re.fullmatch(
            r"acct_[A-Za-z0-9]{8,64}", account
        ):
            return None
        return HostedBinding(
            provider,
            merchant,
            account,
            key,
            callback,
            origin,
            settings.stripe_checkout_enabled,
            settings.stripe_query_enabled,
            settings.stripe_callback_enabled
            and callback.startswith("whsec_")
            and settings.stripe_callback_transport in {"SANDBOX_HTTPS", "CLI_FORWARDED"},
            callback_transport=settings.stripe_callback_transport,
        )
    if provider == ZALOPAY:
        k1, k2 = settings.zalopay_key1.get_secret_value(), settings.zalopay_key2.get_secret_value()
        app_id, callback_url = settings.zalopay_app_id, settings.zalopay_callback_url
        callback_host = settings.hosted_callback_gateway_host.strip().lower()
        if (
            settings.zalopay_credential_scope != OWNED_SCOPE
            or app_id <= 0
            or app_id in PUBLIC_ZALOPAY_APPS
            or not k1
            or not k2
            or k1 == k2
            or any(
                hashlib.sha256(key.encode()).hexdigest() in PUBLIC_ZALOPAY_KEY_DIGESTS
                for key in (k1, k2)
            )
        ):
            return None
        return HostedBinding(
            provider,
            merchant,
            str(app_id),
            k1,
            k2,
            origin,
            settings.zalopay_checkout_enabled,
            settings.zalopay_query_enabled,
            settings.zalopay_callback_enabled
            and re.fullmatch(r"[a-z0-9][a-z0-9.-]*\.[a-z]{2,63}", callback_host) is not None
            and _url(callback_url, hosts={callback_host})
            and urlsplit(callback_url).path == "/api/v1/payments/zalopay/callback"
            and not urlsplit(callback_url).query
            and not urlsplit(callback_url).fragment,
            callback_url=callback_url,
        )
    return None


def json_object(raw: str | bytes) -> dict[str, Any]:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        parsed = dict(pairs)
        if len(parsed) != len(pairs):
            raise ProtocolError("DUPLICATE_FIELDS")
        return parsed

    try:
        obj = json.loads(raw, object_pairs_hook=unique)
    except (ValueError, RecursionError) as exc:
        raise ProtocolError("INVALID_JSON") from exc
    if not isinstance(obj, dict):
        raise ProtocolError("INVALID_OBJECT")
    return obj


def create_parameters(
    binding: HostedBinding, ref: str, order_id: str, amount: int, now: datetime
) -> dict[str, Any]:
    url = (
        f"{binding.return_origin}/payment/"
        f"{'stripe' if binding.provider == STRIPE else 'zalopay'}/return?"
        + urlencode({"order_id": order_id})
    )
    if binding.provider == STRIPE:
        return {
            "mode": "payment",
            "allowed_payment_method_types[]": "card",
            "adaptive_pricing[enabled]": "false",
            "automatic_tax[enabled]": "false",
            "success_url": url,
            "cancel_url": url,
            "client_reference_id": ref,
            "metadata[attempt_ref]": ref,
            "payment_intent_data[metadata][attempt_ref]": ref,
            "line_items[0][price_data][currency]": "vnd",
            "line_items[0][price_data][unit_amount]": amount,
            "line_items[0][price_data][product_data][name]": "FinShop Sandbox",
            "line_items[0][quantity]": 1,
            "expires_at": int(now.timestamp()) + HOSTED_TTL_SECONDS[STRIPE],
        }
    shared = binding.credential_scope == SHARED_SCOPE
    return {
        "app_id": int(binding.account),
        "app_trans_id": ref,
        "app_user": "finshop-sandbox",
        "app_time": int(now.timestamp() * 1000),
        "expire_duration_seconds": HOSTED_TTL_SECONDS[ZALOPAY],
        "amount": amount,
        "description": "FinShop Shared Sandbox Test" if shared else "FinShop Sandbox",
        "bank_code": "",
        "item": "[]",
        "embed_data": json.dumps(
            {
                "redirecturl": url,
                "preferred_payment_method": ["international_card" if shared else "zalopay_wallet"],
            },
            separators=(",", ":"),
        ),
        **({"callback_url": binding.callback_url} if binding.callback and not shared else {}),
    }


def zalo_create_mac(key: str, payload: dict[str, Any]) -> str:
    fields = ("app_id", "app_trans_id", "app_user", "amount", "app_time", "embed_data", "item")
    return mac(key, "|".join(str(payload[field]) for field in fields))


def zalo_query_mac(key: str, app_id: str, ref: str) -> str:
    return mac(key, f"{app_id}|{ref}|{key}")


def stripe_event(
    raw: bytes, signature: str, secret: str, *, now: int | None = None
) -> dict[str, Any]:
    groups = [part.strip().partition("=") for part in signature.split(",")]
    timestamps = [value for field, sep, value in groups if field == "t" and sep]
    signatures = [value for field, sep, value in groups if field == "v1" and sep]
    if len(timestamps) != 1 or not re.fullmatch(r"[0-9]{1,12}", timestamps[0]):
        raise ProtocolError("INVALID_SIGNATURE")
    ts = timestamps[0]
    if abs((now if now is not None else int(time.time())) - int(ts)) > 300:
        raise ProtocolError("STALE_SIGNATURE")
    expected = mac(secret, ts.encode("ascii") + b"." + raw)
    if not any(
        re.fullmatch(r"[0-9a-f]{64}", value) and hmac.compare_digest(value, expected)
        for value in signatures
    ):
        raise ProtocolError("INVALID_SIGNATURE")
    obj = json_object(raw)
    api_version = obj.get("api_version")
    if (
        obj.get("livemode") is not False
        or not isinstance(api_version, str)
        or api_version not in STRIPE_WEBHOOK_VERSIONS
    ):
        raise ProtocolError("INVALID_EVENT_ENVIRONMENT")
    return obj


def zalo_event(raw: bytes, secret: str) -> dict[str, Any]:
    outer = json_object(raw)
    payload, signature = outer.get("data"), outer.get("mac")
    if (
        type(outer.get("type")) is not int
        or outer["type"] != 1
        or not isinstance(payload, str)
        or not isinstance(signature, str)
        or not re.fullmatch(r"[0-9a-fA-F]{64}", signature)
        or not hmac.compare_digest(mac(secret, payload), signature.lower())
    ):
        raise ProtocolError("INVALID_SIGNATURE_OR_EVENT")
    return json_object(payload)


def _matches_amount(value: Any, expected: int) -> bool:
    return type(value) is int and value == expected


def zalo_transaction(value: Any) -> str:
    if type(value) is not int or not 0 < value < 2**63:
        raise ProtocolError("INVALID_TRANSACTION")
    return str(value)


def shared_checkout_url(url: str) -> bool:
    if not _url(url, hosts={"sbgateway.zalopay.vn", "qcgateway.zalopay.vn"}):
        return False
    parsed = urlsplit(url)
    return (
        parsed.scheme == "https"
        and parsed.path == "/openinapp"
        and bool(parsed.query)
        and not parsed.fragment
        and not any(ord(c) < 32 or ord(c) == 127 for c in url)
    )


class HostedClient:
    """HTTP transport has fixed sandbox endpoints, a hard timeout and no redirects."""

    def __init__(self, binding: HostedBinding, transport: httpx.BaseTransport | None = None):
        self.binding = binding
        self.transport = transport

    def _request(
        self, method: str, path: str, data: dict[str, Any] | None = None, *, idempotency: str = ""
    ) -> dict[str, Any]:
        stripe = self.binding.provider == STRIPE
        headers = {"Accept": "application/json"}
        if stripe:
            headers.update(
                {
                    "Authorization": f"Bearer {self.binding.api_key}",
                    "Stripe-Version": STRIPE_VERSION,
                }
            )
        if idempotency:
            headers["Idempotency-Key"] = idempotency
        try:
            with httpx.Client(
                base_url=STRIPE_API if stripe else ZALOPAY_API,
                headers=headers,
                timeout=8,
                follow_redirects=False,
                trust_env=False,
                transport=self.transport,
            ) as client:
                if stripe:
                    response = client.request(method, path, data=data)
                else:
                    response = client.request(method, path, json=data)
            if response.status_code != 200:
                raise ProtocolError(f"HTTP_{response.status_code}")
            return json_object(response.content)
        except httpx.HTTPError as exc:
            raise ProtocolError("TRANSPORT_UNCERTAIN") from exc

    def _assert_stripe_account(self) -> None:
        if self._request("GET", "/v1/account").get("id") != self.binding.account:
            raise ProtocolError("STRIPE_ACCOUNT_MISMATCH")

    def _stripe_checkout_valid(self, body: dict[str, Any], ref: str, amount: int) -> None:
        if (
            body.get("livemode") is not False
            or body.get("mode") != "payment"
            or body.get("currency") != "vnd"
            or not _matches_amount(body.get("amount_total"), amount)
            or body.get("client_reference_id") != ref
            or body.get("metadata") != {"attempt_ref": ref}
        ):
            raise ProtocolError("STRIPE_CHECKOUT_MISMATCH")

    def create(self, ref: str, body: dict[str, Any], amount: int) -> RemoteCheckout:
        if self.binding.provider == STRIPE:
            self._assert_stripe_account()
            result = self._request("POST", "/v1/checkout/sessions", body, idempotency=ref)
            self._stripe_checkout_valid(result, ref, amount)
            remote, url = result.get("id"), result.get("url")
            if not isinstance(remote, str) or not re.fullmatch(
                r"cs_test_[A-Za-z0-9]{8,116}", remote
            ):
                raise ProtocolError("INVALID_STRIPE_SESSION")
            hosts = {"checkout.stripe.com"}
        else:
            signed = body | {"mac": zalo_create_mac(self.binding.api_key, body)}
            result = self._request("POST", "/v2/create", signed)
            if type(result.get("return_code")) is not int or result["return_code"] != 1:
                raise ProtocolError("ZALOPAY_CREATE_NOT_CONFIRMED")
            remote, url = ref, result.get("order_url")
            hosts = {"sbgateway.zalopay.vn"}
            if self.binding.credential_scope == SHARED_SCOPE:
                if (
                    type(result.get("sub_return_code")) is not int
                    or result["sub_return_code"] != 1
                    or not isinstance(url, str)
                    or len(url) > 2048
                    or not shared_checkout_url(url)
                ):
                    raise ProtocolError("INVALID_SHARED_CHECKOUT")
                return RemoteCheckout(remote, url)
        if not isinstance(url, str) or len(url) > 2048 or not _url(url, hosts=hosts):
            raise ProtocolError("INVALID_HOSTED_URL")
        return RemoteCheckout(remote, url)

    def query(self, ref: str, remote: str, amount: int) -> RemoteObservation:
        if self.binding.provider == STRIPE:
            if not re.fullmatch(r"cs_test_[A-Za-z0-9]{8,116}", remote):
                raise ProtocolError("INVALID_STRIPE_SESSION")
            self._assert_stripe_account()
            session = self._request("GET", f"/v1/checkout/sessions/{remote}")
            self._stripe_checkout_valid(session, ref, amount)
            if session.get("id") != remote:
                raise ProtocolError("STRIPE_SESSION_MISMATCH")
            if session.get("status") != "complete" or session.get("payment_status") != "paid":
                return RemoteObservation(None, "UNCONFIRMED")
            txn = session.get("payment_intent")
            if not isinstance(txn, str) or not re.fullmatch(r"pi_[A-Za-z0-9]{8,61}", txn):
                raise ProtocolError("STRIPE_INTENT_MISSING")
            intent = self._request("GET", f"/v1/payment_intents/{txn}")
            if (
                intent.get("id") != txn
                or intent.get("livemode") is not False
                or intent.get("status") != "succeeded"
                or intent.get("currency") != "vnd"
                or not _matches_amount(intent.get("amount_received"), amount)
                or intent.get("metadata") != {"attempt_ref": ref}
            ):
                raise ProtocolError("STRIPE_INTENT_MISMATCH")
            return RemoteObservation(txn, "PAID")
        if ref != remote or not re.fullmatch(r"[0-9]{6}_[a-f0-9]{32}", ref):
            raise ProtocolError("INVALID_ZALOPAY_REFERENCE")
        result = self._request(
            "POST",
            "/v2/query",
            {
                "app_id": int(self.binding.account),
                "app_trans_id": ref,
                "mac": zalo_query_mac(self.binding.api_key, self.binding.account, ref),
            },
        )
        code = result.get("return_code")
        sub = result.get("sub_return_code")
        shared = self.binding.credential_scope == SHARED_SCOPE
        evidence = {}
        if shared:
            evidence = {
                key: result[key]
                for key in ("return_code", "sub_return_code", "amount", "discount_amount")
                if type(result.get(key)) is int and -(2**63) < result[key] < 2**63
            } | {
                "is_processing": result.get("is_processing")
                if type(result.get("is_processing")) is bool
                else None,
                "app_id_echo_present": "app_id" in result,
                "app_trans_id_echo_present": "app_trans_id" in result,
                "transaction_positive_int64": type(result.get("zp_trans_id")) is int
                and 0 < result["zp_trans_id"] < 2**63,
            }
        if type(code) is not int or code != 1:
            sub = result.get("sub_return_code")
            label = str(sub) if type(sub) is int and abs(sub) < 10000 else "UNKNOWN"
            return RemoteObservation(None, label, evidence)
        if (
            result.get("is_processing") is not False
            or not _matches_amount(result.get("amount"), amount)
            or not _matches_amount(result.get("discount_amount", None if shared else 0), 0)
            or (shared and (type(sub) is not int or sub != 1))
            or ("app_trans_id" in result and result["app_trans_id"] != ref)
            or (
                "app_id" in result
                and not _matches_amount(result["app_id"], int(self.binding.account))
            )
        ):
            raise ProtocolError("ZALOPAY_QUERY_MISMATCH")
        return RemoteObservation(zalo_transaction(result.get("zp_trans_id")), "1", evidence)


def transaction_reference(provider: str, random_hex: str, now: datetime | None = None) -> str:
    return (
        (now or datetime.now(UTC)).astimezone(VIETNAM_TZ).strftime("%y%m%d") + "_" + random_hex
        if provider == ZALOPAY
        else "FS-" + random_hex
    )
