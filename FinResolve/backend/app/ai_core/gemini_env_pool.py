"""Enroll configured Gemini environment keys in one shared local admission bucket."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import uuid
from typing import Any

import httpx
from sqlalchemy import select

from app.ai_core.gemini_gateway import GeminiGateway
from app.ai_core.gemini_store import ENV_SHARED_PROJECT, cipher, project_lock
from app.ai_core.gemini_types import GatewayError, GeminiTask
from app.core.config import Settings, get_settings
from app.db.session import get_sessionmaker
from app.models.gemini import GeminiAccount, GeminiLimit


def enroll(settings: Settings, keys: list[tuple[int, str]]) -> dict[str, Any]:
    if not settings.gemini_gateway_env_pool:
        raise GatewayError("ENV_POOL_DISABLED")
    model = settings.model_name.strip()
    encryption = cipher(settings)
    digest_key = settings.gemini_gateway_encryption_key.get_secret_value().encode()
    reports: list[dict[str, Any]] = []
    verified: dict[str, tuple[int, str]] = {}
    seen: set[str] = set()

    gateway = GeminiGateway(settings)
    with httpx.Client(timeout=8, trust_env=False) as client:
        for slot, raw in keys:
            key = raw.strip()
            if not key:
                continue
            fingerprint = (
                "env-private/"
                + hmac.new(
                    digest_key,
                    key.encode(),
                    hashlib.sha256,
                ).hexdigest()
            )
            if fingerprint in seen:
                reports.append({"slot": slot, "state": "DUPLICATE"})
                continue
            seen.add(fingerprint)
            try:
                gateway.check_catalog(client, key, ENV_SHARED_PROJECT, [model])
            except GatewayError as exc:
                reports.append({"slot": slot, "state": exc.code, "http": exc.status})
                continue
            reports.append({"slot": slot, "state": "MODEL_VERIFIED", "http": 200})
            verified[fingerprint] = (slot, key)

    if not verified:
        return {"ready": False, "slots": reports, "model": model, "enabled_accounts": 0}

    legacy_key = settings.model_api_key.get_secret_value().strip()
    primary = next(
        (fingerprint for fingerprint, (_, key) in verified.items() if key == legacy_key),
        next(iter(verified)),
    )
    enabled_count = 0
    with get_sessionmaker().begin() as db:
        now = project_lock(db, ENV_SHARED_PROJECT)
        accounts = db.scalars(
            select(GeminiAccount).where(GeminiAccount.project == ENV_SHARED_PROJECT)
        ).all()
        existing = {account.key_resource: account for account in accounts}
        pool_limit = db.get(GeminiLimit, (ENV_SHARED_PROJECT, model))
        if pool_limit is None:
            blocked_until = max(
                (
                    limit.cooldown_until
                    for limit in db.scalars(
                        select(GeminiLimit).where(GeminiLimit.project == ENV_SHARED_PROJECT)
                    )
                    if limit.cooldown_reason and limit.cooldown_reason.startswith("QUOTA_PROJECT")
                ),
                default=0.0,
            )
            pool_limit = GeminiLimit(
                project=ENV_SHARED_PROJECT,
                model=model,
                cooldown_until=blocked_until,
                cooldown_reason="QUOTA_PROJECT" if blocked_until > now else None,
            )
            db.add(pool_limit)
        pool_limit.provider_rpm = pool_limit.provider_tpm = pool_limit.provider_rpd = None
        pool_limit.rpm = settings.gemini_gateway_env_rpm
        pool_limit.tpm = settings.gemini_gateway_env_tpm
        pool_limit.rpd = settings.gemini_gateway_env_rpd
        pool_limit.tasks = [task.value for task in GeminiTask]
        pool_limit.max_difficulty = 2
        pool_limit.evidence_ref = "local-env-pool"
        pool_limit.observed_at = now
        pool_limit.expires_at = now + settings.gemini_gateway_quota_ttl_seconds

        for fingerprint, (slot, key) in verified.items():
            account = existing.get(fingerprint)
            if account is None:
                account = GeminiAccount(
                    id=str(uuid.uuid4()),
                    project=ENV_SHARED_PROJECT,
                    key_resource=fingerprint,
                    enabled=True,
                )
                db.add(account)
            if account.health == "REMOVED":
                account.enabled = True
            account.label = f"Gemini env slot {slot}"
            account.ciphertext = encryption.encrypt(key.encode()).decode()
            account.health, account.checked_at = "MODEL_VERIFIED", now
            account.models = [model]
            account.failover, account.priority = fingerprint != primary, slot
            enabled_count += int(account.enabled)

        for fingerprint, account in existing.items():
            if fingerprint not in verified:
                account.enabled, account.ciphertext, account.health = False, None, "REMOVED"

    return {
        "ready": enabled_count > 0,
        "enabled_accounts": enabled_count,
        "slots": reports,
        "model": model,
        "usable_keys": len(verified),
        "active_scope": ENV_SHARED_PROJECT,
        "provider_quota_verified": False,
        "local_limits": {
            "rpm": settings.gemini_gateway_env_rpm,
            "tpm": settings.gemini_gateway_env_tpm,
            "rpd": settings.gemini_gateway_env_rpd,
        },
    }


def main() -> int:
    try:
        result = enroll(
            get_settings(),
            [(slot, os.environ.get(f"GEMINI_API_KEY_{slot}", "")) for slot in range(1, 4)],
        )
    except GatewayError as exc:
        print(json.dumps({"ready": False, "reason": exc.code}))
        return 2
    print(json.dumps(result))
    return 0 if result["ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
