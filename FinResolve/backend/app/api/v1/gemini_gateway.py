"""Operator-only managed Gemini enrollment, quota evidence and monitoring."""

from __future__ import annotations

import hmac
import time
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, Header, Path, Query, Response
from pydantic import BaseModel, Field, SecretStr, StringConstraints
from sqlalchemy import func, select, true

from app.ai_core.gemini_gateway import GeminiGateway
from app.ai_core.gemini_provider import MODEL_PATTERN
from app.ai_core.gemini_store import (
    ENV_SHARED_PROJECT,
    GeminiStore,
    cipher,
    expected_health,
    pacific_window,
    project_lock,
)
from app.ai_core.gemini_types import GatewayError, GeminiTask
from app.ai_core.telemetry import BudgetExhaustedError
from app.core.config import Settings, get_settings
from app.core.errors import AppError, ErrorCode
from app.db.session import get_sessionmaker
from app.models.gemini import GeminiAccount, GeminiAttempt, GeminiBilling, GeminiLimit

Project = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,24}$")]
Model = Annotated[str, StringConstraints(pattern=MODEL_PATTERN)]
Reference = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9._:/-]{1,120}$")]
UsdRate = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=6)]
AccountId = Annotated[str, Path(pattern=r"^[a-f0-9-]{36}$")]


def require_gateway_admin(
    token: str = Header("", alias="X-Gemini-Admin-Token"),
    settings: Settings = Depends(get_settings),
) -> None:
    expected = settings.gemini_gateway_admin_token.get_secret_value()
    if len(expected) < 32 or not hmac.compare_digest(expected.encode(), token.encode()):
        raise AppError(ErrorCode.UNAUTHORIZED, "Operator authorization required", status_code=401)


router = APIRouter(
    prefix="/admin/gemini-gateway",
    tags=["gemini-gateway-admin"],
    dependencies=[Depends(require_gateway_admin)],
)


class AddAccount(BaseModel):
    label: str = Field(min_length=1, max_length=64)
    api_key: SecretStr = Field(min_length=16, max_length=256)
    project: Project
    models: list[Model] = Field(min_length=1, max_length=10)
    failover: bool = False
    priority: int = Field(default=100, ge=0, le=1000)


class AccountPatch(BaseModel):
    enabled: bool | None = None
    failover: bool | None = None
    priority: int | None = Field(default=None, ge=0, le=1000)


class HealthCheck(BaseModel):
    models: list[Model] | None = Field(default=None, min_length=1, max_length=10)


class QuotaEvidence(BaseModel):
    provider_rpm: int = Field(ge=1, le=1_000_000)
    provider_tpm: int = Field(ge=1, le=10_000_000_000)
    provider_rpd: int | None = Field(ge=1, le=1_000_000_000)
    rpm: int = Field(ge=1, le=1_000_000)
    tpm: int = Field(ge=1, le=10_000_000_000)
    rpd: int = Field(ge=1, le=1_000_000_000)
    observed_at: datetime
    evidence_ref: Reference
    tasks: list[GeminiTask] = Field(min_length=1, max_length=len(GeminiTask))
    max_difficulty: int = Field(default=2, ge=1, le=3)
    input_rate: UsdRate | None = None
    cached_rate: UsdRate | None = None
    output_rate: UsdRate | None = None


class BillingEvidence(BaseModel):
    net_cost: Decimal = Field(max_digits=20, decimal_places=6)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    evidence_ref: Reference


def _account_view(account: GeminiAccount, settings: Settings) -> dict[str, Any]:
    current = time.time() < account.checked_at + settings.gemini_gateway_health_ttl_seconds
    return {
        "id": account.id,
        "label": account.label,
        "project": account.project,
        "project_verified": account.project != ENV_SHARED_PROJECT,
        "models": account.models,
        "enabled": account.enabled,
        "failover": account.failover,
        "priority": account.priority,
        "checked_at": account.checked_at,
        "health": "STALE" if account.health == "VERIFIED" and not current else account.health,
    }


