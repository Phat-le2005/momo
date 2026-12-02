"""Provision declared Gemini projects from environment configuration."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import logging
import os
import re
import threading
import time
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from app.ai_core.gemini_budget import RESOURCE_LOCK
from app.ai_core.gemini_gateway import GeminiGateway, pooled_client
from app.ai_core.gemini_store import (
    ENV_CONFIG_BINDING,
    ENV_DISCOVERY_BINDING,
    ENV_SHARED_PROJECT,
    ENV_SLOT_PREFIX,
    cipher,
    project_lock,
)
from app.ai_core.gemini_types import GatewayError, GeminiTask
from app.core.config import GeminiEnvProject, Settings, get_settings
from app.db.session import get_engine, get_sessionmaker
from app.models.gemini import GeminiAccount, GeminiLimit

logger = logging.getLogger(__name__)


def environment_keys(source: Mapping[str, str | None]) -> dict[int, str]:
    keys = {
        int(match[1]): value.strip()
        for name, value in source.items()
        if (match := re.fullmatch(r"GEMINI_API_KEY_([1-9][0-9]{0,3})", name))
        and value
        and value.strip()
    }
    raw = source.get("GEMINI_API_KEYS")
    if not raw:
        return keys
    try:
        pool = json.loads(raw)
    except ValueError:
        raise ValueError("GEMINI_API_KEYS must be a JSON map of slots to keys") from None
    if not isinstance(pool, dict) or any(
        not re.fullmatch(r"[1-9][0-9]{0,3}", slot) or not isinstance(key, str) or not key.strip()
        for slot, key in pool.items()
    ):
        raise ValueError("GEMINI_API_KEYS must be a JSON map of slots to keys")
    keys.update((int(slot), key.strip()) for slot, key in pool.items())
    return keys


def load_project_env(path: Path) -> None:
    """Import Gemini settings only. Keep the caller's database and business mode."""
    for name, value in dotenv_values(path, interpolate=False).items():
        if value is not None and (
            name.startswith(("GEMINI_GATEWAY_", "GEMINI_BUDGET_", "GEMINI_API_KEY_"))
            or name in {"GEMINI_API_KEYS", "GEMINI_DYNAMIC_ROUTING_ENABLED"}
        ):
            os.environ.setdefault(name, value)
    get_settings.cache_clear()


