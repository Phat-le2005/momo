"""PostgreSQL is authoritative for Gemini admission, including across worker processes."""

from __future__ import annotations

import hashlib
import hmac
import time
import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import case, func, or_, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.ai_core import gemini_budget as budget
from app.ai_core.gemini_types import GatewayError, GeminiTask, Route, Usage
from app.ai_core.telemetry import get_execution_context
from app.core.config import Settings
from app.db.session import get_sessionmaker
from app.models.enums import LlmExecutionState
from app.models.gemini import GeminiAccount, GeminiAttempt, GeminiLimit
from app.models.supervisor import SupervisorState

PACIFIC = ZoneInfo("America/Los_Angeles")
ENV_SHARED_PROJECT = "env-shared"
LEGACY_PROJECT = "legacy-env"
FAILOVER_ERRORS = frozenset(
    {"KEY_REJECTED", "MODEL_UNAVAILABLE", "PROVIDER_UNAVAILABLE", "PROVIDER_TIMEOUT"}
)


def expected_health(project: str) -> str:
    return "MODEL_VERIFIED" if project == ENV_SHARED_PROJECT else "VERIFIED"


def pacific_window(now: float) -> tuple[float, float]:
    start = (
        datetime.fromtimestamp(now, UTC)
        .astimezone(PACIFIC)
        .replace(hour=0, minute=0, second=0, microsecond=0)
    )
    return start.timestamp(), (start + timedelta(days=1)).timestamp()


def project_lock(db: Session, project: str) -> float:
    if db.get_bind().dialect.name != "postgresql":
        raise GatewayError("POSTGRES_REQUIRED")
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:scope, 0))"),
        {"scope": f"finresolve:gemini:{project}"},
    )
    return float(db.execute(text("SELECT extract(epoch from clock_timestamp())")).scalar_one())


def quota_footprint(since: float) -> Any:
    return or_(GeminiAttempt.status == "RESERVED", GeminiAttempt.started_at >= since)


def cipher(settings: Settings) -> Fernet:
    try:
        return Fernet(settings.gemini_gateway_encryption_key.get_secret_value().strip().encode())
    except (ValueError, TypeError):
        raise GatewayError("ENCRYPTION_NOT_CONFIGURED") from None


