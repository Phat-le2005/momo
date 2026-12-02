"""Operator-only managed Gemini enrollment, quota evidence and monitoring."""

from __future__ import annotations

import hmac
import os
import time
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, Depends, Header, Path, Query, Response
from pydantic import AfterValidator, BaseModel, Field, SecretStr, StringConstraints, model_validator
from sqlalchemy import func, or_, select, true
from sqlalchemy.orm import Session

from app.ai_core.gemini_budget import RESOURCE_LOCK
from app.ai_core.gemini_env_pool import environment_keys
from app.ai_core.gemini_gateway import GeminiGateway
from app.ai_core.gemini_provider import MODEL_PATTERN
from app.ai_core.gemini_store import (
    ENV_KEY_ONLY_BINDING,
    ENV_MANAGED_BINDINGS,
    ENV_POOL_LIMIT,
    ENV_SHARED_PROJECT,
    GeminiStore,
    cipher,
    expected_health,
    pacific_window,
    project_lock,
    quota_footprint,
)
from app.ai_core.gemini_types import (
    PROJECT_ID_PATTERN,
    GatewayError,
    GeminiTask,
    is_managed_project,
)
from app.ai_core.telemetry import BudgetExhaustedError
from app.core.config import Settings, get_settings
from app.core.errors import AppError, ErrorCode
from app.db.session import get_sessionmaker
from app.models.gemini import GeminiAccount, GeminiAttempt, GeminiBilling, GeminiLimit


def _managed_project(value: str) -> str:
    if not is_managed_project(value):
        raise ValueError("Use the Google Cloud Project ID or Project Number")
    return value


Project = Annotated[
    str, StringConstraints(pattern=PROJECT_ID_PATTERN), AfterValidator(_managed_project)
]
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
    api_key: SecretStr | None = Field(default=None, min_length=16, max_length=256)
    env_key_slot: int | None = Field(default=None, ge=1, le=9999)
    project: Project
    project_binding: Literal["MANUAL", "GOOGLE_IAM"] = "MANUAL"
    models: list[Model] = Field(min_length=1, max_length=10)
    failover: bool = False
    priority: int = Field(default=100, ge=0, le=1000)

    @model_validator(mode="after")
    def require_one_key_source(self) -> AddAccount:
        if (self.api_key is None) == (self.env_key_slot is None):
            raise ValueError("Select exactly one API key source")
        return self


class AccountPatch(BaseModel):
    enabled: bool | None = None
    failover: bool | None = None
    priority: int | None = Field(default=None, ge=0, le=1000)


class HealthCheck(BaseModel):
    models: list[Model] | None = Field(default=None, min_length=1, max_length=10)
    discover: bool = False