def _sync_account(
    gateway: GeminiGateway,
    project: str,
    quota_models: set[str],
    slot: int,
    key: str,
    client: httpx.Client,
) -> dict[str, Any]:
    store = gateway.store
    settings = gateway.settings
    catalog_only = project == ENV_SHARED_PROJECT
    binding = ENV_DISCOVERY_BINDING if catalog_only else ENV_CONFIG_BINDING
    prefix = f"{ENV_SLOT_PREFIX}{slot}/"
    fingerprint = store.credential_fingerprint(key)
    resource = f"{prefix}{fingerprint}"
    methods = {"generateContent"}
    if settings.gemini_gateway_count_strategy == "PROVIDER_COUNT":
        methods.add("countTokens")

    def usable(catalog: dict[str, Any]) -> list[str]:
        return [
            model
            for model in sorted(quota_models)
            if methods.issubset(catalog.get(model, {}).get("methods", []))
        ]

    def can_bind(account: GeminiAccount) -> bool:
        return account.project == project or (
            not catalog_only
            and account.project == ENV_SHARED_PROJECT
            and account.project_binding == ENV_DISCOVERY_BINDING
        )

    def report(account: GeminiAccount, cached: bool, http: int | None = None) -> dict[str, Any]:
        catalog = account.model_catalog or {}
        profile = settings.gemini_gateway_free_profile
        reference = (model for model in profile.models if model in catalog) if profile else ()
        return {
            "slot": slot,
            "state": account.health,
            "models": account.models,
            "discovered_models": len(catalog),
            "reference_profile_matches": sorted(
                model for model in reference if methods.issubset(catalog[model].get("methods", []))
            ),
            "enabled": account.enabled,
            "catalog_cached": cached,
            "http": http,
        }

    with store.maker.begin() as db:
        project_lock(db, RESOURCE_LOCK)
        now = project_lock(db, project)
        slot_accounts = list(
            db.scalars(select(GeminiAccount).where(GeminiAccount.key_resource.startswith(prefix)))
        )
        if any(not can_bind(account) for account in slot_accounts):
            return {
                "slot": slot,
                "state": "PROJECT_MAPPING_REQUIRED" if catalog_only else "SLOT_PROJECT_CONFLICT",
            }
        for previous in slot_accounts:
            if not key or previous.key_resource != resource:
                previous.enabled, previous.ciphertext, previous.health = False, None, "REMOVED"
        if not key:
            return {"slot": slot, "state": "KEY_MISSING"}
        if not 16 <= len(key) <= 256 or any(c.isspace() for c in key):
            return {"slot": slot, "state": "KEY_FORMAT_INVALID"}
        existing = store.account_for_credential(db, key, resource)
        if existing is not None and (
            not can_bind(existing)
            or (
                existing.project_binding in {ENV_CONFIG_BINDING, ENV_DISCOVERY_BINDING}
                and existing.key_resource != resource
            )
        ):
            return {"slot": slot, "state": "KEY_PROJECT_CONFLICT"}
        ttl = settings.gemini_gateway_health_ttl_seconds
        cached = (
            existing is not None
            and existing.model_catalog is not None
            and existing.health != "REMOVED"
            and existing.checked_at + (ttl if existing.health == "VERIFIED" else min(ttl, 600))
            > now
        )
        account_id = existing.id if existing is not None else str(uuid.uuid4())
        catalog = existing.model_catalog if cached and existing is not None else None
        health = existing.health if cached and existing is not None else "VERIFIED"
        if (
            catalog is not None
            and existing is not None
            and existing.key_resource == resource
            and existing.project_binding == binding
        ):
            models = usable(catalog)
            if existing.models == models:
                return report(existing, cached=True)

    failure = None
    if catalog is None:
        try:
            catalog = gateway.discover_catalog(client, key, project=project, account_id=account_id)
        except GatewayError as exc:
            failure = exc
            health, catalog = exc.code, {}
    with store.maker.begin() as db:
        project_lock(db, RESOURCE_LOCK)
        now = project_lock(db, project)
        account = store.account_for_credential(db, key, resource)
        if account is None:
            account = GeminiAccount(id=account_id, project=project)
            db.add(account)
        elif not can_bind(account) or (
            account.project_binding in {ENV_CONFIG_BINDING, ENV_DISCOVERY_BINDING}
            and account.key_resource != resource
        ):
            return {"slot": slot, "state": "KEY_PROJECT_CONFLICT"}
        # Reuse an existing account identity. Quota attempts remain indexed by Project + Model.
        account.key_resource, account.credential_fingerprint = resource, fingerprint
        account.project, account.project_binding = project, binding
        account.label, account.priority = f"Gemini slot {slot}", slot
        if catalog_only:
            account.ciphertext = None
        elif account.ciphertext is None:
            account.ciphertext = cipher(settings).encrypt(key.encode()).decode()
        account.failover = False
        if not cached:
            account.health, account.checked_at, account.model_catalog = health, now, catalog
        account.models = usable(account.model_catalog or {})
        account.enabled = not catalog_only and bool(account.models) and account.health == "VERIFIED"
        return report(account, cached, failure.status if failure else None)


def _sync_limits(settings: Settings, project: str, config: GeminiEnvProject) -> set[str]:
    """Apply verified ceilings without changing any quota counters or cooldown."""
    ready: set[str] = set()
    if not config.models:
        return ready
    with get_sessionmaker().begin() as db:
        now = project_lock(db, project)
        rows = {
            row.model: row
            for row in db.scalars(select(GeminiLimit).where(GeminiLimit.project == project))
        }
        cooldown = max(
            (
                row.cooldown_until
                for row in rows.values()
                if row.cooldown_reason in ("QUOTA_PROJECT", "QUOTA_PROJECT_DAILY")
            ),
            default=0,
        )
        for model, quota in config.models.items():
            evidence = config.quota_evidence(model)
            if evidence is None:
                continue
            observed_at, evidence_ref = evidence
            observed = observed_at.timestamp()
            expires = observed + settings.gemini_gateway_quota_ttl_seconds
            row = rows.get(model)
            if (
                observed > now + 60
                or expires <= now
                or (row is not None and observed < row.observed_at)
            ):
                continue
            if row is None:
                row = GeminiLimit(
                    project=project,
                    model=model,
                    cooldown_until=cooldown,
                    cooldown_reason="QUOTA_PROJECT" if cooldown > now else None,
                )
                db.add(row)
            row.rpm = row.provider_rpm = quota.rpm
            row.tpm = row.provider_tpm = quota.tpm
            row.rpd = row.provider_rpd = quota.rpd
            row.tasks = [task.value for task in GeminiTask]
            row.max_difficulty, row.evidence_ref = quota.max_difficulty, evidence_ref
            row.observed_at, row.expires_at = observed, expires
            ready.add(model)
    return ready


