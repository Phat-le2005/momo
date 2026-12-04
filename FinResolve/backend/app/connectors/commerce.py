"""Authenticated Read-Only HTTP Connector for MiniStore Commerce (Prompt 12 + 12.1 P0 Hardening).

Security & Boundary Invariants:
- FinResolve NEVER connects directly to MiniStore's PostgreSQL database.
- Destination URLs come ONLY from server-registered connectors (`resolve_registered_connector_url`)
  and are strictly validated against approved hosts, schemes, ports, and path allowlist.
- Rejects URL userinfo, query/fragment on base URLs, arbitrary hosts (SSRF protection),
  and HTTP 3xx redirects (`follow_redirects=False`).
- Never leaks `X-Commerce-Service-Key` in exceptions or logs.
- Strict timeouts, bounded retries, Pydantic validation, explicit `observed_at` provenance,
  and ZERO silent fallback to the local Simulator!
"""

from __future__ import annotations

import re
import time
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, Field, StrictBool

from app.core.config import get_settings

APPROVED_PORTS: frozenset[int | None] = frozenset({None, 80, 443, 8000, 8100, 8101, 3100})
TEST_ONLY_HOSTS: frozenset[str] = frozenset({"commerce-mock.local", "testserver"})


class CommerceConnectorError(RuntimeError):
    """Raised when the MiniStore Commerce HTTP connector fails or times out."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retryable: bool = True,
        reason_code: str | None = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable
        self.reason_code = reason_code


class CommerceEventItem(BaseModel):
    id: str
    event_id: str
    event_type: str
    source: str = "MINI_STORE_COMMERCE"
    source_mode: str = "MOCK"
    world_epoch: int | None = None
    order_id: str | None = None
    payment_id: str | None = None
    correlation_id: str | None = None
    occurred_at: str
    payload: dict[str, Any] = Field(default_factory=dict)


class CommerceEventsPage(BaseModel):
    items: list[CommerceEventItem] = Field(default_factory=list)
    next_cursor: str | None = None
    has_more: bool = False


class CommerceMetricsSnapshot(BaseModel):
    merchant_id: str = ""
    commerce_session_id: str = ""
    orders_total: int = 0
    pending_orders: int = 0
    reconciliation_required_orders: int = 0
    succeeded_payments: int = 0
    unsynced_payments: int = 0
    outbox_lag_count: int = 0


class CommerceHostedCapability(BaseModel):
    configured: StrictBool
    checkout_enabled: StrictBool
    query_enabled: StrictBool
    callback_enabled: StrictBool
    verified_sources: list[str]
    refund_enabled: Literal[False]


class CommerceVnpayCapability(BaseModel):
    vnpay_configured: StrictBool | None = None
    vnpay_querydr_available: StrictBool | None = None
    vnpay_evidence_sources: list[Literal["VNPAY_IPN", "VNPAY_QUERYDR"]] | None = None
    hosted_sandbox: (
        dict[Literal["STRIPE_SANDBOX", "ZALOPAY_SANDBOX"], CommerceHostedCapability] | None
    ) = None


HOSTED_OBSERVATION_SOURCES = {
    "STRIPE_SANDBOX": ("STRIPE_QUERY", "STRIPE_WEBHOOK", "STRIPE_CLI_WEBHOOK"),
    "ZALOPAY_SANDBOX": ("ZALOPAY_QUERY", "ZALOPAY_CALLBACK"),
}


def is_verified_hosted_payment(payment: dict[str, Any]) -> bool:
    provider = payment.get("provider")
    sources = HOSTED_OBSERVATION_SOURCES.get(provider) if isinstance(provider, str) else None
    if (
        not sources
        or payment.get("provider_environment") != provider
        or payment.get("status") != "SUCCEEDED"
        or payment.get("authority_verified") is not True
        or payment.get("credential_scope") != "OWNED_SANDBOX"
    ):
        return False
    source, method = payment.get("observation_source"), payment.get("verification_method")
    if method == "AUTHENTICATED_PROVIDER_API":
        return source == sources[0] and payment.get("signature_verified") is False
    return (
        method == "SIGNED_CALLBACK"
        and source in sources[1:]
        and payment.get("signature_verified") is True
    )


def validate_approved_commerce_url(base_url: str) -> str:
    """Strictly validate Commerce connector destination URL against SSRF & credential-leak rules."""
    cleaned = base_url.strip().rstrip("/")
    if not cleaned:
        raise CommerceConnectorError("Commerce service base_url is empty", retryable=False)
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https"):
        raise CommerceConnectorError(
            f"Unsupported Commerce connector scheme: {parsed.scheme!r}", retryable=False
        )
    if parsed.username is not None or parsed.password is not None:
        raise CommerceConnectorError(
            "URL userinfo (credentials in URL) is strictly forbidden", retryable=False
        )
    if parsed.query or parsed.fragment or parsed.path not in ("", "/"):
        raise CommerceConnectorError(
            "Commerce base_url must be a clean origin (scheme://host[:port]) without path/query",
            retryable=False,
        )
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise CommerceConnectorError("Commerce base_url missing hostname", retryable=False)

    settings = get_settings()
    allowed_hosts = {
        h.strip().lower() for h in settings.commerce_allowed_hosts.split(",") if h.strip()
    }
    if settings.app_env.strip().lower() == "test":
        allowed_hosts |= TEST_ONLY_HOSTS

    if host not in allowed_hosts:
        raise CommerceConnectorError(
            f"CONNECTOR_HOST_FORBIDDEN: host '{host}' is not in approved server allowlist",
            status_code=403,
            retryable=False,
        )
    if parsed.port not in APPROVED_PORTS:
        raise CommerceConnectorError(
            f"CONNECTOR_PORT_FORBIDDEN: port {parsed.port} is not in approved port allowlist",
            status_code=403,
            retryable=False,
        )
    return cleaned


def resolve_registered_connector_url(connector_id: str) -> str:
    """Resolve a server-registered connector ID to its approved destination URL."""
    settings = get_settings()
    norm_id = connector_id.strip()
    if norm_id != settings.commerce_connector_id:
        raise CommerceConnectorError(
            f"UNKNOWN_CONNECTOR_ID: '{norm_id}' is not a registered server connector",
            status_code=400,
            retryable=False,
        )
    if not settings.commerce_service_base_url.strip():
        raise CommerceConnectorError(
            "CONNECTOR_UNCONFIGURED: COMMERCE_SERVICE_BASE_URL is not configured on server",
            status_code=400,
            retryable=False,
        )
    return validate_approved_commerce_url(settings.commerce_service_base_url)


class CommerceReadConnector:
    """Server-side authenticated read-only HTTP client for MiniStore `/api/v1/service/*`."""

    def __init__(
        self,
        *,
        base_url: str,
        service_key: str,
        merchant_id: str,
        commerce_session_id: str,
        world_epoch: int = 1,
        timeout_seconds: float = 5.0,
        max_retries: int = 1,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = validate_approved_commerce_url(base_url)
        self._service_key = service_key
        self.merchant_id = merchant_id
        self.commerce_session_id = commerce_session_id
        self.world_epoch = world_epoch
        self.timeout_seconds = timeout_seconds
        self._deadline_monotonic: float | None = None
        self.max_retries = max(0, min(max_retries, 3))
        self._transport = transport

    @property
    def has_service_credential(self) -> bool:
        return bool(self._service_key)

    def _scrub(self, text: str) -> str:
        if self._service_key and self._service_key in text:
            return text.replace(self._service_key, "[REDACTED]")
        return text

    def _headers(self) -> dict[str, str]:
        return {
            "X-Commerce-Service-Key": self._service_key,
            "X-Merchant-Id": self.merchant_id,
            "X-Commerce-Session-Id": self.commerce_session_id,
            "X-World-Epoch": str(self.world_epoch),
            "Accept": "application/json",
        }

    def with_timeout(self, timeout_seconds: float) -> CommerceReadConnector:
        """Return a shallow clone bounded by `min(self.timeout_seconds, timeout_seconds)`."""
        bounded = max(0.001, min(self.timeout_seconds, float(timeout_seconds)))
        clone = CommerceReadConnector(
            base_url=self.base_url,
            service_key=self._service_key,
            merchant_id=self.merchant_id,
            commerce_session_id=self.commerce_session_id,
            world_epoch=self.world_epoch,
            timeout_seconds=bounded,
            max_retries=0,
            transport=self._transport,
        )
        clone._deadline_monotonic = time.monotonic() + max(0, timeout_seconds)
        return clone

    def _request_json(
        self, path: str, *, params: dict[str, Any] | None = None
    ) -> tuple[Any, datetime]:
        if not path.startswith("/api/v1/service/") or ".." in path or "@" in path:
            raise CommerceConnectorError(
                f"Blocked non-service connector path: {path}", retryable=False
            )
        url = f"{self.base_url}{path}"
        last_err: Exception | None = None
        for attempt in range(self.max_retries + 1):
            deadline = getattr(self, "_deadline_monotonic", None)
            remaining = (
                deadline - time.monotonic() if deadline is not None else self.timeout_seconds
            )
            if remaining <= 0:
                raise CommerceConnectorError("Investigation HTTP deadline expired", retryable=False)
            try:
                with httpx.Client(
                    timeout=min(self.timeout_seconds, remaining),
                    transport=self._transport,
                    follow_redirects=False,
                ) as client:
                    resp = client.get(url, headers=self._headers(), params=params)
                observed_at = datetime.now(UTC)
                if deadline is not None and time.monotonic() >= deadline:
                    raise CommerceConnectorError("Late HTTP result discarded", retryable=False)
                if resp.status_code == 200:
                    return resp.json(), observed_at
                if 300 <= resp.status_code < 400:
                    raise CommerceConnectorError(
                        f"CONNECTOR_REDIRECT_BLOCKED: Commerce API {path} returned HTTP "
                        f"{resp.status_code}; redirects are strictly forbidden",
                        status_code=resp.status_code,
                        retryable=False,
                    )
                if resp.status_code in (400, 401, 403, 404, 409, 422):
                    raise CommerceConnectorError(
                        self._scrub(
                            f"Commerce API {path} returned HTTP {resp.status_code}: "
                            f"{resp.text[:200]}"
                        ),
                        status_code=resp.status_code,
                        retryable=False,
                    )
                last_err = CommerceConnectorError(
                    f"Commerce API {path} returned HTTP {resp.status_code}",
                    status_code=resp.status_code,
                    retryable=True,
                )
            except CommerceConnectorError:
                raise
            except httpx.TimeoutException as exc:
                last_err = CommerceConnectorError(
                    self._scrub(
                        f"Commerce API {path} timed out after {self.timeout_seconds}s: {exc}"
                    ),
                    retryable=True,
                )
            except Exception as exc:  # noqa: BLE001
                last_err = CommerceConnectorError(
                    self._scrub(f"Commerce API {path} transport error: {str(exc)[:200]}"),
                    retryable=True,
                )
            if attempt >= self.max_retries:
                break
        assert last_err is not None  # noqa: S101
        raise last_err

    def _envelope(self, data: Any, observed_at: datetime, *, endpoint: str) -> dict[str, Any]:
        return {
            "source_system": "MINI_STORE_COMMERCE_HTTP",
            "merchant_id": self.merchant_id,
            "commerce_session_id": self.commerce_session_id,
            "world_epoch": self.world_epoch,
            "endpoint": endpoint,
            "observed_at": observed_at.isoformat(),
            "data": data,
        }

    def get_delivery_batch_receipt(self, batch_id: str) -> tuple[dict[str, Any], datetime]:
        if not re.fullmatch(r"CEVT-[A-F0-9]+", batch_id):
            raise CommerceConnectorError("Invalid batch receipt ID", retryable=False)
        data, at = self._request_json(f"/api/v1/service/delivery-batch-receipts/{batch_id}")
        if not isinstance(data, dict):
            raise CommerceConnectorError("Invalid batch receipt", retryable=False)
        return data, at

    def get_redelivery_events(self, event_id: str | None = None) -> list[dict[str, Any]]:
        data, _ = self._request_json(
            "/api/v1/service/redelivery-events",
            params={"event_id": event_id} if event_id else None,
        )
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            raise CommerceConnectorError("Invalid outbox response", retryable=False)
        return list(data["items"])

    def get_business_window(self, start: datetime, end: datetime) -> dict[str, Any]:
        data, _ = self._request_json(
            "/api/v1/service/business-window",
            params={"start": start.isoformat(), "end": end.isoformat()},
        )
        if not isinstance(data, dict):
            raise CommerceConnectorError("Invalid business window response", retryable=False)
        return data

    def get_events(
        self,
        *,
        after_id: str | None = None,
        since: datetime | None = None,
        limit: int = 50,
    ) -> tuple[CommerceEventsPage, datetime]:
        params: dict[str, Any] = {"limit": max(1, min(limit, 200))}
        if since is not None:
            params["since"] = since.isoformat()
        elif after_id:
            params["after_id"] = after_id
        raw, observed_at = self._request_json("/api/v1/service/events", params=params)
        return CommerceEventsPage.model_validate(raw), observed_at

    def get_metrics(self) -> tuple[CommerceMetricsSnapshot, datetime]:
        raw, observed_at = self._request_json("/api/v1/service/metrics")
        return CommerceMetricsSnapshot.model_validate(raw), observed_at

    def get_vnpay_capability(self) -> CommerceVnpayCapability:
        raw, _ = self._request_json("/api/v1/service/payment-capabilities")
        return CommerceVnpayCapability.model_validate(raw)

    def get_telemetry(self) -> tuple[dict[str, Any], datetime]:
        raw, observed_at = self._request_json("/api/v1/service/telemetry")
        if not isinstance(raw, dict):
            raise CommerceConnectorError(
                "Invalid /service/telemetry response type", retryable=False
            )
        return raw, observed_at

    def list_orders(
        self,
        *,
        status: str | None = None,
        reconciliation_status: str | None = None,
        after_id: str | None = None,
        limit: int = 100,
        newest_first: bool = False,
    ) -> tuple[list[dict[str, Any]], datetime]:
        params: dict[str, Any] = {"limit": max(1, min(limit, 200))}
        if status:
            params["status"] = status
        if reconciliation_status:
            params["reconciliation_status"] = reconciliation_status
        if after_id:
            params["after_id"] = after_id
        if newest_first:
            params["newest_first"] = True
        raw, observed_at = self._request_json("/api/v1/service/orders", params=params)
        if not isinstance(raw, list):
            raise CommerceConnectorError("Invalid /service/orders response type", retryable=False)
        return raw, observed_at

    def get_order(self, order_id: str) -> dict[str, Any]:
        raw, observed_at = self._request_json(f"/api/v1/service/orders/{order_id}")
        if not isinstance(raw, dict) or not (raw.get("id") or raw.get("order_id")):
            raise CommerceConnectorError("Malformed order source record", retryable=False)
        if order_id not in (raw.get("id"), raw.get("order_id"), raw.get("order_code")):
            raise CommerceConnectorError("Source order identity mismatch", retryable=False)
        for key, expected in (
            ("merchant_id", self.merchant_id),
            ("commerce_session_id", self.commerce_session_id),
            ("world_epoch", self.world_epoch),
        ):
            if key in raw and raw[key] != expected:
                raise CommerceConnectorError("Source order scope mismatch", retryable=False)
        return self._envelope(raw, observed_at, endpoint=f"/api/v1/service/orders/{order_id}")

    def operations_register(self, days: int) -> dict[str, Any]:
        raw, _ = self._request_json("/api/v1/service/operations-register", params={"days": days})
        if not isinstance(raw, dict):
            raise CommerceConnectorError("Invalid commerce register", retryable=False)
        return raw

    def list_payments(
        self,
        *,
        status: str | None = None,
        order_id: str | None = None,
        is_synced: bool | None = None,
        reconciliation_required: bool | None = None,
        after_id: str | None = None,
        limit: int = 100,
    ) -> tuple[list[dict[str, Any]], datetime]:
        params: dict[str, Any] = {"limit": max(1, min(limit, 200))}
        if status:
            params["status"] = status
        if order_id:
            params["order_id"] = order_id
        if is_synced is not None:
            params["is_synced"] = str(is_synced).lower()
        if reconciliation_required is not None:
            params["reconciliation_required"] = str(reconciliation_required).lower()
        if after_id:
            params["after_id"] = after_id
        raw, observed_at = self._request_json("/api/v1/service/payments", params=params)
        if not isinstance(raw, list):
            raise CommerceConnectorError("Invalid /service/payments response type", retryable=False)
        return raw, observed_at

    def get_complaint_candidates(self, complaint_id: str) -> dict[str, Any]:
        if re.fullmatch(r"CMP-[A-F0-9]{10}", complaint_id) is None:
            raise CommerceConnectorError("Invalid complaint identifier", retryable=False)
        endpoint = f"/api/v1/service/complaints/{complaint_id}/investigation-candidates"
        data, at = self._request_json(endpoint)
        if not isinstance(data, dict) or data.get("complaint_id") != complaint_id:
            raise CommerceConnectorError("Invalid complaint source record", retryable=False)
        return self._envelope(data, at, endpoint=endpoint)

    def get_payment(self, payment_id: str) -> dict[str, Any]:
        raw, observed_at = self._request_json(f"/api/v1/service/payments/{payment_id}")
        if not isinstance(raw, dict) or not (raw.get("id") or raw.get("payment_id")):
            raise CommerceConnectorError("Malformed payment source record", retryable=False)
        if payment_id not in (raw.get("id"), raw.get("payment_id")):
            raise CommerceConnectorError(
                "Source payment identity mismatch",
                retryable=False,
                reason_code="SOURCE_PAYMENT_IDENTITY_MISMATCH",
            )
        for key, expected in (
            ("merchant_id", self.merchant_id),
            ("commerce_session_id", self.commerce_session_id),
            ("world_epoch", self.world_epoch),
        ):
            if key in raw and raw[key] != expected:
                raise CommerceConnectorError("Source payment scope mismatch", retryable=False)
        return self._envelope(raw, observed_at, endpoint=f"/api/v1/service/payments/{payment_id}")

    def get_investigation_snapshot(self, payment_id: str) -> dict[str, Any]:
        raw, observed = self._request_json(
            f"/api/v1/service/payments/{payment_id}/investigation-snapshot"
        )
        if not isinstance(raw, dict):
            raise CommerceConnectorError("Invalid exact investigation snapshot", retryable=False)
        return self._envelope(raw, observed, endpoint="investigation-snapshot")

    def get_payment_refunds(self, payment_id: str) -> dict[str, Any]:
        raw, observed_at = self._request_json(f"/api/v1/service/payments/{payment_id}/refunds")
        return self._envelope(
            raw, observed_at, endpoint=f"/api/v1/service/payments/{payment_id}/refunds"
        )

    def get_payment_queries(self, payment_id: str) -> dict[str, Any]:
        raw, observed_at = self._request_json(f"/api/v1/service/payments/{payment_id}/queries")
        return self._envelope(
            raw, observed_at, endpoint=f"/api/v1/service/payments/{payment_id}/queries"
        )

    def list_refunds(
        self,
        *,
        status: str | None = None,
        order_id: str | None = None,
        after_id: str | None = None,
        limit: int = 100,
    ) -> tuple[list[dict[str, Any]], datetime]:
        params: dict[str, Any] = {"limit": max(1, min(limit, 200))}
        if status:
            params["status"] = status
        if order_id:
            params["order_id"] = order_id
        if after_id:
            params["after_id"] = after_id
        raw, observed_at = self._request_json("/api/v1/service/refunds", params=params)
        if not isinstance(raw, list):
            raise CommerceConnectorError("Invalid /service/refunds response type", retryable=False)
        return raw, observed_at

    def list_all_orders(
        self,
        *,
        status: str | None = None,
        reconciliation_status: str | None = None,
        page_size: int = 200,
        max_pages: int = 50,
    ) -> tuple[list[dict[str, Any]], datetime, bool]:
        """Walk cursor pagination (`after_id`) across ALL pages up to `max_pages`."""
        safe_limit = max(1, min(page_size, 200))
        collected: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        cursor: str | None = None
        obs_at = datetime.now(UTC)
        is_complete = True

        for page_idx in range(max_pages):
            batch, obs_at = self.list_orders(
                status=status,
                reconciliation_status=reconciliation_status,
                after_id=cursor,
                limit=safe_limit,
            )
            for item in batch:
                oid = str(item.get("id") or "")
                if oid and oid not in seen_ids:
                    seen_ids.add(oid)
                    collected.append(item)
            if len(batch) < safe_limit:
                is_complete = True
                break
            next_cursor = str(batch[-1].get("id") or "")
            if not next_cursor or next_cursor == cursor:
                is_complete = True
                break
            cursor = next_cursor
            if page_idx == max_pages - 1:
                is_complete = False
        return collected, obs_at, is_complete

    def list_all_payments(
        self,
        *,
        status: str | None = None,
        order_id: str | None = None,
        page_size: int = 200,
        max_pages: int = 50,
    ) -> tuple[list[dict[str, Any]], datetime, bool]:
        """Walk cursor pagination (`after_id`) across payment pages up to `max_pages`."""
        safe_limit = max(1, min(page_size, 200))
        collected: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        cursor: str | None = None
        obs_at = datetime.now(UTC)
        is_complete = True

        for page_idx in range(max_pages):
            batch, obs_at = self.list_payments(
                status=status,
                order_id=order_id,
                after_id=cursor,
                limit=safe_limit,
            )
            for item in batch:
                pid = str(item.get("payment_id") or item.get("id") or "")
                if pid and pid not in seen_ids:
                    seen_ids.add(pid)
                    collected.append(item)
            if len(batch) < safe_limit:
                is_complete = True
                break
            next_cursor = str(batch[-1].get("payment_id") or batch[-1].get("id") or "")
            if not next_cursor or next_cursor == cursor:
                is_complete = True
                break
            cursor = next_cursor
            if page_idx == max_pages - 1:
                is_complete = False
        return collected, obs_at, is_complete

    def list_all_refunds(
        self,
        *,
        status: str | None = None,
        order_id: str | None = None,
        page_size: int = 200,
        max_pages: int = 50,
    ) -> tuple[list[dict[str, Any]], datetime, bool]:
        """Walk cursor pagination (`after_id`) across refund pages up to `max_pages`."""
        safe_limit = max(1, min(page_size, 200))
        collected: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        cursor: str | None = None
        obs_at = datetime.now(UTC)
        is_complete = True

        for page_idx in range(max_pages):
            batch, obs_at = self.list_refunds(
                status=status,
                order_id=order_id,
                after_id=cursor,
                limit=safe_limit,
            )
            for item in batch:
                rid = str(item.get("id") or item.get("refund_id") or "")
                if rid and rid not in seen_ids:
                    seen_ids.add(rid)
                    collected.append(item)
            if len(batch) < safe_limit:
                is_complete = True
                break
            next_cursor = str(batch[-1].get("id") or batch[-1].get("refund_id") or "")
            if not next_cursor or next_cursor == cursor:
                is_complete = True
                break
            cursor = next_cursor
            if page_idx == max_pages - 1:
                is_complete = False
        return collected, obs_at, is_complete

    def get_inventory(
        self, *, variant_id: str | None = None
    ) -> tuple[list[dict[str, Any]], datetime]:
        params = {"variant_id": variant_id} if variant_id else None
        raw, observed_at = self._request_json("/api/v1/service/inventory", params=params)
        if not isinstance(raw, list):
            raise CommerceConnectorError(
                "Invalid /service/inventory response type", retryable=False
            )
        return raw, observed_at

    def get_order_reservations(self, order_id: str) -> tuple[list[dict[str, Any]], datetime]:
        raw, observed_at = self._request_json(f"/api/v1/service/orders/{order_id}/reservations")
        if not isinstance(raw, list):
            raise CommerceConnectorError(
                "Invalid /service/orders/{id}/reservations response type", retryable=False
            )
        return raw, observed_at

    def get_order_timeline(self, order_id: str) -> dict[str, Any]:
        raw, observed_at = self._request_json(f"/api/v1/service/orders/{order_id}/timeline")
        return self._envelope(
            raw, observed_at, endpoint=f"/api/v1/service/orders/{order_id}/timeline"
        )

    def get_voucher_redemptions(self) -> dict[str, Any]:
        raw, observed_at = self._request_json("/api/v1/service/vouchers/redemptions")
        return self._envelope(raw, observed_at, endpoint="/api/v1/service/vouchers/redemptions")

    def get_live_sessions(self) -> dict[str, Any]:
        raw, observed_at = self._request_json("/api/v1/service/live-sessions")
        return self._envelope(raw, observed_at, endpoint="/api/v1/service/live-sessions")