class GeminiStore:
    def __init__(self, settings: Settings, *, clock: Callable[[], float] | None = None) -> None:
        self.settings = settings
        self.clock = clock
        self.maker = get_sessionmaker()

    def routes(
        self,
        task: GeminiTask,
        difficulty: int,
        project: str | None = None,
        *,
        account_id: str | None = None,
        model: str | None = None,
    ) -> list[Route]:
        with self.maker() as db:
            rows = db.execute(
                select(GeminiAccount, GeminiLimit)
                .join(GeminiLimit, GeminiAccount.project == GeminiLimit.project)
                .where(
                    GeminiAccount.enabled.is_(True),
                    GeminiAccount.health
                    == expected_health(
                        ENV_SHARED_PROJECT if self.settings.gemini_gateway_env_pool else ""
                    ),
                    (
                        GeminiAccount.project == ENV_SHARED_PROJECT
                        if self.settings.gemini_gateway_env_pool
                        else GeminiAccount.project != ENV_SHARED_PROJECT
                    ),
                    GeminiLimit.max_difficulty >= difficulty,
                )
                .order_by(GeminiAccount.failover, GeminiAccount.priority, GeminiAccount.id)
            ).all()
            now = self.clock() if self.clock else time.time()
            eligible = [
                (account, limit)
                for account, limit in rows
                if (project is None or account.project == project)
                and (account_id is None or account.id == account_id)
                and (model is None or limit.model == model)
                and (
                    account.project != ENV_SHARED_PROJECT
                    or limit.model == self.settings.model_name.strip()
                )
                and (
                    account.project == ENV_SHARED_PROJECT
                    or (
                        account.checked_at + self.settings.gemini_gateway_health_ttl_seconds > now
                        and limit.expires_at > now
                    )
                )
                and limit.model in account.models
                and task.value in limit.tasks
            ]
            # Primary account priority selects the project. Within it prefer the least
            # expensive eligible model. Explicit backups may serve after an eligible failure.
            preferred_project = eligible[0][0].project if eligible else None
            eligible = [
                (account, limit)
                for account, limit in eligible
                if account.project == preferred_project or account.failover
            ]
            if not eligible:
                return []
            day_start, _ = pacific_window(now)
            minute = quota_footprint(now - 60)
            quota_usage = {
                (proj, name): (rpm, tpm, rpd)
                for proj, name, rpm, tpm, rpd in db.execute(
                    select(
                        GeminiAttempt.project,
                        GeminiAttempt.model,
                        func.count().filter(minute),
                        func.coalesce(func.sum(GeminiAttempt.reserved_input).filter(minute), 0),
                        func.count().filter(quota_footprint(day_start)),
                    )
                    .where(
                        GeminiAttempt.kind == "GENERATE",
                        GeminiAttempt.project.in_({scope.project for scope, _ in eligible}),
                        quota_footprint(min(day_start, now - 60)),
                    )
                    .group_by(GeminiAttempt.project, GeminiAttempt.model)
                )
            }

            def saturated(limit: GeminiLimit) -> bool:
                recent, tokens, daily = quota_usage.get((limit.project, limit.model), (0, 0, 0))
                return (
                    limit.cooldown_until > now
                    or recent >= limit.rpm
                    or tokens >= limit.tpm
                    or daily >= limit.rpd
                )

            eligible.sort(
                key=lambda pair: (
                    pair[0].project != preferred_project,
                    saturated(pair[1]),
                    pair[0].failover,
                    pair[1].input_rate is None or pair[1].output_rate is None,
                    (pair[1].input_rate or 0) + (pair[1].output_rate or 0),
                    pair[1].max_difficulty,
                    pair[0].priority,
                    pair[1].model,
                    pair[0].id,
                )
            )
            return [
                Route(
                    account.id,
                    account.project,
                    limit.model,
                    account.failover,
                    limit.input_rate,
                    limit.cached_rate,
                    limit.output_rate,
                )
                for account, limit in eligible
            ]

    def _eligible(
        self, db: Session, route: Route, now: float, task: GeminiTask, difficulty: int
    ) -> tuple[GeminiAccount, GeminiLimit]:
        account = db.get(GeminiAccount, route.account_id)
        limit = db.get(GeminiLimit, (route.project, route.model))
        if (
            account is None
            or account.project != route.project
            or not account.enabled
            or account.health != expected_health(route.project)
            or (route.project == ENV_SHARED_PROJECT) != self.settings.gemini_gateway_env_pool
            or (
                route.project == ENV_SHARED_PROJECT
                and route.model != self.settings.model_name.strip()
            )
            or (
                route.project != ENV_SHARED_PROJECT
                and account.checked_at + self.settings.gemini_gateway_health_ttl_seconds <= now
            )
            or route.model not in account.models
        ):
            raise GatewayError("KEY_REJECTED")
        if (
            limit is None
            or (route.project != ENV_SHARED_PROJECT and limit.expires_at <= now)
            or task.value not in limit.tasks
            or difficulty > limit.max_difficulty
        ):
            raise GatewayError("LIMIT_NOT_VERIFIED")
        if limit.cooldown_until > now:
            raise GatewayError(
                limit.cooldown_reason or "QUOTA_PROJECT",
                retry_after=limit.cooldown_until - now,
            )
        return account, limit

    def _read_key(self, account: GeminiAccount) -> str:
        if account.ciphertext is None:
            raise GatewayError("KEY_REJECTED")
        try:
            return cipher(self.settings).decrypt(account.ciphertext.encode()).decode()
        except InvalidToken:
            raise GatewayError("KEY_DECRYPTION_FAILED") from None

    def _new_attempt(
        self,
        route: Route,
        task: GeminiTask,
        now: float,
        kind: str,
        reserved_input: int = 0,
        logical_turn_id: str | None = None,
    ) -> GeminiAttempt:
        row = GeminiAttempt(
            id=str(uuid.uuid4()),
            account_id=route.account_id,
            project=route.project,
            model=route.model,
            task=task.value,
            kind=kind,
            status="QUEUED",
            queued_at=now,
            deadline=now + self.settings.gemini_gateway_queue_seconds,
            reserved_input=reserved_input,
        )
        budget.bind_scope(row, logical_turn_id)
        return row

    def _lock_resources(
        self, db: Session, route: Route, deadline_monotonic: float | None = None
    ) -> float:
        if db.get_bind().dialect.name != "postgresql":
            raise GatewayError("POSTGRES_REQUIRED")
        timeout_ms = 2000
        if deadline_monotonic is not None:
            remaining = deadline_monotonic - time.monotonic()
            if remaining <= 0:
                raise GatewayError("GATEWAY_DEADLINE")
            timeout_ms = min(timeout_ms, max(1, int(remaining * 1000)))
        db.execute(
            text("SELECT set_config('lock_timeout', :timeout, true)"), {"timeout": str(timeout_ms)}
        )
        try:
            project_lock(db, budget.RESOURCE_LOCK)
            now = project_lock(db, route.project)
        except DBAPIError as exc:
            if getattr(exc.orig, "sqlstate", None) == "55P03":
                raise GatewayError("GATEWAY_LOCK_TIMEOUT") from None
            raise
        return self.clock() if self.clock else now

    @staticmethod
    def _match_attempt(row: GeminiAttempt, route: Route, task: GeminiTask | None = None) -> None:
        if (row.project, row.account_id, row.model) != (
            route.project,
            route.account_id,
            route.model,
        ):
            raise GatewayError("ATTEMPT_ROUTE_MISMATCH")
        if task is not None and row.task != task.value:
            raise GatewayError("ATTEMPT_ROUTE_MISMATCH")

    @staticmethod
    def _credential_fingerprint(key: str) -> str:
        return hashlib.sha256(b"finresolve:gemini:alias:v1\0" + key.encode()).hexdigest()

    def _check_legacy_window(self, db: Session, key: str, now: float) -> None:
        day_start, next_day = pacific_window(now)
        cutoff = min(day_start, now - 60)
        has_legacy_spend = db.scalar(
            select(GeminiAttempt.id)
            .where(
                GeminiAttempt.project == LEGACY_PROJECT,
                GeminiAttempt.started_at >= cutoff,
                GeminiAttempt.outcome_metadata["credential_fingerprint"].as_string()
                == self._credential_fingerprint(key),
            )
            .limit(1)
        )
        if has_legacy_spend:
            raise GatewayError(
                "LEGACY_CREDENTIAL_QUOTA_ACTIVE", retry_after=max(60, next_day - now)
            )

    def _check_legacy_alias(self, db: Session, key: str) -> None:
        credentials = db.scalars(
            select(GeminiAccount).where(
                GeminiAccount.project != ENV_SHARED_PROJECT, GeminiAccount.ciphertext.is_not(None)
            )
        )
        for account in credentials:
            if hmac.compare_digest(self._read_key(account).encode(), key.encode()):
                raise GatewayError("LEGACY_CREDENTIAL_MANAGED")

    def note_budget_denial(self) -> None:
        ctx = get_execution_context()
        if ctx is None or not ctx.durable_scope:
            return
        with self.maker.begin() as db:
            state = db.get(SupervisorState, ctx.session_id, with_for_update=True)
            if state is None or state.world_epoch != ctx.world_epoch:
                return
            state.llm_execution_state = LlmExecutionState.BUDGET_EXHAUSTED.value
            state.last_llm_error = "Gemini resource budget exhausted"

    def reserve_legacy(
        self, route: Route, reserved_input: int, reserved_output: int, logical_turn_id: str
    ) -> str:
        with self.maker.begin() as db:
            now = self._lock_resources(db, route)
            row = self._new_attempt(
                route, GeminiTask.STRUCTURED, now, "GENERATE", reserved_input, logical_turn_id
            )
            budget.reserve(db, row, route, self.settings, now, reserved_output)
            db.add(row)
            return row.id

    def reserve_catalog(self, route: Route, kind: str = "CATALOG") -> str:
        with self.maker.begin() as db:
            now = self._lock_resources(db, route)
            row = self._new_attempt(route, GeminiTask.STRUCTURED, now, kind)
            budget.reserve(db, row, route, self.settings, now, 0)
            db.add(row)
            return row.id

    def dispatch(
        self,
        route: Route,
        attempt: str,
        task: GeminiTask = GeminiTask.STRUCTURED,
        difficulty: int = 1,
        *,
        deadline_monotonic: float | None = None,
        authorize: Callable[[Route, float], int] | None = None,
        legacy_key: str | None = None,
    ) -> str | None:
        with self.maker.begin() as db:
            now = self._lock_resources(db, route, deadline_monotonic)
            if deadline_monotonic is not None and time.monotonic() >= deadline_monotonic:
                raise GatewayError("GATEWAY_DEADLINE")
            row = db.get(GeminiAttempt, attempt)
            if row is None or row.status != "RESERVED" or now >= row.deadline:
                raise GatewayError("RESERVATION_EXPIRED")
            self._match_attempt(row, route, task)
            key = None
            if route.project == LEGACY_PROJECT:
                if legacy_key is not None:
                    self._check_legacy_alias(db, legacy_key)
            elif row.kind in ("COUNT", "GENERATE"):
                account, limit = self._eligible(db, route, now, task, difficulty)
                route = replace(
                    route,
                    input_rate=limit.input_rate,
                    cached_rate=limit.cached_rate,
                    output_rate=limit.output_rate,
                )
                if row.kind == "GENERATE":
                    wait = self._quota_wait(db, route, row, limit, now)
                    if wait:
                        raise GatewayError("QUOTA_MODEL", retry_after=wait)
                key = self._read_key(account)
                self._check_legacy_window(db, key, now)
            if authorize is not None:
                bound = authorize(route, now)
                if row.kind == "GENERATE" and bound > (row.reserved_output or 0):
                    raise GatewayError("DISPATCH_EXPOSURE_EXCEEDS_RESERVATION")
            budget.dispatched(db, row, route, now)
            if route.project == LEGACY_PROJECT and legacy_key is not None:
                row.outcome_metadata = {
                    **(row.outcome_metadata or {}),
                    "credential_fingerprint": self._credential_fingerprint(legacy_key),
                }
            return key

    def recover_expired(self, route: Route) -> tuple[int, int]:
        """Never replay a provider request. Unknown attempts retain their accounted exposure."""
        with self.maker.begin() as db:
            now = self._lock_resources(db, route)
            rows = db.scalars(
                select(GeminiAttempt)
                .where(
                    GeminiAttempt.project == route.project,
                    GeminiAttempt.deadline < now,
                    GeminiAttempt.status.in_(("RESERVED", "DISPATCH_INTENT")),
                )
                .limit(100)
            ).all()
            released = unknown = 0
            for row in rows:
                if row.status == "RESERVED":
                    budget.release(db, row)
                    row.error = "RESERVATION_EXPIRED"
                    released += 1
                else:
                    budget.settle(db, row, Usage(), GatewayError("DISPATCH_UNKNOWN"), None)
                    row.status, row.error = "UNKNOWN", "DISPATCH_UNKNOWN"
                    unknown += 1
            return released, unknown

    def count_lease(
        self, route: Route, task: GeminiTask, difficulty: int, *, logical_turn_id: str | None = None
    ) -> tuple[str, str]:
        with self.maker.begin() as db:
            now = self._lock_resources(db, route)
            account, _ = self._eligible(db, route, now, task, difficulty)
            count = (
                db.scalar(
                    select(func.count(GeminiAttempt.id)).where(
                        GeminiAttempt.project == route.project,
                        GeminiAttempt.kind == "COUNT",
                        quota_footprint(now - 60),
                    )
                )
                or 0
            )
            if count >= self.settings.gemini_gateway_count_rpm:
                raise GatewayError("COUNT_LIMIT", retry_after=60)
            row = self._new_attempt(route, task, now, "COUNT", logical_turn_id=logical_turn_id)
            key = self._read_key(account)
            budget.reserve(db, row, route, self.settings, now, 0)
            db.add(row)
            return row.id, key

    def enqueue(
        self,
        route: Route,
        task: GeminiTask,
        difficulty: int,
        reserved_input: int,
        *,
        logical_turn_id: str | None = None,
    ) -> str:
        with self.maker.begin() as db:
            now = project_lock(db, route.project)
            now = self.clock() if self.clock else now
            self._eligible(db, route, now, task, difficulty)
            db.execute(
                update(GeminiAttempt)
                .where(
                    GeminiAttempt.project == route.project,
                    GeminiAttempt.status == "QUEUED",
                    GeminiAttempt.deadline < now,
                )
                .values(status="EXPIRED", error="QUEUE_TIMEOUT")
            )
            pending = (
                db.scalar(
                    select(func.count(GeminiAttempt.id)).where(
                        GeminiAttempt.project == route.project,
                        GeminiAttempt.status == "QUEUED",
                    )
                )
                or 0
            )
            queue_size = self.settings.gemini_gateway_queue_size
            if task != GeminiTask.PLANNER and queue_size > 1:
                queue_size -= 1  # Preserve one queue position for interactive case work.
            if pending >= queue_size:
                raise GatewayError("QUEUE_FULL")
            row = self._new_attempt(route, task, now, "GENERATE", reserved_input, logical_turn_id)
            db.add(row)
            return row.id

    @staticmethod
    def _quota_wait(
        db: Session, route: Route, row: GeminiAttempt, limit: GeminiLimit, now: float
    ) -> float:
        if row.reserved_input > limit.tpm:
            raise GatewayError("INPUT_EXCEEDS_MODEL_TPM")
        day_start, next_day = pacific_window(now)
        filters = (
            GeminiAttempt.project == route.project,
            GeminiAttempt.model == route.model,
            GeminiAttempt.kind == "GENERATE",
            GeminiAttempt.id != row.id,
        )
        recent = quota_footprint(now - 60)
        rpm, tpm, oldest, rpd = db.execute(
            select(
                func.count().filter(recent),
                func.coalesce(func.sum(GeminiAttempt.reserved_input).filter(recent), 0),
                func.min(GeminiAttempt.started_at).filter(recent),
                func.count().filter(quota_footprint(day_start)),
            ).where(*filters)
        ).one()
        if rpd >= limit.rpd:
            return max(0.05, next_day - now)
        if rpm >= limit.rpm or tpm + row.reserved_input > limit.tpm:
            return max(0.05, 60 + (oldest or now) - now)
        return 0.0

    def try_admit(
        self,
        attempt: str,
        route: Route,
        task: GeminiTask,
        difficulty: int,
        *,
        output_bound: int = 1536,
    ) -> tuple[str | None, float]:
        with self.maker.begin() as db:
            now = self._lock_resources(db, route)
            row = db.get(GeminiAttempt, attempt)
            if row is None or row.status != "QUEUED" or now >= row.deadline:
                raise GatewayError("QUEUE_TIMEOUT")
            try:
                account, limit = self._eligible(db, route, now, task, difficulty)
            except GatewayError as exc:
                # Existing requests can wait through a quota cooldown if their deadlines permit.
                if exc.code.startswith("QUOTA") and exc.retry_after is not None:
                    return None, exc.retry_after
                raise

            self._match_attempt(row, route, task)
            if row.kind != "GENERATE":
                raise GatewayError("ATTEMPT_ROUTE_MISMATCH")
            wait = self._quota_wait(db, route, row, limit, now)
            if wait:
                return None, wait
            filters = (
                GeminiAttempt.project == route.project,
                GeminiAttempt.model == route.model,
                GeminiAttempt.kind == "GENERATE",
            )
            first = db.scalar(
                select(GeminiAttempt.id)
                .where(*filters, GeminiAttempt.status == "QUEUED", GeminiAttempt.deadline > now)
                .order_by(
                    case(
                        (
                            GeminiAttempt.queued_at
                            <= now - self.settings.gemini_gateway_queue_seconds / 2,
                            0,
                        ),
                        (GeminiAttempt.task == GeminiTask.PLANNER.value, 1),
                        else_=2,
                    ),
                    GeminiAttempt.queued_at,
                    GeminiAttempt.id,
                )
                .limit(1)
            )
            if first != attempt:
                return None, 0.15

            key = self._read_key(account)
            budget.reserve(db, row, route, self.settings, now, output_bound)
            return key, 0.0

    def record_plan_status(self, attempt_id: str | None, status: str) -> None:
        if not attempt_id:
            return
        with self.maker.begin() as db:
            project_lock(db, budget.RESOURCE_LOCK)
            row = db.get(GeminiAttempt, attempt_id)
            if row is None or row.kind != "GENERATE":
                return
            metadata = row.outcome_metadata or {}
            row.outcome_metadata = {**metadata, "plan_validation": status}

    def finish(
        self,
        route: Route,
        attempt: str,
        *,
        usage: Usage = Usage(),
        error: GatewayError | None = None,
        latency_ms: int | None = None,
        unsent: bool = False,
        model_version: str | None = None,
        finish_reason: str | None = None,
        structured_result: str | None = None,
    ) -> None:
        with self.maker.begin() as db:
            now = self._lock_resources(db, route)
            row = db.get(GeminiAttempt, attempt)
            if row is None:
                return
            self._match_attempt(row, route)
            if unsent:
                if row.status in ("QUEUED", "RESERVED"):
                    budget.release(db, row)
                    row.error = error.code if error else "NOT_DISPATCHED"
                return
            recovered = row.status == "UNKNOWN" and row.error == "DISPATCH_UNKNOWN"
            if row.status != "DISPATCH_INTENT" and not (
                recovered and usage.completeness != "UNKNOWN"
            ):
                metadata = row.outcome_metadata or {}
                if "coverage" in metadata and row.kind == "GENERATE":
                    received = (
                        usage.input,
                        usage.cached,
                        usage.output,
                        usage.thinking,
                        usage.total,
                        error.code if error else None,
                        model_version,
                        finish_reason,
                        structured_result,
                    )
                    recorded = (
                        row.input_tokens,
                        row.cached_tokens,
                        row.output_tokens,
                        row.thinking_tokens,
                        row.total_tokens,
                        row.error,
                        metadata.get("model_version"),
                        metadata.get("finish_reason"),
                        metadata.get("structured_result"),
                    )
                    if received != recorded:
                        row.outcome_metadata = {**metadata, "conflicting_receipt": True}
                return
            budget.settle(db, row, usage, error, model_version, recovered=recovered)
            row.error = error.code if error else None
            row.outcome_metadata = {
                **(row.outcome_metadata or {}),
                "late_recovery_receipt": recovered,
                "coverage": usage.completeness
                if row.kind == "GENERATE"
                else ("COUNT_ONLY" if row.kind == "COUNT" else "NON_GENERATION"),
                "field_presence": list(usage.field_presence),
                "numeric_metadata": dict(usage.raw_counts),
                "reasons": list(usage.reasons),
                "model_version": model_version,
                "finish_reason": finish_reason,
                "structured_result": structured_result,
            }
            row.latency_ms = latency_ms
            row.provider_status = error.status if error else 200
            if row.kind == "COUNT":
                row.input_tokens = usage.input
            if row.kind in ("CATALOG", "KEY_LOOKUP"):
                return
            if row.kind == "GENERATE":
                row.input_tokens, row.output_tokens = usage.input, usage.output
                row.thinking_tokens, row.cached_tokens = usage.thinking, usage.cached
                row.total_tokens = usage.total
                # Keep the original conservative reservation on missing usage and preserve any
                # additional metered input when the provider accounts for more than countTokens.
                row.reserved_input = max(row.reserved_input, usage.input or 0)

            if error is None:
                return
            account = db.get(GeminiAccount, route.account_id)
            if account is not None and account.ciphertext is not None:
                if error.code == "KEY_REJECTED":
                    account.health = "KEY_REJECTED"
                elif error.code == "MODEL_UNAVAILABLE":
                    account.models = [value for value in account.models if value != route.model]
            if error.code.startswith("QUOTA"):
                cooldown = now + max(60, error.retry_after or 0)
                if error.code.endswith("DAILY"):
                    cooldown = max(cooldown, pacific_window(now)[1])
                filters: list[Any] = [GeminiLimit.project == route.project]
                if not error.code.startswith("QUOTA_PROJECT"):
                    filters.append(GeminiLimit.model == route.model)
                db.execute(
                    update(GeminiLimit)
                    .where(*filters, GeminiLimit.cooldown_until < cooldown)
                    .values(cooldown_until=cooldown, cooldown_reason=error.code)
                )