def sync_projects(
    settings: Settings,
    keys: Mapping[int, str],
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    if not settings.env_gemini_projects and not settings.gemini_gateway_discover_unmapped:
        return {"ready": False, "reason": "PROJECT_MAPPING_REQUIRED", "slots": []}
    cipher(settings)
    slots = {slot for project in settings.env_gemini_projects.values() for slot in project.slots}
    configured = [keys[slot] for slot in slots if keys.get(slot)]
    if len(configured) != len(set(configured)):
        raise GatewayError("DUPLICATE_ENV_KEY")
    gateway = GeminiGateway(settings)
    remote = client or pooled_client()
    lock = {"scope": "finresolve:gemini:env-sync"}
    reports: list[dict[str, Any]] = []
    with get_engine().connect() as connection:
        if not connection.scalar(
            text("SELECT pg_try_advisory_lock(hashtextextended(:scope, 0))"), lock
        ):
            return {"ready": False, "reason": "SYNC_IN_PROGRESS", "slots": []}
        rate_limited = False
        try:
            for project, config in settings.env_gemini_projects.items():
                quota_models = _sync_limits(settings, project, config)
                for slot in config.slots:
                    slot_report = _sync_account(
                        gateway, project, quota_models, slot, keys.get(slot, ""), remote
                    )
                    slot_report["quota_models"] = sorted(quota_models)
                    reports.append(slot_report)
                    if slot_report.get("http") == 429:
                        rate_limited = True
                        break
                if rate_limited:
                    break
            if not rate_limited and settings.gemini_gateway_discover_unmapped:
                seen = set(configured)
                for slot in sorted(keys.keys() - slots):
                    key = keys[slot]
                    if key in seen:
                        reports.append({"slot": slot, "state": "DUPLICATE_ENV_KEY"})
                        continue
                    seen.add(key)
                    slot_report = _sync_account(
                        gateway, ENV_SHARED_PROJECT, set(), slot, key, remote
                    )
                    reports.append(slot_report)
                    if slot_report.get("http") == 429:
                        break
        finally:
            connection.execute(text("SELECT pg_advisory_unlock(hashtextextended(:scope, 0))"), lock)
    ready = any(report.get("enabled") for report in reports)
    result: dict[str, Any] = {"ready": ready, "slots": reports}
    if not ready and any(report["state"] == "VERIFIED" for report in reports):
        result["reason"] = (
            "PROJECT_MODEL_QUOTA_OR_CAPABILITY_REQUIRED"
            if settings.env_gemini_projects
            else "PROJECT_MAPPING_REQUIRED"
        )
    return result


_sync_lock = threading.Lock()
_next_sync: dict[str, float] = {}


def sync_if_due(settings: Settings) -> None:
    """Throttle refresh per process. PostgreSQL makes catalog refresh single-flight."""
    if not settings.gemini_gateway_enabled or not (
        settings.env_gemini_projects or settings.gemini_gateway_discover_unmapped
    ):
        return
    now = time.monotonic()
    with _sync_lock:
        if now < _next_sync.get(settings.database_url, 0):
            return
        _next_sync[settings.database_url] = now + 300
    keys = environment_keys(os.environ)
    if not keys:
        return
    try:
        report = sync_projects(settings, keys)
    except (GatewayError, SQLAlchemyError) as exc:
        # Dispatch still requires catalog and quotas that are current in PostgreSQL.
        logger.warning("Gemini env sync failed: %s", getattr(exc, "code", type(exc).__name__))
    else:
        states = [row["state"] for row in report["slots"]]
        logger.info("Gemini env sync: ready=%s, slot states=%s", report["ready"], states)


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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path)
    args = parser.parse_args()
    if args.env_file:
        if not args.env_file.is_file():
            parser.error("Env file not found")
        load_project_env(args.env_file)
    settings = get_settings()
    keys = environment_keys(os.environ)
    try:
        result = (
            sync_projects(settings, keys)
            if settings.env_gemini_projects or settings.gemini_gateway_discover_unmapped
            else enroll(settings, sorted(keys.items()))
        )
    except GatewayError as exc:
        print(json.dumps({"ready": False, "reason": exc.code}))
        return 2
    print(json.dumps(result))
    return 0 if result["ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