def _health_error(exc: GatewayError) -> AppError:
    status = (
        503
        if exc.code
        in (
            "ENCRYPTION_NOT_CONFIGURED",
            "PROJECT_LOOKUP_UNAVAILABLE",
            "PROJECT_LOOKUP_CREDENTIALS_REQUIRED",
            "PROVIDER_TIMEOUT",
            "PROVIDER_UNAVAILABLE",
        )
        else 422
    )
    return AppError(
        "GEMINI_VERIFICATION_FAILED",
        "Gemini verification failed",
        status_code=status,
        details={"reason": exc.code, "provider_status": exc.status},
    )


def _verify(key: str, project: str, models: list[str], settings: Settings) -> str:
    gateway = GeminiGateway(settings)
    _, resource = gateway.lookup_project(key, project)
    with httpx.Client(timeout=8, trust_env=False) as client:
        gateway.check_catalog(client, key, project, models)
    return resource


@router.post("/accounts", status_code=201)
def add_account(data: AddAccount, settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    key = data.api_key.get_secret_value().strip()
    if not key or key in data.label or any(ch.isspace() for ch in key):
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid API key format", status_code=422)
    models = list(dict.fromkeys(data.models))
    try:
        encrypted = cipher(settings).encrypt(key.encode()).decode()
        resource = _verify(key, data.project, models, settings)
    except GatewayError as exc:
        raise _health_error(exc) from None

    with get_sessionmaker().begin() as db:
        now = project_lock(db, data.project)
        row = db.scalar(select(GeminiAccount).where(GeminiAccount.key_resource == resource))
        if row is not None and row.health != "REMOVED":
            raise AppError(ErrorCode.CONFLICT, "Google key is already enrolled", status_code=409)
        if row is None:
            row = GeminiAccount(id=str(uuid.uuid4()), project=data.project, key_resource=resource)
            db.add(row)
        row.label, row.ciphertext, row.priority = data.label.strip(), encrypted, data.priority
        row.models, row.failover, row.enabled = models, data.failover, False
        row.health, row.checked_at = "VERIFIED", now
        return _account_view(row, settings)


@router.post("/accounts/{id}/health")
def health_check(
    id: AccountId,
    data: HealthCheck,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    store = GeminiStore(settings)
    with store.maker() as db:
        row = db.get(GeminiAccount, id)
        if row is None or row.health == "REMOVED":
            raise AppError(ErrorCode.NOT_FOUND, "Account not found", status_code=404)
        project, resource, ciphertext = row.project, row.key_resource, row.ciphertext
        models = (
            [settings.model_name.strip()]
            if project == ENV_SHARED_PROJECT
            else list(dict.fromkeys(data.models or row.models))
        )
        try:
            key = store._read_key(row)
        except GatewayError as exc:
            raise _health_error(exc) from None
    if not models:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Specify models to recheck", status_code=422)
    issue = None
    try:
        if project == ENV_SHARED_PROJECT:
            with httpx.Client(timeout=8, trust_env=False) as remote:
                GeminiGateway(settings).check_catalog(remote, key, project, models)
        elif _verify(key, project, models, settings) != resource:
            raise GatewayError("KEY_RESOURCE_MISMATCH")
    except GatewayError as exc:
        issue = exc

    with store.maker.begin() as db:
        now = project_lock(db, project)
        row = db.get(GeminiAccount, id)
        if row is None or row.ciphertext != ciphertext:
            raise AppError(
                ErrorCode.CONFLICT, "Account changed during health check", status_code=409
            )
        if issue is not None:
            row.health = "CHECK_FAILED"
        else:
            row.models, row.health, row.checked_at = models, expected_health(project), now
        view = _account_view(row, settings)
    if issue is not None:
        raise _health_error(issue)
    return view


@router.post("/accounts/{id}/probe/{model}")
def generation_probe(
    id: AccountId,
    model: Model,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """A fixed one-request probe through normal Project/model admission."""
    if not settings.gemini_gateway_enabled:
        raise AppError(
            ErrorCode.CONFLICT, "Enable the gateway before a generation probe", status_code=409
        )
    store = GeminiStore(settings)
    with store.maker() as db:
        account = db.get(GeminiAccount, id)
        if account is None or account.health == "REMOVED":
            raise AppError(ErrorCode.NOT_FOUND, "Account not found", status_code=404)
        project = account.project
        limit = db.get(GeminiLimit, (project, model))
        if limit is None or not limit.tasks:
            raise AppError(
                ErrorCode.CONFLICT, "Configure the model quota before probing", status_code=409
            )
        task = GeminiTask(limit.tasks[0])
    try:
        result = GeminiGateway(settings).run(
            task,
            1,
            "Reply with one JSON object.",
            'Return {"ok":true}.',
            project=project,
            account_id=id,
            model=model,
        )
    except BudgetExhaustedError:
        raise _health_error(GatewayError("ADMIN_REQUEST_BUDGET_EXHAUSTED")) from None
    except GatewayError as exc:
        if exc.code.startswith("QUOTA") or exc.code in ("QUEUE_TIMEOUT", "QUEUE_FULL"):
            raise AppError(
                ErrorCode.RATE_LIMITED,
                "Probe is quota-limited",
                status_code=429,
                details={"reason": exc.code, "provider_status": exc.status},
            ) from None
        raise _health_error(exc) from None
    return {
        "account_id": id,
        "project": project,
        "model": result.route.model,
        "provider_status": 200,
        "total_tokens": result.generation.usage.total,
    }


@router.patch("/accounts/{id}")
def update_account(
    id: AccountId,
    data: AccountPatch,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    with get_sessionmaker().begin() as db:
        project = db.scalar(select(GeminiAccount.project).where(GeminiAccount.id == id))
        if project is None:
            raise AppError(ErrorCode.NOT_FOUND, "Account not found", status_code=404)
        now = project_lock(db, project)
        row = db.get(GeminiAccount, id)
        if row is None or row.health == "REMOVED":
            raise AppError(ErrorCode.NOT_FOUND, "Account not found", status_code=404)
        if data.enabled:
            configured = db.scalar(
                select(GeminiLimit.model)
                .where(
                    GeminiLimit.project == project,
                    GeminiLimit.model.in_(row.models),
                    GeminiLimit.expires_at > now if project != ENV_SHARED_PROJECT else true(),
                )
                .limit(1)
            )
            if (
                row.health != expected_health(project)
                or configured is None
                or (
                    project != ENV_SHARED_PROJECT
                    and row.checked_at + settings.gemini_gateway_health_ttl_seconds <= now
                )
            ):
                raise AppError(
                    ErrorCode.CONFLICT, "Verify account and quota before enabling", status_code=409
                )
        for key, value in data.model_dump(exclude_none=True).items():
            setattr(row, key, value)
        return _account_view(row, settings)


@router.delete("/accounts/{id}", status_code=204)
def remove_account(id: AccountId) -> Response:
    with get_sessionmaker().begin() as db:
        project = db.scalar(select(GeminiAccount.project).where(GeminiAccount.id == id))
        if project is None:
            raise AppError(ErrorCode.NOT_FOUND, "Account not found", status_code=404)
        project_lock(db, project)
        row = db.get(GeminiAccount, id)
        if row is None:
            raise AppError(ErrorCode.NOT_FOUND, "Account not found", status_code=404)
        row.ciphertext, row.enabled, row.health = None, False, "REMOVED"
    return Response(status_code=204)


@router.put("/projects/{project}/models/{model}")
def set_quota(
    project: Project,
    model: Model,
    data: QuotaEvidence,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    if data.observed_at.tzinfo is None:
        raise AppError(
            ErrorCode.VALIDATION_ERROR, "observed_at must include timezone", status_code=422
        )
    if (
        data.rpm > data.provider_rpm
        or data.tpm > data.provider_tpm
        or (data.provider_rpd is not None and data.rpd > data.provider_rpd)
    ):
        raise AppError(
            ErrorCode.VALIDATION_ERROR, "Local cap exceeds provider evidence", status_code=422
        )
    if data.cached_rate is not None and (
        data.input_rate is None or data.cached_rate > data.input_rate
    ):
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid cached token price", status_code=422)
    with get_sessionmaker().begin() as db:
        now = project_lock(db, project)
        observed = data.observed_at.timestamp()
        expires = observed + settings.gemini_gateway_quota_ttl_seconds
        if observed > now + 60 or expires <= now:
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                "Quota evidence is stale or future dated",
                status_code=422,
            )
        accounts = db.scalars(
            select(GeminiAccount).where(
                GeminiAccount.project == project,
                GeminiAccount.health == "VERIFIED",
            )
        )
        if not any(
            model in account.models
            and account.checked_at + settings.gemini_gateway_health_ttl_seconds > now
            for account in accounts
        ):
            raise AppError(
                ErrorCode.CONFLICT,
                "Verify this Project and model before setting quota",
                status_code=409,
            )
        row = db.get(GeminiLimit, (project, model))
        if row is not None and observed < row.observed_at:
            raise AppError(
                ErrorCode.CONFLICT, "Newer quota evidence already exists", status_code=409
            )
        # Project-wide cooldown also applies to newly configured model rows.
        inherited_cooldown = (
            db.scalar(
                select(func.max(GeminiLimit.cooldown_until)).where(
                    GeminiLimit.project == project,
                    GeminiLimit.cooldown_reason.in_(("QUOTA_PROJECT", "QUOTA_PROJECT_DAILY")),
                )
            )
            or 0
        )
        if row is None:
            row = GeminiLimit(
                project=project,
                model=model,
                cooldown_until=inherited_cooldown,
                cooldown_reason="QUOTA_PROJECT" if inherited_cooldown > now else None,
            )
            db.add(row)
        for key, value in data.model_dump(exclude={"observed_at", "tasks"}).items():
            setattr(row, key, value)
        row.tasks = list(dict.fromkeys(task.value for task in data.tasks))
        row.observed_at, row.expires_at = observed, expires
        return {
            "project": project,
            "model": model,
            "quota_source": "OPERATOR_AI_STUDIO",
            "expires_at": expires,
        }


@router.put("/projects/{project}/billing/{month}")
def import_billing(project: Project, month: date, data: BillingEvidence) -> dict[str, Any]:
    if month.day != 1 or month > date.today():
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "Use the first day of a valid invoice month",
            status_code=422,
        )
    with get_sessionmaker().begin() as db:
        now = project_lock(db, project)
        if (
            db.scalar(select(GeminiAccount.id).where(GeminiAccount.project == project).limit(1))
            is None
        ):
            raise AppError(ErrorCode.NOT_FOUND, "Project not found", status_code=404)
        row = GeminiBilling(
            project=project,
            invoice_month=month,
            net_cost=data.net_cost,
            currency=data.currency,
            evidence_ref=data.evidence_ref,
            imported_at=now,
        )
        db.merge(row)
    return {"project": project, "invoice_month": month, "source": "OPERATOR_CLOUD_BILLING"}


@router.get("/status")
def gateway_status(
    response: Response,
    hours: int = Query(24, ge=1, le=168),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    now = time.time()
    day_start, reset = pacific_window(now)
    with get_sessionmaker()() as db:
        accounts = db.scalars(select(GeminiAccount).order_by(GeminiAccount.priority)).all()
        limits = db.scalars(
            select(GeminiLimit).order_by(GeminiLimit.project, GeminiLimit.model)
        ).all()
        models = []
        for limit in limits:
            match = (
                GeminiAttempt.project == limit.project,
                GeminiAttempt.model == limit.model,
                GeminiAttempt.kind == "GENERATE",
            )
            minute = GeminiAttempt.started_at > now - 60
            rpm, tpm, rpd, queued = db.execute(
                select(
                    func.count().filter(minute),
                    func.coalesce(func.sum(GeminiAttempt.reserved_input).filter(minute), 0),
                    func.count().filter(GeminiAttempt.started_at >= day_start),
                    func.count().filter(
                        GeminiAttempt.status == "QUEUED", GeminiAttempt.deadline > now
                    ),
                ).where(*match, GeminiAttempt.queued_at >= min(day_start, now - 60))
            ).one()
            models.append(
                {
                    "project": limit.project,
                    "model": limit.model,
                    "tasks": limit.tasks,
                    "quota_source": (
                        "LOCAL_CAP" if limit.project == ENV_SHARED_PROJECT else "OPERATOR_AI_STUDIO"
                    ),
                    "evidence_ref": limit.evidence_ref,
                    "verified_at": None
                    if limit.project == ENV_SHARED_PROJECT
                    else limit.observed_at,
                    "expires_at": None if limit.project == ENV_SHARED_PROJECT else limit.expires_at,
                    "quota_state": (
                        "LOCAL_CAP"
                        if limit.project == ENV_SHARED_PROJECT
                        else "STALE"
                        if limit.expires_at <= now
                        else "VERIFIED"
                    ),
                    "cooldown_reason": limit.cooldown_reason
                    if limit.cooldown_until > now
                    else None,
                    "cooldown_until": limit.cooldown_until if limit.cooldown_until > now else None,
                    "provider_rpm": limit.provider_rpm,
                    "provider_tpm": limit.provider_tpm,
                    "provider_rpd": limit.provider_rpd,
                    "rpm_limit": limit.rpm,
                    "tpm_limit": limit.tpm,
                    "rpd_limit": limit.rpd,
                    "rpm": rpm,
                    "tpm_reserved": tpm,
                    "rpd": rpd,
                    "queue_depth": queued,
                }
            )
        rows = db.execute(
            select(
                GeminiAttempt.account_id,
                GeminiAttempt.project,
                GeminiAttempt.model,
                GeminiAttempt.kind,
                func.count().label("requests"),
                func.count()
                .filter(GeminiAttempt.status.in_(("FAILED", "UNKNOWN")))
                .label("errors"),
                func.count().filter(GeminiAttempt.provider_status == 429).label("http_429"),
                func.count().filter(GeminiAttempt.provider_status == 503).label("http_503"),
                func.count()
                .filter(
                    GeminiAttempt.status.in_(("IN_FLIGHT", "DISPATCH_INTENT")),
                    GeminiAttempt.deadline <= now,
                )
                .label("unknown_outcomes"),
                func.count(GeminiAttempt.total_tokens).label("metered_requests"),
                func.sum(GeminiAttempt.input_tokens).label("input_tokens"),
                func.sum(GeminiAttempt.output_tokens).label("output_tokens"),
                func.sum(GeminiAttempt.thinking_tokens).label("thinking_tokens"),
                func.sum(GeminiAttempt.cached_tokens).label("cached_tokens"),
                func.avg(GeminiAttempt.latency_ms).label("avg_latency_ms"),
                func.sum(GeminiAttempt.paid_estimate_usd).label("paid_estimate_usd"),
                func.count(GeminiAttempt.paid_estimate_usd).label("priced_requests"),
            )
            .where(GeminiAttempt.started_at >= now - 3600 * hours)
            .group_by(
                GeminiAttempt.account_id,
                GeminiAttempt.project,
                GeminiAttempt.model,
                GeminiAttempt.kind,
            )
        ).mappings()
        billing = db.scalars(
            select(GeminiBilling)
            .order_by(
                GeminiBilling.invoice_month.desc(),
                GeminiBilling.project,
            )
            .limit(120)
        )
        return {
            "enabled": settings.gemini_gateway_enabled,
            "env_pool": settings.gemini_gateway_env_pool,
            "usage_hours": hours,
            "rpd_resets_at": reset,
            "accounts": [_account_view(row, settings) for row in accounts],
            "models": models,
            "usage": [dict(row) for row in rows],
            "actual_billing": [
                {
                    "project": row.project,
                    "invoice_month": row.invoice_month,
                    "currency": row.currency,
                    "net_cost": str(row.net_cost),
                    "evidence_ref": row.evidence_ref,
                    "source": "OPERATOR_CLOUD_BILLING",
                }
                for row in billing
            ],
        }