class QuotaEvidence(BaseModel):
    provider_rpm: int | None = Field(default=None, ge=1, le=1_000_000)
    provider_tpm: int | None = Field(default=None, ge=1, le=10_000_000_000)
    provider_rpd: int | None = Field(default=None, ge=1, le=1_000_000_000)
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
    binding = account.project_binding
    if account.project == ENV_SHARED_PROJECT and binding not in ENV_MANAGED_BINDINGS:
        binding = "ENV_POOL"
    policy = settings.gemini_gateway_project_policies.get(account.project)
    return {
        "id": account.id,
        "label": account.label,
        "project": account.project,
        "project_binding": binding,
        "project_verified": binding == "GOOGLE_IAM",
        "project_policy_configured": policy is not None
        and bool(policy.models.intersection(account.models)),
        "models": account.models,
        "model_catalog": account.model_catalog,
        "enabled": account.enabled,
        "failover": account.failover,
        "priority": account.priority,
        "checked_at": account.checked_at,
        "health": "STALE"
        if account.health in {"VERIFIED", "MODEL_VERIFIED"} and not current
        else account.health,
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
    key = (
        data.api_key.get_secret_value().strip()
        if data.api_key is not None
        else environment_keys(os.environ).get(data.env_key_slot or 0, "")
    )
    if not key and data.env_key_slot is not None:
        raise AppError(
            ErrorCode.VALIDATION_ERROR, "The selected API key slot is empty", status_code=422
        )
    if not 16 <= len(key) <= 256 or key in data.label or any(ch.isspace() for ch in key):
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid API key format", status_code=422)
    if data.project_binding == "GOOGLE_IAM" and not data.project.isdecimal():
        raise AppError(
            ErrorCode.VALIDATION_ERROR, "IAM binding requires a Project Number", status_code=422
        )
    models = list(dict.fromkeys(data.models))
    store = GeminiStore(settings)
    fingerprint = store.credential_fingerprint(key)
    try:
        encrypted = cipher(settings).encrypt(key.encode()).decode()
        if data.project_binding == "GOOGLE_IAM":
            resource = _verify(key, data.project, models, settings)
        else:
            with httpx.Client(timeout=8, trust_env=False) as client:
                GeminiGateway(settings).check_catalog(client, key, data.project, models)
            resource = "manual/" + fingerprint
    except GatewayError as exc:
        raise _health_error(exc) from None

    try:
        with store.maker.begin() as db:
            project_lock(db, RESOURCE_LOCK)
            now = project_lock(db, data.project)
            row = store.account_for_credential(db, key, resource)
            if row is not None and (row.health != "REMOVED" or row.project != data.project):
                raise AppError(
                    ErrorCode.CONFLICT, "Google key is already bound to a project", status_code=409
                )
            if row is None:
                row = GeminiAccount(id=str(uuid.uuid4()), project=data.project)
                db.add(row)
            row.key_resource, row.credential_fingerprint = resource, fingerprint
            row.project_binding = data.project_binding
            row.label, row.ciphertext, row.priority = data.label.strip(), encrypted, data.priority
            row.models, row.failover, row.enabled = models, data.failover, False
            row.model_catalog = None
            row.health, row.checked_at = "VERIFIED", now
            return _account_view(row, settings)
    except GatewayError as exc:
        raise _health_error(exc) from None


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
        if row.project_binding in ENV_MANAGED_BINDINGS:
            raise AppError(ErrorCode.CONFLICT, "Account is managed by environment", status_code=409)
        project, ciphertext = row.project, row.ciphertext
        models = (
            [settings.model_name.strip()]
            if project == ENV_SHARED_PROJECT
            else list(dict.fromkeys(data.models or row.models))
        )
        try:
            key = store._read_key(row)
        except GatewayError as exc:
            raise _health_error(exc) from None
    if not models and not data.discover:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Specify models to recheck", status_code=422)
    issue = None
    catalog = None
    try:
        if data.discover:
            gateway = GeminiGateway(settings)
            with httpx.Client(timeout=8, trust_env=False) as remote:
                catalog = gateway.discover_catalog(remote, key, project=project, account_id=id)
            policy = settings.gemini_gateway_project_policies.get(project)
            if project != ENV_SHARED_PROJECT and data.models is None and policy is not None:
                models = sorted(set(models) | policy.models)
            required_methods = {"generateContent"}
            if settings.gemini_gateway_count_strategy == "PROVIDER_COUNT":
                required_methods.add("countTokens")
            models = [
                model
                for model in models
                if required_methods.issubset(catalog.get(model, {}).get("methods", []))
            ]
        else:
            with httpx.Client(timeout=8, trust_env=False) as remote:
                GeminiGateway(settings).check_catalog(remote, key, project, models)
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
            if catalog is not None or set(models) != set(row.models):
                row.model_catalog = catalog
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
        if row.project_binding in ENV_MANAGED_BINDINGS:
            raise AppError(ErrorCode.CONFLICT, "Account is managed by environment", status_code=409)
        if data.enabled:
            policy = settings.gemini_gateway_project_policies.get(project)
            approved_models = row.models
            if row.project_binding == "MANUAL" and project != ENV_SHARED_PROJECT:
                approved_models = sorted(policy.models.intersection(row.models)) if policy else []
            configured = db.scalar(
                select(GeminiLimit.model)
                .where(
                    GeminiLimit.project == project,
                    GeminiLimit.model.in_(approved_models),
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
                    ErrorCode.CONFLICT,
                    "Check key health, model policy and quota before enabling",
                    status_code=409,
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
        if row.project_binding in ENV_MANAGED_BINDINGS:
            raise AppError(ErrorCode.CONFLICT, "Account is managed by environment", status_code=409)
        row.ciphertext, row.enabled, row.health = None, False, "REMOVED"
    return Response(status_code=204)


@router.put("/projects/{project}/models/{model}")
def set_quota(
    project: Project,
    model: Model,
    data: QuotaEvidence,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    if project in settings.env_gemini_projects:
        raise AppError(ErrorCode.CONFLICT, "Quota is managed by environment", status_code=409)
    if data.observed_at.tzinfo is None:
        raise AppError(
            ErrorCode.VALIDATION_ERROR, "observed_at must include timezone", status_code=422
        )
    if (
        (data.provider_rpm is not None and data.rpm > data.provider_rpm)
        or (data.provider_tpm is not None and data.tpm > data.provider_tpm)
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
                "Check the key and model before setting quota",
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
            "quota_source": "OPERATOR_DECLARED",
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


def _request_usage(
    db: Session, now: float, hours: int, *, split_by_account: bool
) -> list[dict[str, Any]]:
    dimensions = [GeminiAttempt.project, GeminiAttempt.model, GeminiAttempt.kind]
    if split_by_account:
        dimensions.insert(0, GeminiAttempt.account_id)
    rows = db.execute(
        select(
            *dimensions,
            func.count().label("requests"),
            func.count().filter(GeminiAttempt.status.in_(("FAILED", "UNKNOWN"))).label("errors"),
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
        .where(GeminiAttempt.started_at >= now - 3600 * hours, GeminiAttempt.kind != "SMOKE")
        .group_by(*dimensions)
        .order_by(*dimensions)
    ).mappings()
    return [dict(row) for row in rows]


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
        minute = quota_footprint(now - 60)
        daily = quota_footprint(day_start)
        waiting = (GeminiAttempt.status == "QUEUED") & (GeminiAttempt.deadline > now)
        footprints = (
            {
                (project, model): (rpm, tpm, rpd, queued)
                for project, model, rpm, tpm, rpd, queued in db.execute(
                    select(
                        GeminiAttempt.project,
                        GeminiAttempt.model,
                        func.count().filter(minute),
                        func.coalesce(func.sum(GeminiAttempt.reserved_input).filter(minute), 0),
                        func.count().filter(daily),
                        func.count().filter(waiting),
                    )
                    .where(GeminiAttempt.kind == "GENERATE", or_(minute, daily, waiting))
                    .group_by(GeminiAttempt.project, GeminiAttempt.model)
                )
            }
            if limits
            else {}
        )
        models = []
        for limit in limits:
            if limit.project == ENV_SHARED_PROJECT and limit.model == ENV_POOL_LIMIT:
                continue
            declared = settings.env_gemini_projects.get(limit.project)
            evidence = declared.quota_evidence(limit.model) if declared is not None else None
            current_declaration = (
                evidence is not None
                and limit.observed_at == evidence[0].timestamp()
                and limit.evidence_ref == evidence[1]
            )
            rpm, tpm, rpd, queued = footprints.get((limit.project, limit.model), (0, 0, 0, 0))
            models.append(
                {
                    "project": limit.project,
                    "model": limit.model,
                    "tasks": limit.tasks,
                    "quota_source": (
                        "LOCAL_CAP" if limit.project == ENV_SHARED_PROJECT else "OPERATOR_DECLARED"
                    ),
                    "evidence_ref": limit.evidence_ref,
                    "observed_at": None
                    if limit.project == ENV_SHARED_PROJECT
                    else limit.observed_at,
                    "verified_at": None
                    if limit.project == ENV_SHARED_PROJECT
                    else limit.observed_at,
                    "expires_at": None if limit.project == ENV_SHARED_PROJECT else limit.expires_at,
                    "quota_state": (
                        "LOCAL_CAP"
                        if limit.project == ENV_SHARED_PROJECT
                        else "UNCONFIGURED"
                        if declared is not None and not current_declaration
                        else "STALE"
                        if limit.expires_at <= now
                        else "OPERATOR_DECLARED"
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
        env_accounts = [
            account.id
            for account in accounts
            if account.project_binding in ENV_MANAGED_BINDINGS and account.health != "REMOVED"
        ]
        received: dict[str, dict[str, str]] = {}
        smoke_results: dict[str, dict[str, Any]] = {}
        if env_accounts:
            latest = (
                select(
                    GeminiAttempt.account_id,
                    GeminiAttempt.kind,
                    GeminiAttempt.model,
                    GeminiAttempt.status,
                    GeminiAttempt.started_at,
                    GeminiAttempt.latency_ms,
                    GeminiAttempt.provider_status,
                    GeminiAttempt.error,
                    func.row_number()
                    .over(
                        partition_by=(
                            GeminiAttempt.account_id,
                            GeminiAttempt.kind,
                            GeminiAttempt.model,
                        ),
                        order_by=(GeminiAttempt.started_at.desc(), GeminiAttempt.id.desc()),
                    )
                    .label("model_rank"),
                )
                .where(
                    GeminiAttempt.account_id.in_(env_accounts),
                    GeminiAttempt.kind.in_(("GENERATE", "SMOKE")),
                    GeminiAttempt.status.in_(("SUCCESS", "FAILED", "UNKNOWN")),
                    GeminiAttempt.started_at > now - settings.gemini_gateway_health_ttl_seconds,
                )
                .subquery()
            )
            for observed in db.execute(
                select(latest).where(latest.c.model_rank == 1).order_by(latest.c.started_at.desc())
            ):
                if observed.kind == "GENERATE":
                    received.setdefault(observed.account_id, {})[observed.model] = observed.status
                else:
                    smoke_results.setdefault(
                        observed.account_id,
                        {
                            "status": observed.status,
                            "model": observed.model,
                            "observed_at": observed.started_at,
                            "latency_ms": observed.latency_ms,
                            "http_status": observed.provider_status,
                            "error": observed.error,
                        },
                    )
        available_quota = {
            (row["project"], row["model"])
            for row in models
            if row["quota_state"] == "OPERATOR_DECLARED" and row["cooldown_until"] is None
        }
        views = []
        for account in accounts:
            view = _account_view(account, settings)
            if account.project_binding in ENV_MANAGED_BINDINGS:
                profile = settings.gemini_gateway_free_profile
                catalog = account.model_catalog or {}
                references = (
                    [
                        model
                        for model in sorted(profile.models)
                        if "generateContent" in catalog.get(model, {}).get("methods", [])
                    ]
                    if profile
                    else []
                )
                catalog_available = bool(catalog) and view["health"] in {
                    "VERIFIED",
                    "MODEL_VERIFIED",
                }
                smoke = smoke_results.get(account.id)
                if smoke is not None and smoke["model"] not in catalog:
                    smoke = None
                current = received.get(account.id, {})
                successful = {model for model in account.models if current.get(model) == "SUCCESS"}
                managed_inference = bool(successful) if current else None
                quota_ready = account.enabled and any(
                    (account.project, model) in available_quota for model in account.models
                )
                qualified = (
                    catalog_available
                    and quota_ready
                    and any((account.project, model) in available_quota for model in successful)
                )
                approved = settings.gemini_gateway_data_class == "SYNTHETIC"
                ready = qualified and approved and settings.gemini_gateway_enabled
                view.update(
                    catalog_available=catalog_available,
                    inference_available=(
                        smoke["status"] == "SUCCESS" if smoke else managed_inference
                    ),
                    inference_smoke=smoke,
                    managed_inference_available=managed_inference,
                    runtime_ready=ready,
                    quota_ready=quota_ready,
                    reference_profile_matches=references,
                    runtime_blocker=(
                        None
                        if ready
                        else "GATEWAY_DISABLED"
                        if not settings.gemini_gateway_enabled
                        else "CATALOG_UNAVAILABLE"
                        if not catalog_available
                        else "KEY_ONLY_LOCAL_POOL"
                        if account.project_binding == ENV_KEY_ONLY_BINDING
                        else "PROJECT_QUOTA_UNCONFIRMED"
                        if not quota_ready
                        else "INFERENCE_UNCONFIRMED"
                        if not qualified
                        else "PAYLOAD_CLASS_NOT_APPROVED"
                    ),
                )
            views.append(view)
        task_usage = db.execute(
            select(
                GeminiAttempt.account_id,
                GeminiAttempt.project,
                GeminiAttempt.model,
                GeminiAttempt.task,
                GeminiAttempt.agent_id,
                func.count().label("requests"),
                func.count()
                .filter(GeminiAttempt.status.in_(("FAILED", "UNKNOWN")))
                .label("errors"),
                func.sum(GeminiAttempt.input_tokens).label("input_tokens"),
                func.sum(GeminiAttempt.output_tokens).label("output_tokens"),
                func.sum(GeminiAttempt.thinking_tokens).label("thinking_tokens"),
                func.sum(GeminiAttempt.total_tokens).label("metered_tokens"),
                func.count(GeminiAttempt.total_tokens).label("metered_requests"),
                func.avg(GeminiAttempt.latency_ms).label("avg_latency_ms"),
                func.sum(GeminiAttempt.paid_estimate_usd).label("reference_cost_usd"),
                func.count(GeminiAttempt.paid_estimate_usd).label("priced_requests"),
            )
            .where(
                GeminiAttempt.kind == "GENERATE",
                GeminiAttempt.started_at >= now - 3600 * hours,
            )
            .group_by(
                GeminiAttempt.account_id,
                GeminiAttempt.project,
                GeminiAttempt.model,
                GeminiAttempt.task,
                GeminiAttempt.agent_id,
            )
        ).mappings()
        recent_attempts = db.scalars(
            select(GeminiAttempt)
            .where(
                GeminiAttempt.kind == "GENERATE",
                GeminiAttempt.queued_at >= now - 3600 * hours,
            )
            .order_by(GeminiAttempt.queued_at.desc(), GeminiAttempt.id.desc())
            .limit(50)
        ).all()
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
            "env_pool": settings.gemini_gateway_env_pool and not settings.env_gemini_projects,
            "env_managed": bool(
                settings.env_gemini_projects or settings.gemini_gateway_discover_unmapped
            ),
            "configured_key_slots": sorted(environment_keys(os.environ)),
            "usage_hours": hours,
            "rpd_resets_at": reset,
            "accounts": views,
            "models": models,
            "usage": _request_usage(db, now, hours, split_by_account=True),
            "project_usage": _request_usage(db, now, hours, split_by_account=False),
            "task_usage": [dict(row) for row in task_usage],
            "recent_task_attempts": [
                {
                    "attempt_id": row.id,
                    "account_id": row.account_id,
                    "project": row.project,
                    "model": row.model,
                    "agent_id": row.agent_id,
                    "task": row.task,
                    "task_id": row.budget_task_id,
                    "status": row.status,
                    "error": row.error,
                    "latency_ms": row.latency_ms,
                    "total_tokens": row.total_tokens,
                    "reference_cost_usd": row.paid_estimate_usd,
                    "allocation": (row.outcome_metadata or {}).get("allocation"),
                    "difficulty": (row.outcome_metadata or {}).get("difficulty"),
                }
                for row in recent_attempts
            ],
            "dynamic_routing": (
                settings.gemini_dynamic_routing_enabled or bool(settings.env_gemini_projects)
            ),
            "case_token_budget": (
                settings.gemini_budget_case_tokens
                if settings.gemini_dynamic_routing_enabled or settings.env_gemini_projects
                else None
            ),
            "case_cost_budget_usd": settings.gemini_budget_case_usd,
            "adaptive_parallel_read_slots": settings.adaptive_parallel_read_slots,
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
