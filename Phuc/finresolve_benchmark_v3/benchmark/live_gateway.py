"""Authorized Gemini Live Benchmark Gateway, Quota Guard & Persistent Request Ledger (V3.7.0).

Prompt 18.6 Phases 4 & 5 (Sections 11–17):
  - Fail-closed authorization requiring all 11 operator/preflight preconditions.
  - Free-Tier safety: `FREE_TIER_STATUS_OPERATOR_DECLARED` (never fabricates $0 actual billing).
  - Thread-safe `QuotaGuard` tracking RPM, TPM, RPD (with safety margin), max_total_requests,
    max_total_tokens, countTokens vs generateContent separately, retries, failures, in-flight
    reservations, and `UNKNOWN_USAGE` (never refunds quota on unknown usage).
  - HTTP 429 classification (`PER_MINUTE_RATE_LIMIT`, `TOKEN_LIMIT`, `DAILY_QUOTA_EXHAUSTED`,
    `TEMPORARY_PROVIDER_OVERLOAD`, `UNKNOWN_RESOURCE_EXHAUSTION`) with Retry-After support.
  - `PersistentRequestLedger` writing all 22 required fields per physical request with zero
    API key or Authorization header persistence.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
ALLOWED_PROVIDER_HOSTS = frozenset({"generativelanguage.googleapis.com"})
_MODEL_URL_RE = re.compile(r"/models/([^/:?]+)(?::([A-Za-z0-9_]+))?")

ALLOWED_GEMINI_ENV_EXACT = frozenset(
    {"GEMINI_API_KEYS", "GEMINI_DYNAMIC_ROUTING_ENABLED"}
)
ALLOWED_GEMINI_ENV_PREFIXES = (
    "GEMINI_GATEWAY_",
    "GEMINI_BUDGET_",
    "GEMINI_API_KEY_",
)


def validate_provider_endpoint(url: str) -> None:
    """Enforce strict network boundary: credentials may ONLY be sent to allowed Google API hosts over HTTPS."""
    parsed = urlparse(str(url or ""))
    host = (parsed.hostname or "").lower()
    if parsed.scheme.lower() != "https" or host not in ALLOWED_PROVIDER_HOSTS:
        raise LiveAuthorizationError(
            f"NETWORK_BOUNDARY_VIOLATION:DISALLOWED_PROVIDER_ENDPOINT:{parsed.scheme}://{host}"
        )


def estimate_request_token_exposure(
    body_json: dict[str, Any] | None,
    *,
    model_id: str | None = None,
    request_kind: str = "generateContent",
) -> int:
    """Conservative pre-dispatch token exposure bound (Prompt 18.8 Section 6).

    Combines:
      - Conservative input token bound (char_len // 3 + safety margin)
      - Declared `generationConfig.maxOutputTokens` (or conservative default 1024)
      - Declared `generationConfig.thinkingConfig.thinkingBudget` (or model-appropriate upper bound)
    Non-generation requests (`listModels`, `countTokens`) have 0 generation token exposure.
    """
    if request_kind in ("listModels", "countTokens", "catalog_discovery"):
        return 0
    if not isinstance(body_json, dict):
        return 1024
    serialized = json.dumps(body_json, ensure_ascii=False)
    # Conservative input bound (~3 chars/token + 64 framing overhead)
    input_bound = max(64, (len(serialized) // 3) + 64)
    gen_cfg = body_json.get("generationConfig") if isinstance(body_json.get("generationConfig"), dict) else {}
    max_out = gen_cfg.get("maxOutputTokens")
    output_bound = max(64, int(max_out)) if isinstance(max_out, (int, float)) and max_out > 0 else 1024

    think_cfg = gen_cfg.get("thinkingConfig") if isinstance(gen_cfg.get("thinkingConfig"), dict) else {}
    think_budget = think_cfg.get("thinkingBudget")
    if isinstance(think_budget, (int, float)) and think_budget >= 0:
        thinking_bound = int(think_budget)
    else:
        level = str(think_cfg.get("thinkingLevel") or "").upper()
        if level == "HIGH":
            thinking_bound = 2048
        elif level == "MEDIUM":
            thinking_bound = 1024
        elif level in ("LOW", "MINIMAL"):
            thinking_bound = 512
        else:
            # Conservative model upper bound when thinkingConfig is omitted
            mid = str(model_id or "").lower()
            thinking_bound = 0 if "2.0-flash" in mid else 512
    return int(input_bound + output_bound + thinking_bound)


def parse_model_and_kind_from_url(url: str, method: str = "POST") -> tuple[str | None, str]:
    """Extract exact product-chosen (model_id, request_kind) from Gemini HTTP URL."""
    m = _MODEL_URL_RE.search(url or "")
    if m:
        model_id = m.group(1)
        action = m.group(2) or ("listModels" if method.upper() == "GET" else "generateContent")
        return model_id, action
    if "/models" in (url or "") and method.upper() == "GET":
        return None, "listModels"
    return None, "generateContent"


def load_gemini_only_env(
    env_path: Path,
    *,
    allow_unmapped_discovery: bool = False,
    allow_key_only: bool = False,
    overwrite: bool = False,
) -> dict[str, str]:
    """Import ONLY Gemini Gateway/Pool/Routing env vars from a .env file.

    Strictly ignores DATABASE_URL, COMMERCE_*, DEMO_APPROVAL_SECRET, MODEL_API_KEY,
    and all non-Gemini infrastructure variables so isolated benchmark DBs are never touched.
    Enforces GEMINI_GATEWAY_KEY_ONLY=false and GEMINI_GATEWAY_DISCOVER_UNMAPPED=false by default.
    Never logs or returns raw secret values.
    """
    from dotenv import dotenv_values

    imported_keys: dict[str, str] = {}
    if not env_path.is_file():
        return imported_keys
    raw = dotenv_values(env_path, interpolate=False)
    for name, value in raw.items():
        if value is None:
            continue
        if name in ALLOWED_GEMINI_ENV_EXACT or name.startswith(ALLOWED_GEMINI_ENV_PREFIXES):
            if name == "GEMINI_GATEWAY_DISCOVER_UNMAPPED" and not allow_unmapped_discovery:
                val = "false"
            elif name == "GEMINI_GATEWAY_KEY_ONLY" and not allow_key_only:
                val = "false"
            else:
                val = str(value)
            if overwrite or name not in os.environ:
                os.environ[name] = val
                imported_keys[name] = "<REDACTED>" if ("KEY" in name or "TOKEN" in name) else val
    if not allow_unmapped_discovery:
        os.environ["GEMINI_GATEWAY_DISCOVER_UNMAPPED"] = "false"
    if not allow_key_only:
        os.environ["GEMINI_GATEWAY_KEY_ONLY"] = "false"
    return imported_keys


def key_only_gateway_env(env_path: Path | None) -> dict[str, str]:
    """Load credentials and shared local ceilings for synthetic key-only runs."""
    from dotenv import dotenv_values

    raw = dict(os.environ)
    if env_path is not None:
        if not env_path.is_file():
            raise LiveAuthorizationError("GEMINI_ENV_FILE_MISSING")
        raw = dotenv_values(env_path, interpolate=False)
    allowed = {
        "GEMINI_API_KEYS", "GEMINI_GATEWAY_ENV_RPM", "GEMINI_GATEWAY_ENV_TPM", "GEMINI_GATEWAY_ENV_RPD",
    }
    config = {
        name: value for name, value in raw.items()
        if value and (name in allowed or re.fullmatch(r"GEMINI_API_KEY_[1-9][0-9]{0,3}", name))
    }
    single_key = raw.get("GEMINI_API_KEY")
    if single_key and not any(name.startswith("GEMINI_API_KEY") for name in config):
        config["GEMINI_API_KEY_1"] = single_key
    return config

# Synchronized with FinResolve/backend/app/ai_core/pricebook.py (Prompt 18.7.1 Section 6).
# `estimate_model_cost_usd()` delegates to product `standard_text_rates()` when available
# so there are NEVER two conflicting pricebooks!
MODEL_PRICEBOOK: dict[str, dict[str, Any]] = {
    "gemini-3.1-flash-lite": {
        "source": "https://ai.google.dev/gemini-api/docs/pricing",
        "verified_date": "2026-12-02",
        "input_per_1m_usd": 0.25,
        "output_per_1m_usd": 1.50,
        "thinking_per_1m_usd": 1.50,
        "cached_input_per_1m_usd": 0.025,
    },
    "gemini-3.1-flash-lite-preview": {
        "source": "https://ai.google.dev/gemini-api/docs/pricing",
        "verified_date": "2026-12-02",
        "input_per_1m_usd": 0.25,
        "output_per_1m_usd": 1.50,
        "thinking_per_1m_usd": 1.50,
        "cached_input_per_1m_usd": 0.025,
    },
    "gemini-3.5-flash-lite": {
        "source": "https://ai.google.dev/gemini-api/docs/pricing",
        "verified_date": "2026-12-02",
        "input_per_1m_usd": 0.30,
        "output_per_1m_usd": 2.50,
        "thinking_per_1m_usd": 2.50,
        "cached_input_per_1m_usd": 0.03,
    },
    "gemini-3.6-flash": {
        "source": "https://aistudio.google.com/docs/pricing#gemini-3.6-flash",
        "verified_date": "2026-11-30",
        "input_per_1m_usd": 0.75,
        "output_per_1m_usd": 3.75,
        "thinking_per_1m_usd": 3.75,
        "cached_input_per_1m_usd": 0.075,
    },
    "gemini-2.5-flash": {
        "source": "https://ai.google.dev/gemini-api/docs/pricing",
        "verified_date": "2026-12-02",
        "input_per_1m_usd": 0.30,
        "output_per_1m_usd": 2.50,
        "thinking_per_1m_usd": 2.50,
        "cached_input_per_1m_usd": 0.03,
    },
    "gemini-2.5-flash-lite": {
        "source": "https://ai.google.dev/gemini-api/docs/pricing",
        "verified_date": "2026-12-02",
        "input_per_1m_usd": 0.10,
        "output_per_1m_usd": 0.40,
        "thinking_per_1m_usd": 0.40,
        "cached_input_per_1m_usd": 0.025,
    },
    "gemini-2.5-pro": {
        "source": "https://ai.google.dev/gemini-api/docs/pricing",
        "verified_date": "2026-12-02",
        "input_per_1m_usd": 1.25,
        "output_per_1m_usd": 10.00,
        "thinking_per_1m_usd": 10.00,
        "cached_input_per_1m_usd": 0.3125,
    },
    "gemini-2.0-flash": {
        "source": "https://ai.google.dev/gemini-api/docs/pricing",
        "verified_date": "2026-12-02",
        "input_per_1m_usd": 0.10,
        "output_per_1m_usd": 0.40,
        "thinking_per_1m_usd": 0.0,
        "cached_input_per_1m_usd": 0.025,
    },
}


def estimate_model_cost_usd(
    model_id: str | None,
    *,
    input_tokens: int | None,
    output_tokens: int | None,
    thinking_tokens: int = 0,
    cached_tokens: int = 0,
    request_kind: str = "generateContent",
    dispatch_at: datetime | None = None,
    custom_pricebook: dict[str, dict[str, Any]] | None = None,
) -> tuple[float | None, str]:
    """Compute model-specific paid-equivalent cost using product pricebook first.

    Rules (Prompt 18.7.2 Section 5):
      - `countTokens` and `listModels` are NEVER billed as generation cost (returns 0.0).
      - Uses product `app.ai_core.pricebook.standard_text_rates(model, dispatch_at)` first.
      - Never double-counts thinking tokens (product `Usage` separates `output` and `thinking`).
      - Returns `(None, UNKNOWN_*)` if usage is missing or model pricing is unverified.
    """
    if request_kind in ("countTokens", "listModels", "catalog_discovery"):
        return 0.0, f"NON_GENERATION_REQUEST:{request_kind}"
    if not model_id or input_tokens is None or output_tokens is None:
        return None, "UNKNOWN_USAGE_OR_MODEL"
    mid = str(model_id).strip()
    at_ts = dispatch_at or datetime.now(timezone.utc)

    # 1. Prefer FinResolve product's official `app.ai_core.pricebook.standard_text_rates` (single source of truth)
    if custom_pricebook is None:
        try:
            import sys

            backend_root = str(Path(__file__).resolve().parents[3] / "FinResolve" / "backend")
            if backend_root not in sys.path:
                sys.path.insert(0, backend_root)
            from app.ai_core.gemini_types import Usage
            from app.ai_core.pricebook import standard_text_rates

            rates = standard_text_rates(mid, at_ts)
            if rates is not None:
                usage_obj = Usage(
                    input=int(input_tokens),
                    output=int(output_tokens),
                    thinking=max(0, int(thinking_tokens)),
                    cached=max(0, int(cached_tokens)),
                    total=int(input_tokens) + int(output_tokens) + max(0, int(thinking_tokens)),
                    completeness="COMPLETE",
                )
                ref = rates.reference_cost(usage_obj)
                if ref is not None:
                    return round(float(ref), 8), f"PRODUCT_PRICEBOOK:{rates.version}"
        except Exception:
            pass

    # 2. Synchronized fallback table (matches product pricebook rates exactly)
    pb = custom_pricebook if custom_pricebook is not None else MODEL_PRICEBOOK
    entry = pb.get(mid)
    if entry is None:
        return None, f"UNKNOWN_MODEL_PRICING:{mid}"
    billable_in = max(0, int(input_tokens) - max(0, int(cached_tokens)))
    cost = (
        (billable_in / 1_000_000.0) * float(entry["input_per_1m_usd"])
        + (max(0, int(cached_tokens)) / 1_000_000.0) * float(entry.get("cached_input_per_1m_usd", 0.0))
        + (max(0, int(output_tokens)) / 1_000_000.0) * float(entry["output_per_1m_usd"])
        + (max(0, int(thinking_tokens)) / 1_000_000.0) * float(entry.get("thinking_per_1m_usd", 0.0))
    )
    return round(cost, 8), f"ESTIMATED_FROM_PRICEBOOK:{entry.get('verified_date', 'unknown')}"


class LiveAuthorizationError(RuntimeError):
    """Raised when any mandatory live execution precondition is missing (fail closed)."""


class DailyQuotaExhaustedError(RuntimeError):
    """Raised when daily quota or campaign request/token cap is exhausted (`PAUSED_QUOTA_EXHAUSTED`)."""


class ProviderGatewayError(RuntimeError):
    """Raised on non-recoverable provider HTTP/timeout error."""


@dataclass(frozen=True)
class LiveAuthorizationContext:
    """All 11 mandatory preconditions required to authorize a live Gemini gateway."""

    live_mode_selected: bool = False
    operator_confirmed: bool = False
    api_key: str = ""
    model_id: str | None = None
    project_scope: str = "operator_declared_free_project"
    provider_mode: str = "LIVE_FREE_ONLY"
    quota_rpm: int | None = None
    quota_tpm: int | None = None
    quota_rpd: int | None = None
    daily_safety_margin: float = 0.1
    free_tier_policy_confirmed: bool = False
    max_paid_cost_usd: float = 0.0
    allow_paid_fallback: bool = False
    max_total_requests: int | None = None
    max_total_tokens: int | None = None
    database_isolation_passed: bool = False
    dataset_integrity_passed: bool = False
    oracle_readiness_passed: bool = False
    persistent_ledger_ready: bool = False
    max_retry_attempts: int = 2
    respect_retry_after: bool = True
    native_env_pool_mode: bool = False
    native_key_only_mode: bool = False

    def validate(self) -> list[str]:
        """Return list of missing/invalid preconditions; empty list means authorized."""
        errors: list[str] = []
        if not self.live_mode_selected:
            errors.append("LIVE_MODE_NOT_SELECTED")
        if not self.operator_confirmed:
            errors.append("OPERATOR_CONFIRMATION_REQUIRED")
        if not self.native_env_pool_mode:
            if not str(self.api_key or "").strip():
                errors.append("MISSING_GEMINI_API_KEY")
            if not str(self.model_id or "").strip():
                errors.append("MODEL_ID_NOT_SPECIFIED")
        if self.provider_mode != "LIVE_FREE_ONLY":
            errors.append(f"UNSUPPORTED_PROVIDER_MODE:{self.provider_mode}")
        if not self.free_tier_policy_confirmed:
            errors.append("FREE_TIER_POLICY_NOT_CONFIRMED")
        if self.allow_paid_fallback:
            errors.append("PAID_FALLBACK_FORBIDDEN_IN_FREE_ONLY")
        if self.max_paid_cost_usd > 0:
            errors.append("MAX_PAID_COST_MUST_BE_ZERO_IN_FREE_ONLY")
        if self.quota_rpm is None or self.quota_rpm <= 0:
            errors.append("QUOTA_RPM_NOT_CONFIGURED")
        if self.quota_rpd is None or self.quota_rpd <= 0:
            errors.append("QUOTA_RPD_NOT_CONFIGURED")
        if self.native_key_only_mode and not self.native_env_pool_mode:
            errors.append("KEY_ONLY_REQUIRES_NATIVE_ENV_POOL")
        if self.max_total_requests is None:
            if not self.native_key_only_mode:
                errors.append("MAX_TOTAL_REQUESTS_NOT_CONFIGURED")
        elif self.max_total_requests <= 0:
            errors.append("MAX_TOTAL_REQUESTS_NOT_CONFIGURED")
        if self.max_total_tokens is None or self.max_total_tokens <= 0:
            errors.append("MAX_TOTAL_TOKENS_NOT_CONFIGURED")
        if not self.database_isolation_passed:
            errors.append("DATABASE_ISOLATION_NOT_PASSED")
        if not self.dataset_integrity_passed:
            errors.append("DATASET_INTEGRITY_NOT_PASSED")
        if not self.oracle_readiness_passed:
            errors.append("ORACLE_READINESS_NOT_PASSED")
        if not self.persistent_ledger_ready:
            errors.append("PERSISTENT_LEDGER_NOT_READY")
        return errors


@dataclass(frozen=True)
class LedgerEntry:
    """Exact 22-field persistent physical request record (Prompt 18.6 Section 17)."""

    request_id: str
    campaign_id: str
    task_id: str
    trial_id: str
    architecture_id: str
    agent_id: str
    model_id: str
    provider_endpoint: str
    request_kind: str
    attempt_number: int
    reservation_id: str
    dispatch_timestamp: str
    completion_timestamp: str
    http_status: int | None
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    latency_ms: float
    retry_reason: str | None
    usage_status: str
    estimated_cost: float | None
    billing_status: str
    thinking_tokens: int | None = None
    cached_tokens: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class PersistentRequestLedger:
    """Append-only durable JSONL ledger for every physical Gemini API request."""

    def __init__(self, model_requests_path: Path, quota_ledger_path: Path) -> None:
        self.model_requests_path = model_requests_path
        self.quota_ledger_path = quota_ledger_path
        self.model_requests_path.parent.mkdir(parents=True, exist_ok=True)
        self.quota_ledger_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def append(self, entry: LedgerEntry, *, quota_snapshot: dict[str, Any] | None = None) -> None:
        row = entry.to_dict()
        # Defensive secret redaction check: never persist API keys or bearer headers
        serialized = json.dumps(row, ensure_ascii=False)
        if "AIza" in serialized or "Bearer " in serialized or "x-goog-api-key" in serialized:
            raise LiveAuthorizationError("SECRET_LEAKAGE_BLOCKED_IN_LEDGER")
        with self._lock:
            with self.model_requests_path.open("a", encoding="utf-8") as fh:
                fh.write(serialized + "\n")
                fh.flush()
            q_row = {
                "timestamp": entry.completion_timestamp,
                "request_id": entry.request_id,
                "reservation_id": entry.reservation_id,
                "request_kind": entry.request_kind,
                "http_status": entry.http_status,
                "total_tokens": entry.total_tokens,
                "usage_status": entry.usage_status,
                "quota_snapshot": quota_snapshot or {},
            }
            with self.quota_ledger_path.open("a", encoding="utf-8") as qf:
                qf.write(json.dumps(q_row, ensure_ascii=False) + "\n")
                qf.flush()

    def record_reservation(
        self,
        *,
        reservation_id: str,
        campaign_id: str,
        task_id: str,
        model_id: str,
        request_kind: str,
        estimated_tokens: int,
        project_id: str | None = None,
        is_retry: bool = False,
    ) -> None:
        """Persist reservation BEFORE outbound dispatch so process crash never loses accounting (P0.2)."""
        row = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event": "RESERVED_IN_FLIGHT",
            "reservation_id": reservation_id,
            "campaign_id": campaign_id,
            "task_id": task_id,
            "project_id": project_id,
            "model_id": model_id,
            "request_kind": request_kind,
            "estimated_tokens": int(estimated_tokens),
            "is_retry": bool(is_retry),
        }
        with self._lock:
            with self.quota_ledger_path.open("a", encoding="utf-8") as qf:
                qf.write(json.dumps(row, ensure_ascii=False) + "\n")
                qf.flush()

    def load_entries(self) -> list[dict[str, Any]]:
        if not self.model_requests_path.is_file():
            return []
        return [
            json.loads(line)
            for line in self.model_requests_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def load_quota_events(self) -> list[dict[str, Any]]:
        if not self.quota_ledger_path.is_file():
            return []
        return [
            json.loads(line)
            for line in self.quota_ledger_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]


def classify_http_429(response_text: str, headers: dict[str, str] | None = None) -> str:
    """Classify HTTP 429 into one of the 5 Section 16 categories."""
    txt = (response_text or "").lower()
    if any(k in txt for k in ("per day", "daily", "rpd", "requestsperday", "quota_limit_day")):
        return "DAILY_QUOTA_EXHAUSTED"
    if any(k in txt for k in ("token", "tpm", "tokensperminute")):
        return "TOKEN_LIMIT"
    if any(k in txt for k in ("per minute", "rpm", "requestsperminute", "rate limit")):
        return "PER_MINUTE_RATE_LIMIT"
    if any(k in txt for k in ("overload", "temporarily", "capacity", "unavailable")):
        return "TEMPORARY_PROVIDER_OVERLOAD"
    return "UNKNOWN_RESOURCE_EXHAUSTION"


def _parse_retry_after(headers: dict[str, str] | None) -> float | None:
    if not headers:
        return None
    for k, v in headers.items():
        if k.lower() == "retry-after":
            try:
                return max(0.0, float(v))
            except ValueError:
                return None
    return None


class QuotaGuard:
    """Thread-safe quota admission & reservation manager per (project_scope, model_id, request_kind)."""

    def __init__(
        self,
        *,
        project_scope: str,
        model_id: str,
        rpm: int,
        tpm: int | None,
        rpd: int,
        daily_safety_margin: float = 0.1,
        max_total_requests: int | None = 1000,
        max_total_tokens: int = 1_000_000,
        clock: Any | None = None,
    ) -> None:
        self.project_scope = project_scope
        self.model_id = model_id
        self.rpm = int(rpm)
        self.tpm = int(tpm) if tpm is not None and tpm > 0 else None
        self.rpd = int(rpd)
        self.effective_rpd = max(1, int(self.rpd * (1.0 - max(0.0, min(0.5, daily_safety_margin)))))
        self.max_total_requests = int(max_total_requests) if max_total_requests is not None else None
        self.max_total_tokens = int(max_total_tokens)
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()

        self._minute_req_ts: deque[float] = deque()
        self._minute_tok_events: deque[tuple[float, int]] = deque()
        self._in_flight: dict[str, dict[str, Any]] = {}
        self._restored_request_ids: set[str] = set()
        self._restored_reservation_ids: set[str] = set()
        self.daily_requests = 0
        self.total_requests = 0
        self.generate_requests = 0
        self.count_token_requests = 0
        self.discovery_requests = 0
        self.retry_requests = 0
        self.failed_requests = 0
        self.unknown_usage_requests = 0
        self.unresolved_reservations = 0
        self.reserved_unknown_tokens = 0
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.total_thinking_tokens = 0
        self.total_tokens = 0
        self.project_model_usage: dict[str, dict[str, int]] = {}

    def _prune_minute_window(self, now: float) -> None:
        cutoff = now - 60.0
        while self._minute_req_ts and self._minute_req_ts[0] < cutoff:
            self._minute_req_ts.popleft()
        while self._minute_tok_events and self._minute_tok_events[0][0] < cutoff:
            self._minute_tok_events.popleft()

    def _bump_project_model(self, project_id: str, model_id: str, *, requests: int = 1, tokens: int = 0) -> None:
        key = f"{project_id or self.project_scope}::{model_id or self.model_id}"
        bucket = self.project_model_usage.setdefault(key, {"requests": 0, "tokens": 0})
        bucket["requests"] += int(requests)
        bucket["tokens"] += max(0, int(tokens))

    def restore_from_ledger(
        self,
        ledger: PersistentRequestLedger,
        *,
        campaign_id: str | None = None,
    ) -> dict[str, Any]:
        """Idempotently restore ALL consumed quota, retries, failures & unresolved in-flight reservations.

        Prompt 18.7.2 Section 6:
          - Restores completed requests, failed requests, retries, unknown usage, and
            `RESERVED_IN_FLIGHT` reservations that never received a terminal response (process crash).
          - Never refunds unresolved reservations and never double-counts a reservation that
            subsequently completed (deduped by `reservation_id` and `request_id`).
          - Counts campaign-wide budget across ALL models routed by the product (no model filter drop!).
        """
        entries = ledger.load_entries()
        quota_events = ledger.load_quota_events()
        today_utc = datetime.now(timezone.utc).date().isoformat()
        with self._lock:
            terminal_res_ids: set[str] = set()
            for e in entries:
                if campaign_id is not None and str(e.get("campaign_id") or "") != campaign_id:
                    continue
                res_id = str(e.get("reservation_id") or "")
                req_id = str(e.get("request_id") or "")
                if res_id:
                    terminal_res_ids.add(res_id)
                dedup_key = req_id or res_id
                if dedup_key and dedup_key in self._restored_request_ids:
                    continue
                if dedup_key:
                    self._restored_request_ids.add(dedup_key)
                if res_id:
                    self._restored_reservation_ids.add(res_id)

                self.total_requests += 1
                ts = str(e.get("dispatch_timestamp") or "")
                if ts.startswith(today_utc):
                    self.daily_requests += 1
                rk = str(e.get("request_kind") or "generateContent")
                if rk == "countTokens":
                    self.count_token_requests += 1
                elif rk in ("listModels", "catalog_discovery"):
                    self.discovery_requests += 1
                else:
                    self.generate_requests += 1
                if int(e.get("attempt_number") or 1) > 1:
                    self.retry_requests += 1
                hs = e.get("http_status")
                if hs is None or int(hs) >= 400:
                    self.failed_requests += 1
                used_tok = 0
                if rk in ("countTokens", "listModels", "catalog_discovery"):
                    used_tok = 0
                elif str(e.get("usage_status") or "") == "UNKNOWN_USAGE" or e.get("input_tokens") is None:
                    self.unknown_usage_requests += 1
                    used_tok = 512
                    self.reserved_unknown_tokens += used_tok
                    self.total_tokens += used_tok
                else:
                    in_t = max(0, int(e.get("input_tokens") or 0))
                    out_t = max(0, int(e.get("output_tokens") or 0))
                    tot_t = max(in_t + out_t, int(e.get("total_tokens") or 0))
                    think_t = max(0, tot_t - (in_t + out_t))
                    self.total_input_tokens += in_t
                    self.total_output_tokens += out_t
                    self.total_thinking_tokens += think_t
                    self.total_tokens += tot_t
                    used_tok = tot_t
                self._bump_project_model(
                    str(e.get("project_id") or self.project_scope),
                    str(e.get("model_id") or self.model_id),
                    requests=1,
                    tokens=used_tok,
                )

            # Conservatively restore unresolved RESERVED_IN_FLIGHT reservations (crash before response)
            for ev in quota_events:
                if ev.get("event") != "RESERVED_IN_FLIGHT":
                    continue
                if campaign_id is not None and str(ev.get("campaign_id") or "") != campaign_id:
                    continue
                res_id = str(ev.get("reservation_id") or "")
                if not res_id or res_id in terminal_res_ids or res_id in self._restored_reservation_ids:
                    continue
                self._restored_reservation_ids.add(res_id)
                self.unresolved_reservations += 1
                self.total_requests += 1
                self.unknown_usage_requests += 1
                if bool(ev.get("is_retry")):
                    self.retry_requests += 1
                ts = str(ev.get("timestamp") or "")
                if ts.startswith(today_utc):
                    self.daily_requests += 1
                rk = str(ev.get("request_kind") or "generateContent")
                if rk == "countTokens":
                    self.count_token_requests += 1
                elif rk in ("listModels", "catalog_discovery"):
                    self.discovery_requests += 1
                else:
                    self.generate_requests += 1
                est_tok = 0 if rk in ("countTokens", "listModels", "catalog_discovery") else max(
                    0, int(ev.get("estimated_tokens") or 512)
                )
                self.reserved_unknown_tokens += est_tok
                self.total_tokens += est_tok
                self._bump_project_model(
                    str(ev.get("project_id") or self.project_scope),
                    str(ev.get("model_id") or self.model_id),
                    requests=1,
                    tokens=est_tok,
                )
            return self.snapshot_unlocked()

    def reserve(
        self,
        *,
        request_kind: str = "generateContent",
        estimated_tokens: int = 512,
        is_retry: bool = False,
    ) -> tuple[str | None, float]:
        """Reserve quota slot before outbound dispatch.

        Returns `(reservation_id, 0.0)` when admitted, or `(None, wait_ms)` when RPM/TPM
        window is currently full (caller MUST sleep and re-check `reserve()` before dispatch!).
        """
        with self._lock:
            now = float(self._clock())
            self._prune_minute_window(now)

            if self.daily_requests + len(self._in_flight) >= self.effective_rpd:
                raise DailyQuotaExhaustedError(
                    f"DAILY_QUOTA_EXHAUSTED: effective_rpd={self.effective_rpd} reached "
                    f"(used={self.daily_requests}, in_flight={len(self._in_flight)})"
                )
            if (self.max_total_requests is not None
                    and self.total_requests + len(self._in_flight) >= self.max_total_requests):
                raise DailyQuotaExhaustedError(
                    f"CAMPAIGN_MAX_REQUESTS_REACHED:{self.max_total_requests}"
                )
            in_flight_tokens = sum(int(r.get("estimated_tokens") or 0) for r in self._in_flight.values())
            if self.total_tokens + in_flight_tokens + estimated_tokens > self.max_total_tokens:
                raise DailyQuotaExhaustedError(
                    f"CAMPAIGN_MAX_TOKENS_REACHED:{self.max_total_tokens}"
                )

            wait_seconds = 0.0
            if len(self._minute_req_ts) + len(self._in_flight) >= self.rpm:
                oldest = self._minute_req_ts[0] if self._minute_req_ts else now
                wait_seconds = max(0.05, 60.0 - (now - oldest))

            if self.tpm is not None:
                used_tpm = sum(t for _, t in self._minute_tok_events) + sum(
                    r["estimated_tokens"] for r in self._in_flight.values()
                )
                if used_tpm + estimated_tokens > self.tpm:
                    oldest_tok = self._minute_tok_events[0][0] if self._minute_tok_events else now
                    wait_seconds = max(wait_seconds, max(0.05, 60.0 - (now - oldest_tok)))

            if wait_seconds > 0.0:
                return None, round(wait_seconds * 1000.0, 3)

            res_id = f"RES-{uuid.uuid4().hex[:12].upper()}"
            self._in_flight[res_id] = {
                "request_kind": request_kind,
                "estimated_tokens": estimated_tokens,
                "is_retry": is_retry,
                "reserved_at": now,
            }
            return res_id, 0.0

    def commit(
        self,
        reservation_id: str,
        *,
        request_kind: str,
        http_status: int | None,
        input_tokens: int | None,
        output_tokens: int | None,
        usage_status: str,
        thinking_tokens: int = 0,
        project_id: str | None = None,
        model_id: str | None = None,
    ) -> dict[str, Any]:
        """Finalize a reservation after response or failure. NEVER refunds UNKNOWN_USAGE."""
        with self._lock:
            now = float(self._clock())
            rec = self._in_flight.pop(reservation_id, None)
            est_tok = int(rec["estimated_tokens"]) if rec else 512
            is_retry = bool(rec["is_retry"]) if rec else False

            self._minute_req_ts.append(now)
            self.daily_requests += 1
            self.total_requests += 1
            if request_kind == "countTokens":
                self.count_token_requests += 1
            elif request_kind in ("listModels", "catalog_discovery"):
                self.discovery_requests += 1
            else:
                self.generate_requests += 1
            if is_retry:
                self.retry_requests += 1
            if http_status is None or http_status >= 400:
                self.failed_requests += 1

            used_tok = 0
            if request_kind in ("countTokens", "listModels", "catalog_discovery"):
                # Non-generation requests NEVER count as generation tokens or inference cost!
                used_tok = 0
            elif usage_status == "UNKNOWN_USAGE" or input_tokens is None or output_tokens is None:
                # Section 17: NEVER assume 0 tokens or refund reservation on UNKNOWN_USAGE!
                self.unknown_usage_requests += 1
                self.reserved_unknown_tokens += est_tok
                self.total_tokens += est_tok
                self._minute_tok_events.append((now, est_tok))
                used_tok = est_tok
            else:
                in_t = max(0, int(input_tokens))
                out_t = max(0, int(output_tokens))
                think_t = max(0, int(thinking_tokens or 0))
                used_tok = in_t + out_t + think_t
                self.total_input_tokens += in_t
                self.total_output_tokens += out_t
                self.total_thinking_tokens += think_t
                self.total_tokens += used_tok
                self._minute_tok_events.append((now, used_tok))

            self._bump_project_model(
                project_id or self.project_scope,
                model_id or ("catalog_discovery" if request_kind in ("listModels", "catalog_discovery") else self.model_id),
                requests=1,
                tokens=used_tok,
            )
            return self.snapshot_unlocked()

    def snapshot_unlocked(self) -> dict[str, Any]:
        return {
            "project_scope": self.project_scope,
            "model_id": self.model_id,
            "daily_requests": self.daily_requests,
            "effective_rpd": self.effective_rpd,
            "total_requests": self.total_requests,
            "generate_requests": self.generate_requests,
            "count_token_requests": self.count_token_requests,
            "discovery_requests": self.discovery_requests,
            "retry_requests": self.retry_requests,
            "failed_requests": self.failed_requests,
            "unknown_usage_requests": self.unknown_usage_requests,
            "unresolved_reservations": self.unresolved_reservations,
            "reserved_unknown_tokens": self.reserved_unknown_tokens,
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "total_thinking_tokens": self.total_thinking_tokens,
            "total_tokens": self.total_tokens,
            "in_flight": len(self._in_flight),
            "project_model_usage": dict(self.project_model_usage),
        }

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self.snapshot_unlocked()


class AuthorizedGeminiLiveGateway:
    """Official controlled Live Gemini Gateway (fail-closed unless fully authorized)."""

    def __init__(
        self,
        *,
        auth_context: LiveAuthorizationContext,
        ledger: PersistentRequestLedger,
        transport: httpx.BaseTransport | None = None,
        timeout_seconds: float = 20.0,
        sleep_fn: Any | None = None,
    ) -> None:
        errors = auth_context.validate()
        if errors:
            raise LiveAuthorizationError(
                f"LIVE_GATEWAY_AUTHORIZATION_FAILED: {', '.join(errors)}"
            )
        self.auth = auth_context
        self.ledger = ledger
        self._transport = transport
        self._timeout = float(timeout_seconds)
        self._sleep = sleep_fn or time.sleep
        self._outbound_client = None
        if self._transport is None and auth_context.native_key_only_mode:
            from app.ai_core.gemini_gateway import pooled_client

            # Capture before the runtime patches its internal client to use this transport.
            self._outbound_client = pooled_client()
        self.quota_guard = QuotaGuard(
            project_scope=auth_context.project_scope,
            model_id=str(auth_context.model_id),
            rpm=int(auth_context.quota_rpm or 1),
            tpm=auth_context.quota_tpm,
            rpd=int(auth_context.quota_rpd or 1),
            daily_safety_margin=auth_context.daily_safety_margin,
            max_total_requests=auth_context.max_total_requests,
            max_total_tokens=int(auth_context.max_total_tokens or 1),
        )
        # Restore any previously recorded ledger usage on startup/resume (Section 12)
        self.quota_guard.restore_from_ledger(ledger)
        self.quota_exhausted_reason: str | None = None

    def _estimate_paid_equivalent_cost(
        self,
        input_tokens: int | None,
        output_tokens: int | None,
        *,
        thinking_tokens: int = 0,
        cached_tokens: int = 0,
    ) -> float | None:
        cost, _ = estimate_model_cost_usd(
            self.auth.model_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            thinking_tokens=thinking_tokens,
            cached_tokens=cached_tokens,
        )
        return cost

    def generate(
        self,
        *,
        campaign_id: str,
        task_id: str,
        trial_id: str,
        architecture_id: str,
        agent_id: str,
        prompt: str,
        temperature: float = 0.0,
        max_output_tokens: int = 512,
    ) -> dict[str, Any]:
        """Dispatch a quota-guarded generateContent request and record it in the persistent ledger."""
        model_id = str(self.auth.model_id)
        endpoint = f"{GEMINI_API_BASE}/{model_id}:generateContent"
        max_attempts = max(1, int(self.auth.max_retry_attempts))
        total_quota_wait_ms = 0.0
        physical_requests = 0
        last_error: str | None = None

        for attempt in range(1, max_attempts + 1):
            # Re-check RPM/TPM admission after waiting until explicitly admitted (Section 12)
            res_id: str | None = None
            for _wait_iter in range(5):
                res_id, wait_ms = self.quota_guard.reserve(
                    request_kind="generateContent",
                    estimated_tokens=max(64, len(prompt) // 4 + max_output_tokens),
                    is_retry=(attempt > 1),
                )
                if res_id is not None:
                    break
                total_quota_wait_ms += wait_ms
                self._sleep(min(wait_ms / 1000.0, 5.0))
            if res_id is None:
                raise DailyQuotaExhaustedError("QUOTA_ADMISSION_TIMEOUT_AFTER_WAIT")

            req_id = f"REQ-{uuid.uuid4().hex[:12].upper()}"
            dispatch_ts = datetime.now(timezone.utc).isoformat()
            t0 = time.perf_counter()
            http_status: int | None = None
            in_tok: int | None = None
            out_tok: int | None = None
            tot_tok: int | None = None
            usage_status = "UNKNOWN_USAGE"
            retry_reason: str | None = None
            response_text = ""
            resp_headers: dict[str, str] = {}

            try:
                physical_requests += 1
                with httpx.Client(transport=self._transport, timeout=self._timeout) as client:
                    resp = client.post(
                        endpoint,
                        headers={
                            "Content-Type": "application/json",
                            "x-goog-api-key": self.auth.api_key,
                        },
                        json={
                            "contents": [{"parts": [{"text": prompt}]}],
                            "generationConfig": {
                                "temperature": temperature,
                                "maxOutputTokens": max_output_tokens,
                            },
                        },
                    )
                http_status = resp.status_code
                resp_headers = dict(resp.headers)
                response_text = resp.text
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
                completion_ts = datetime.now(timezone.utc).isoformat()

                if http_status == 200:
                    data = resp.json()
                    usage = data.get("usageMetadata") if isinstance(data, dict) else None
                    thinking_tok = 0
                    cached_tok = 0
                    if isinstance(usage, dict) and (
                        "promptTokenCount" in usage or "candidatesTokenCount" in usage
                    ):
                        in_tok = int(usage.get("promptTokenCount") or 0)
                        out_tok = int(usage.get("candidatesTokenCount") or 0)
                        thinking_tok = int(usage.get("thoughtsTokenCount") or 0)
                        cached_tok = int(usage.get("cachedContentTokenCount") or 0)
                        tot_tok = int(usage.get("totalTokenCount") or (in_tok + out_tok + thinking_tok))
                        usage_status = "ACTUAL_PROVIDER_USAGE"
                    else:
                        usage_status = "UNKNOWN_USAGE"

                    q_snap = self.quota_guard.commit(
                        res_id,
                        request_kind="generateContent",
                        http_status=http_status,
                        input_tokens=in_tok,
                        output_tokens=out_tok,
                        usage_status=usage_status,
                    )
                    est_cost = self._estimate_paid_equivalent_cost(
                        in_tok,
                        out_tok,
                        thinking_tokens=thinking_tok,
                        cached_tokens=cached_tok,
                    )
                    self.ledger.append(
                        LedgerEntry(
                            request_id=req_id,
                            campaign_id=campaign_id,
                            task_id=task_id,
                            trial_id=trial_id,
                            architecture_id=architecture_id,
                            agent_id=agent_id,
                            model_id=model_id,
                            provider_endpoint=endpoint,
                            request_kind="generateContent",
                            attempt_number=attempt,
                            reservation_id=res_id,
                            dispatch_timestamp=dispatch_ts,
                            completion_timestamp=completion_ts,
                            http_status=http_status,
                            input_tokens=in_tok,
                            output_tokens=out_tok,
                            total_tokens=tot_tok,
                            latency_ms=latency_ms,
                            retry_reason=None,
                            usage_status=usage_status,
                            estimated_cost=est_cost,
                            billing_status="FREE_TIER_STATUS_OPERATOR_DECLARED",
                        ),
                        quota_snapshot=q_snap,
                    )
                    text_out = ""
                    cands = data.get("candidates") if isinstance(data, dict) else None
                    if isinstance(cands, list) and cands:
                        parts = ((cands[0] or {}).get("content") or {}).get("parts") or []
                        if parts and isinstance(parts[0], dict):
                            text_out = str(parts[0].get("text") or "")
                    return {
                        "request_id": req_id,
                        "http_status": 200,
                        "text": text_out,
                        "input_tokens": in_tok,
                        "output_tokens": out_tok,
                        "total_tokens": tot_tok,
                        "usage_status": usage_status,
                        "billing_status": "FREE_TIER_STATUS_OPERATOR_DECLARED",
                        "model_latency_ms": latency_ms,
                        "quota_wait_ms": total_quota_wait_ms,
                        "physical_requests": physical_requests,
                    }

                # Error status handling
                if http_status == 429:
                    category = classify_http_429(response_text, resp_headers)
                    retry_reason = category
                    q_snap = self.quota_guard.commit(
                        res_id,
                        request_kind="generateContent",
                        http_status=http_status,
                        input_tokens=None,
                        output_tokens=None,
                        usage_status="UNKNOWN_USAGE",
                    )
                    self.ledger.append(
                        LedgerEntry(
                            request_id=req_id,
                            campaign_id=campaign_id,
                            task_id=task_id,
                            trial_id=trial_id,
                            architecture_id=architecture_id,
                            agent_id=agent_id,
                            model_id=model_id,
                            provider_endpoint=endpoint,
                            request_kind="generateContent",
                            attempt_number=attempt,
                            reservation_id=res_id,
                            dispatch_timestamp=dispatch_ts,
                            completion_timestamp=completion_ts,
                            http_status=http_status,
                            input_tokens=None,
                            output_tokens=None,
                            total_tokens=None,
                            latency_ms=latency_ms,
                            retry_reason=retry_reason,
                            usage_status="UNKNOWN_USAGE",
                            estimated_cost=None,
                            billing_status="FREE_TIER_STATUS_OPERATOR_DECLARED",
                        ),
                        quota_snapshot=q_snap,
                    )
                    if category == "DAILY_QUOTA_EXHAUSTED":
                        raise DailyQuotaExhaustedError("PROVIDER_HTTP_429_DAILY_QUOTA_EXHAUSTED")
                    last_error = f"HTTP_429:{category}"
                    if attempt < max_attempts:
                        ra = _parse_retry_after(resp_headers) if self.auth.respect_retry_after else None
                        backoff = ra if ra is not None else min(2.0 * attempt, 5.0)
                        total_quota_wait_ms += backoff * 1000.0
                        self._sleep(backoff)
                        continue
                    raise ProviderGatewayError(last_error)

                # Other HTTP errors (401/403/500/503)
                retry_reason = f"HTTP_{http_status}"
                q_snap = self.quota_guard.commit(
                    res_id,
                    request_kind="generateContent",
                    http_status=http_status,
                    input_tokens=None,
                    output_tokens=None,
                    usage_status="UNKNOWN_USAGE",
                )
                self.ledger.append(
                    LedgerEntry(
                        request_id=req_id,
                        campaign_id=campaign_id,
                        task_id=task_id,
                        trial_id=trial_id,
                        architecture_id=architecture_id,
                        agent_id=agent_id,
                        model_id=model_id,
                        provider_endpoint=endpoint,
                        request_kind="generateContent",
                        attempt_number=attempt,
                        reservation_id=res_id,
                        dispatch_timestamp=dispatch_ts,
                        completion_timestamp=completion_ts,
                        http_status=http_status,
                        input_tokens=None,
                        output_tokens=None,
                        total_tokens=None,
                        latency_ms=latency_ms,
                        retry_reason=retry_reason,
                        usage_status="UNKNOWN_USAGE",
                        estimated_cost=None,
                        billing_status="FREE_TIER_STATUS_OPERATOR_DECLARED",
                    ),
                    quota_snapshot=q_snap,
                )
                if http_status in (401, 403):
                    raise ProviderGatewayError(f"INVALID_API_KEY_OR_AUTH:HTTP_{http_status}")
                last_error = f"PROVIDER_HTTP_{http_status}"
                if http_status >= 500 and attempt < max_attempts:
                    backoff = min(1.0 * attempt, 4.0)
                    self._sleep(backoff)
                    continue
                raise ProviderGatewayError(last_error)

            except (httpx.TimeoutException, httpx.TransportError) as exc:
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
                completion_ts = datetime.now(timezone.utc).isoformat()
                q_snap = self.quota_guard.commit(
                    res_id,
                    request_kind="generateContent",
                    http_status=None,
                    input_tokens=None,
                    output_tokens=None,
                    usage_status="UNKNOWN_USAGE",
                )
                self.ledger.append(
                    LedgerEntry(
                        request_id=req_id,
                        campaign_id=campaign_id,
                        task_id=task_id,
                        trial_id=trial_id,
                        architecture_id=architecture_id,
                        agent_id=agent_id,
                        model_id=model_id,
                        provider_endpoint=endpoint,
                        request_kind="generateContent",
                        attempt_number=attempt,
                        reservation_id=res_id,
                        dispatch_timestamp=dispatch_ts,
                        completion_timestamp=completion_ts,
                        http_status=None,
                        input_tokens=None,
                        output_tokens=None,
                        total_tokens=None,
                        latency_ms=latency_ms,
                        retry_reason=type(exc).__name__,
                        usage_status="UNKNOWN_USAGE",
                        estimated_cost=None,
                        billing_status="FREE_TIER_STATUS_OPERATOR_DECLARED",
                    ),
                    quota_snapshot=q_snap,
                )
                last_error = f"TRANSPORT_ERROR:{type(exc).__name__}"
                if attempt < max_attempts:
                    self._sleep(min(1.0 * attempt, 3.0))
                    continue
                raise ProviderGatewayError(last_error) from exc

        raise ProviderGatewayError(last_error or "UNKNOWN_GATEWAY_FAILURE")

    def forward_raw_request(
        self,
        *,
        endpoint: str,
        body_json: dict[str, Any] | None = None,
        method: str = "POST",
        headers: dict[str, str] | None = None,
        request_kind: str | None = None,
        campaign_id: str = "LOCAL",
        task_id: str = "UNKNOWN",
        trial_id: str = "TRIAL",
        architecture_id: str = "FINRESOLVE_CURRENT_LIVE",
        agent_id: str = "managed_gemini_adapter",
        project_id: str | None = None,
        request_timeout_seconds: float | None = None,
    ) -> httpx.Response:
        """Pass-through quota-guarded Gemini HTTP dispatch preserving 100% of product routing & credentials.

        Prompt 18.7.2 Section 3:
          - Extracts actual `model_id` and `request_kind` from the product's HTTP URL/method;
            NEVER replaces product-chosen model, credential (`x-goog-api-key`), or `thinkingConfig`
            with fixed benchmark settings!
          - Supports GET `/v1beta/models` (catalog discovery), POST `:countTokens`, and POST `:generateContent`.
          - Persists `RESERVED_IN_FLIGHT` before outbound dispatch and records exact usage & cost.
        """
        # Strict network boundary: NEVER forward credentials to non-Google hosts (Prompt 18.8 Section 7)
        validate_provider_endpoint(endpoint)

        parsed_model, parsed_kind = parse_model_and_kind_from_url(endpoint, method=method)
        actual_model_id = parsed_model or (
            "catalog_discovery" if parsed_kind == "listModels" else str(self.auth.model_id or "dynamic-native-router")
        )
        actual_kind = request_kind or parsed_kind
        req_method = str(method or "POST").upper()

        est_tokens = estimate_request_token_exposure(
            body_json,
            model_id=actual_model_id,
            request_kind=actual_kind,
        )

        deadline = time.monotonic() + request_timeout_seconds if request_timeout_seconds is not None else None
        res_id: str | None = None
        # Catalog operations can wait for one full shared RPM window. Model calls
        # keep the shorter wait path under the investigation's own deadline.
        for _ in range(14 if self.auth.native_key_only_mode and actual_kind == "listModels" else 5):
            try:
                res_id, wait_ms = self.quota_guard.reserve(
                    request_kind=actual_kind,
                    estimated_tokens=est_tokens,
                    is_retry=False,
                )
            except DailyQuotaExhaustedError as exc:
                self.quota_exhausted_reason = str(exc)
                raise
            if res_id is not None:
                break
            delay = min(wait_ms / 1000.0, 5.0)
            if deadline is not None and time.monotonic() + delay >= deadline:
                raise httpx.PoolTimeout("Gemini quota wait exceeds the request deadline")
            self._sleep(delay)
        if res_id is None:
            self.quota_exhausted_reason = "QUOTA_ADMISSION_TIMEOUT_AFTER_WAIT"
            raise DailyQuotaExhaustedError(self.quota_exhausted_reason)

        # Persist reservation BEFORE outbound HTTP dispatch (Section 6)
        self.ledger.record_reservation(
            reservation_id=res_id,
            campaign_id=campaign_id,
            task_id=task_id,
            project_id=project_id or self.auth.project_scope,
            model_id=actual_model_id,
            request_kind=actual_kind,
            estimated_tokens=est_tokens,
        )

        req_id = f"REQ-{uuid.uuid4().hex[:12].upper()}"
        dispatch_dt = datetime.now(timezone.utc)
        dispatch_ts = dispatch_dt.isoformat()
        t0 = time.perf_counter()

        # Preserve product's exact headers (including product-selected x-goog-api-key!)
        outbound_headers: dict[str, str] = {}
        if headers:
            for k, v in headers.items():
                if k.lower() not in ("host", "content-length"):
                    outbound_headers[k] = v
        if not any(k.lower() == "x-goog-api-key" for k in outbound_headers):
            outbound_headers["x-goog-api-key"] = self.auth.api_key
        if req_method != "GET" and not any(k.lower() == "content-type" for k in outbound_headers):
            outbound_headers["Content-Type"] = "application/json"

        try:
            timeout = min(self._timeout, max(0.001, deadline - time.monotonic())) if deadline is not None else self._timeout
            request_kwargs = {
                "headers": outbound_headers,
                "timeout": timeout,
                "follow_redirects": False,
            }
            if body_json is not None:
                request_kwargs["json"] = body_json
            if self._outbound_client is not None:
                resp = self._outbound_client.request(req_method, endpoint, **request_kwargs)
            else:
                with httpx.Client(transport=self._transport) as client:
                    resp = client.request(req_method, endpoint, **request_kwargs)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            completion_ts = datetime.now(timezone.utc).isoformat()
            q_snap = self.quota_guard.commit(
                res_id,
                request_kind=actual_kind,
                http_status=None,
                input_tokens=None,
                output_tokens=None,
                usage_status="UNKNOWN_USAGE",
                project_id=project_id or self.auth.project_scope,
                model_id=actual_model_id,
            )
            self.ledger.append(
                LedgerEntry(
                    request_id=req_id,
                    campaign_id=campaign_id,
                    task_id=task_id,
                    trial_id=trial_id,
                    architecture_id=architecture_id,
                    agent_id=agent_id,
                    model_id=actual_model_id,
                    provider_endpoint=endpoint,
                    request_kind=actual_kind,
                    attempt_number=1,
                    reservation_id=res_id,
                    dispatch_timestamp=dispatch_ts,
                    completion_timestamp=completion_ts,
                    http_status=None,
                    input_tokens=None,
                    output_tokens=None,
                    total_tokens=None,
                    latency_ms=latency_ms,
                    retry_reason=type(exc).__name__,
                    usage_status="UNKNOWN_USAGE",
                    estimated_cost=None,
                    billing_status="FREE_TIER_STATUS_OPERATOR_DECLARED",
                ),
                quota_snapshot=q_snap,
            )
            if self.auth.native_key_only_mode:
                if isinstance(exc, httpx.TimeoutException):
                    raise httpx.ReadTimeout("Gemini provider timeout") from None
                raise httpx.TransportError("Gemini provider transport error") from None
            raise ProviderGatewayError(f"TRANSPORT_ERROR:{type(exc).__name__}") from exc

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        completion_ts = datetime.now(timezone.utc).isoformat()
        in_tok: int | None = None
        out_tok: int | None = None
        tot_tok: int | None = None
        thinking_tok = 0
        cached_tok = 0
        usage_status = "UNKNOWN_USAGE"
        if resp.status_code == 200:
            try:
                data = resp.json()
            except Exception:
                data = {}
            usage = data.get("usageMetadata") if isinstance(data, dict) else None
            if actual_kind == "listModels":
                in_tok = 0
                out_tok = 0
                tot_tok = 0
                usage_status = "METADATA_DISCOVERY"
            elif actual_kind == "countTokens" and isinstance(data, dict) and "totalTokens" in data:
                in_tok = int(data["totalTokens"])
                out_tok = 0
                tot_tok = in_tok
                usage_status = "ACTUAL_PROVIDER_COUNT_TOKENS"
            elif isinstance(usage, dict) and ("promptTokenCount" in usage or "candidatesTokenCount" in usage):
                in_tok = int(usage.get("promptTokenCount") or 0)
                out_tok = int(usage.get("candidatesTokenCount") or 0)
                thinking_tok = int(usage.get("thoughtsTokenCount") or 0)
                cached_tok = int(usage.get("cachedContentTokenCount") or 0)
                tot_tok = int(usage.get("totalTokenCount") or (in_tok + out_tok + thinking_tok))
                usage_status = "ACTUAL_PROVIDER_USAGE"

        q_snap = self.quota_guard.commit(
            res_id,
            request_kind=actual_kind,
            http_status=resp.status_code,
            input_tokens=in_tok,
            output_tokens=out_tok,
            usage_status=usage_status,
            thinking_tokens=thinking_tok,
            project_id=project_id or self.auth.project_scope,
            model_id=actual_model_id,
        )
        quota_error = classify_http_429(resp.text, dict(resp.headers)) if resp.status_code == 429 else None
        est_cost, _ = estimate_model_cost_usd(
            actual_model_id,
            input_tokens=in_tok,
            output_tokens=out_tok,
            thinking_tokens=thinking_tok,
            cached_tokens=cached_tok,
            request_kind=actual_kind,
            dispatch_at=dispatch_dt,
        )
        self.ledger.append(
            LedgerEntry(
                request_id=req_id,
                campaign_id=campaign_id,
                task_id=task_id,
                trial_id=trial_id,
                architecture_id=architecture_id,
                agent_id=agent_id,
                model_id=actual_model_id,
                provider_endpoint=endpoint,
                request_kind=actual_kind,
                attempt_number=1,
                reservation_id=res_id,
                dispatch_timestamp=dispatch_ts,
                completion_timestamp=completion_ts,
                http_status=resp.status_code,
                input_tokens=in_tok,
                output_tokens=out_tok,
                total_tokens=tot_tok,
                latency_ms=latency_ms,
                retry_reason=quota_error,
                usage_status=usage_status,
                estimated_cost=est_cost,
                billing_status="FREE_TIER_STATUS_OPERATOR_DECLARED",
                thinking_tokens=thinking_tok if usage_status == "ACTUAL_PROVIDER_USAGE" else None,
                cached_tokens=cached_tok if usage_status == "ACTUAL_PROVIDER_USAGE" else None,
            ),
            quota_snapshot=q_snap,
        )
        if quota_error == "DAILY_QUOTA_EXHAUSTED":
            self.quota_exhausted_reason = "PROVIDER_HTTP_429_DAILY_QUOTA_EXHAUSTED"
            if not self.auth.native_key_only_mode:
                raise DailyQuotaExhaustedError(self.quota_exhausted_reason)
        return resp
