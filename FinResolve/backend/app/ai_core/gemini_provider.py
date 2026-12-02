"""Google endpoints used by the managed gateway. Keep provider bodies and keys private."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from http.client import HTTPSConnection
from typing import Any, cast
from urllib.parse import urlencode

import google.auth
import httpx
from google.auth.transport.requests import Request as GoogleRequest

from app.ai_core.gemini_types import GatewayError, Generation, TaskProfile, Usage

API = "https://generativelanguage.googleapis.com/v1beta/models"
MODEL_PATTERN = r"^gemini-[a-z0-9][a-z0-9.-]{0,91}$"
LOOKUP_SCOPE = "https://www.googleapis.com/auth/cloud-platform.read-only"
OUTPUT_LIMIT = 1536


def project_for_key(key: str) -> tuple[str, str]:
    """LookupKey requires separate operator-provisioned IAM, even with a valid Gemini key."""
    # Do not use an HTTP client with URL logging: this Google method takes keyString in the URL.
    connection = HTTPSConnection("apikeys.googleapis.com", timeout=8)
    try:
        credentials, _ = google.auth.default(scopes=[LOOKUP_SCOPE])
        credentials.refresh(GoogleRequest())  # type: ignore[no-untyped-call]
        if not credentials.token:
            raise GatewayError("PROJECT_LOOKUP_CREDENTIALS_REQUIRED")
        path = "/v2/keys:lookupKey?" + urlencode({"keyString": key})
        connection.request("GET", path, headers={"Authorization": f"Bearer {credentials.token}"})
        response = connection.getresponse()
        if response.status != 200:
            raise GatewayError("PROJECT_LOOKUP_REJECTED", response.status)
        body = json.loads(response.read(16_384))
        match = re.fullmatch(r"projects/(\d{1,24})/locations/[a-z0-9-]+", body.get("parent", ""))
        name = body.get("name", "")
        if not match or not re.fullmatch(re.escape(match[0]) + r"/keys/[a-zA-Z0-9-]{1,90}", name):
            raise GatewayError("PROJECT_LOOKUP_MISSING_KEY")
        return match[1], name
    except GatewayError:
        raise
    except Exception:
        # ADC and transport exceptions may contain credentials, URLs or provider bodies.
        raise GatewayError("PROJECT_LOOKUP_UNAVAILABLE") from None
    finally:
        connection.close()


def _details(response: httpx.Response) -> list[dict[str, Any]]:
    try:
        raw = response.json()["error"].get("details", [])
        return [item for item in raw if isinstance(item, dict)]
    except (TypeError, AttributeError, ValueError, KeyError):
        return []


def _retry_after(response: httpx.Response, details: list[dict[str, Any]]) -> float:
    retry_after = response.headers.get("Retry-After", "")
    numeric = re.fullmatch(r"\d+(?:\.\d+)?", retry_after)
    if numeric:
        seconds: float = float(retry_after)
    else:
        try:
            seconds = (parsedate_to_datetime(retry_after) - datetime.now(UTC)).total_seconds()
        except (ValueError, TypeError, OverflowError):
            seconds = 0
    for item in details:
        delay = str(item.get("retryDelay", ""))
        if re.fullmatch(r"\d+(?:\.\d+)?s", delay):
            seconds = max(seconds, float(delay[:-1]))
    return min(seconds, 86_400)


def _request(
    client: httpx.Client,
    method: str,
    url: str,
    key: str,
    payload: dict[str, Any] | None = None,
    *,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    try:
        kwargs: dict[str, Any] = {"timeout": timeout_seconds} if timeout_seconds is not None else {}
        response = client.request(
            method,
            url,
            headers={"x-goog-api-key": key},
            json=payload,
            follow_redirects=False,
            **kwargs,
        )
    except httpx.TimeoutException:
        raise GatewayError("PROVIDER_TIMEOUT") from None
    except httpx.RequestError:
        raise GatewayError("PROVIDER_UNAVAILABLE") from None

    status = response.status_code
    if status >= 300:
        details = _details(response)
        retry_after = _retry_after(response, details)
        reasons = {str(item.get("reason")) for item in details}
        if status == 429:
            daily = any("perday" in str(item).lower().replace("_", "") for item in details)
            # An unscoped 429 may be a project-wide spend cap rather than model quota.
            scoped = any(
                isinstance(violation.get("quotaDimensions"), dict)
                and bool(violation["quotaDimensions"].get("model"))
                for item in details
                for violation in (item.get("violations") or [])
                if isinstance(violation, dict)
            )
            if daily:
                code = "QUOTA_DAILY" if scoped else "QUOTA_PROJECT_DAILY"
            else:
                code = "QUOTA_MODEL" if scoped else "QUOTA_PROJECT"
            raise GatewayError(code, status, retry_after)
        if status in (401, 403) or "API_KEY_INVALID" in reasons:
            raise GatewayError(
                "KEY_REJECTED",
                status,
                invalid_credential=status == 401 or "API_KEY_INVALID" in reasons,
            )
        if status == 404:
            raise GatewayError("MODEL_UNAVAILABLE", status)
        if status >= 500:
            raise GatewayError("PROVIDER_UNAVAILABLE", status, retry_after)
        raise GatewayError("REQUEST_REJECTED", status)

    try:
        body = response.json()
        if isinstance(body, dict):
            return cast(dict[str, Any], body)
    except ValueError:
        pass
    raise GatewayError("INVALID_RESPONSE", status)


def check_models(client: httpx.Client, key: str, models: list[str]) -> None:
    for model in models:
        if not re.fullmatch(MODEL_PATTERN, model) or model.endswith("-latest"):
            raise GatewayError("INVALID_MODEL")
        body = _request(client, "GET", f"{API}/{model}", key)
        methods = body.get("supportedGenerationMethods") or []
        if not {"generateContent", "countTokens"}.issubset(methods):
            raise GatewayError("MODEL_UNAVAILABLE")


def catalog_page(
    client: httpx.Client, key: str, page_token: str | None
) -> tuple[dict[str, Any], str | None]:
    params = {"pageSize": "100"}
    if page_token:
        params["pageToken"] = page_token
    body = _request(client, "GET", f"{API}?{urlencode(params)}", key)
    models = body.get("models", [])
    if not isinstance(models, list):
        raise GatewayError("INVALID_RESPONSE")
    catalog: dict[str, Any] = {}
    for item in models:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            continue
        model = item["name"].removeprefix("models/")
        if not re.fullmatch(MODEL_PATTERN, model) or model.endswith("-latest"):
            continue
        methods = item.get("supportedGenerationMethods")
        if not isinstance(methods, list):
            continue
        facts: dict[str, Any] = {
            "methods": [
                method for method in ("generateContent", "countTokens") if method in methods
            ]
        }
        for provider_field, field in (
            ("inputTokenLimit", "input_limit"),
            ("outputTokenLimit", "output_limit"),
        ):
            value = item.get(provider_field)
            if type(value) is int and value > 0:
                facts[field] = value
        if type(item.get("thinking")) is bool:
            facts["thinking"] = item["thinking"]
        catalog[model] = facts
    next_token = body.get("nextPageToken")
    if next_token is not None and (not isinstance(next_token, str) or len(next_token) > 1024):
        raise GatewayError("INVALID_RESPONSE")
    return catalog, next_token or None


def thinking_configuration(
    model: str, level: str = "LOW", budget: int = 256
) -> dict[str, Any] | None:
    if model in {
        "gemini-3.6-flash",
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
    }:
        return {"thinkingLevel": level}
    if model in {"gemini-2.5-flash", "gemini-2.5-pro"}:
        return {"thinkingBudget": budget}
    return None


def generation_payload(
    model: str,
    system: str,
    message: str,
    profile: TaskProfile | None = None,
    *,
    adaptive_thinking: bool = False,
) -> dict[str, Any]:
    config: dict[str, Any] = {
        "temperature": 0.1,
        "maxOutputTokens": profile.max_output if profile else OUTPUT_LIMIT,
        "responseMimeType": "application/json",
    }
    level = profile.thinking_level if profile else "LOW"
    if (
        adaptive_thinking
        and profile is not None
        and profile.name == "ECONOMY"
        and model in {"gemini-3.1-flash-lite", "gemini-3.5-flash-lite"}
    ):
        level = "MINIMAL"
    thinking = thinking_configuration(
        model,
        level,
        profile.thinking_budget if profile and adaptive_thinking else 256,
    )
    if thinking is not None:
        config["thinkingConfig"] = thinking
    return {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": message}]}],
        "generationConfig": config,
    }


def count_input(
    client: httpx.Client,
    key: str,
    model: str,
    payload: dict[str, Any],
    *,
    timeout_seconds: float | None = None,
) -> int:
    body = _request(
        client,
        "POST",
        f"{API}/{model}:countTokens",
        key,
        {"generateContentRequest": {"model": f"models/{model}", **payload}},
        timeout_seconds=timeout_seconds,
    )
    count = body.get("totalTokens")
    if type(count) is not int or not 0 < count <= 2_147_483_647:
        raise GatewayError("INVALID_TOKEN_COUNT", 200)
    return count


def generate(
    client: httpx.Client,
    key: str,
    model: str,
    payload: dict[str, Any],
    *,
    timeout_seconds: float | None = None,
) -> Generation:
    if not re.fullmatch(MODEL_PATTERN, model):
        raise GatewayError("INVALID_MODEL")
    body = _request(
        client,
        "POST",
        f"{API}/{model}:generateContent",
        key,
        payload,
        timeout_seconds=timeout_seconds,
    )
    return parse_generation(body)


def parse_generation(body: dict[str, Any]) -> Generation:
    usage = Usage.from_metadata(body.get("usageMetadata"))
    raw_model = body.get("modelVersion")
    version = (
        raw_model if isinstance(raw_model, str) and re.fullmatch(MODEL_PATTERN, raw_model) else None
    )
    reason = None
    try:
        candidate = body["candidates"][0]
        raw_reason = candidate.get("finishReason")
        if isinstance(raw_reason, str) and re.fullmatch(r"[A-Z_]{1,32}", raw_reason):
            reason = raw_reason
        if reason == "MAX_TOKENS":
            return Generation("", usage, "OUTPUT_TRUNCATED", version, reason)
        parts = candidate["content"]["parts"]
        text = "".join(p["text"] for p in parts if "text" in p and not p.get("thought"))
        if text.strip():
            return Generation(text, usage, model_version=version, finish_reason=reason)
    except (KeyError, IndexError, TypeError, AttributeError):
        pass
    return Generation("", usage, "EMPTY_OUTPUT", version, reason)


def local_input_bound(payload: dict[str, Any]) -> int:
    """Conservative plain-text exposure bound over wire bytes and fixed framing allowance."""
    return len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 256
