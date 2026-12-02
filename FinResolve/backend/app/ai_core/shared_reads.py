"""PostgreSQL admission for scoped investigation reads.

Session locks reserve physical capacity across processes without retaining an open
transaction over connector I/O. The attempt ledger records started work even if
the scheduler discards its result or the owning process disappears.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any

from sqlalchemy import Connection, Engine, create_engine, func, select, text, update
from sqlalchemy.orm import Session, aliased
from sqlalchemy.sql import Select

from app.ai_core.observation import (
    ObservationKind,
    classify_observation,
    commerce_scope_expectation,
)
from app.connectors.read_tools import ReadScopeAttestation, ToolResult
from app.connectors.tool_contracts import argument_errors
from app.core.config import get_settings
from app.models import (
    Case,
    CommerceSourceBinding,
    DemoSession,
    IncidentCase,
    SharedReadAttempt,
    SharedReadConsumer,
    SharedReadRefresh,
    SimOrder,
    SupervisorState,
)


def digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def _lock_key(value: object) -> int:
    return int.from_bytes(bytes.fromhex(digest(value))[:8], "big", signed=True)


@lru_cache(maxsize=8)
def _flight_pool(engine: Engine) -> Engine:
    # An advisory lock must survive until the read ends. Keeping those
    # connections separate leaves the app pool available to the registry
    # and to the settlement transaction, even under follower traffic.
    return create_engine(
        engine.url,
        pool_size=8,
        max_overflow=0,
        pool_timeout=1,
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={"connect_timeout": get_settings().db_connect_timeout_seconds},
    )


def _try_lock(conn: Connection, key: int) -> bool:
    return bool(conn.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": key}))


@contextmanager
def _physical_slots(conn: Connection, source: str) -> Iterator[bool]:
    held: list[int] = []
    try:
        for namespace, limit in (("global", 6), (source, 4)):
            for slot in range(limit):
                key = _lock_key(("g2-read-slot", namespace, slot))
                if _try_lock(conn, key):
                    held.append(key)
                    break
            else:
                yield False
                return
        yield True
    finally:
        for key in reversed(held):
            conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})


@dataclass(frozen=True)
class SharedReadScope:
    session_id: str
    case_id: str
    world_epoch: int
    run_id: str
    grants: frozenset[str]
    source_system: str = "SIMULATOR"
    source_binding_id: str | None = None
    merchant_id: str | None = None
    commerce_session_id: str | None = None
    order_projection: str | None = None
    incident_id: str | None = None

    def receipt_partition(self, tool: str, args: dict[str, object]) -> tuple[object, ...] | None:
        return None

    def receipt_projection(
        self, tool: str, args: dict[str, object], result: ToolResult
    ) -> dict[str, object] | None:
        return None

    def diagnostic_projection(
        self, tool: str, args: dict[str, object], result: ToolResult
    ) -> dict[str, object] | None:
        return None

    def validate(self, db: Session, *, lock: bool = False) -> str:
        from app.supervisor.service import model_budget_subject

        session_query = select(DemoSession).where(DemoSession.id == self.session_id)
        supervisor_query = select(SupervisorState.session_id, SupervisorState.world_epoch).where(
            SupervisorState.session_id == self.session_id
        )
        case_query = select(Case.session_id, Case.source_system, Case.source_binding_id).where(
            Case.id == self.case_id, Case.session_id == self.session_id
        )
        # Apply row locks inside the CTEs. The supervisor row is optional before
        # the first job, so the outer join itself cannot be locked.
        session = (session_query.with_for_update(read=True) if lock else session_query).cte()
        session_row = aliased(DemoSession, session)
        supervisor = (
            supervisor_query.with_for_update(read=True) if lock else supervisor_query
        ).cte()
        case = (case_query.with_for_update(read=True) if lock else case_query).cte()
        scope = db.execute(
            select(
                session_row,
                func.coalesce(supervisor.c.world_epoch, 1),
                case.c.source_system,
                case.c.source_binding_id,
            )
            .join_from(session, case, case.c.session_id == session.c.id)
            .outerjoin(supervisor, supervisor.c.session_id == session.c.id)
        ).one_or_none()
        if scope is None:
            raise PermissionError("SHARED_READ_SCOPE_UNAVAILABLE")
        session_status, epoch, source_system, source_binding_id = scope
        if (
            not session_status.is_active
            or epoch != self.world_epoch
            or (source_system, source_binding_id) != (self.source_system, self.source_binding_id)
        ):
            raise PermissionError("SHARED_READ_SCOPE_UNAVAILABLE")
        if self.incident_id is not None:
            membership = select(IncidentCase.id).where(
                IncidentCase.session_id == self.session_id,
                IncidentCase.case_id == self.case_id,
                IncidentCase.incident_id == self.incident_id,
            )
            if lock:
                membership = membership.with_for_update(read=True)
            if db.scalar(membership) is None:
                raise PermissionError("SHARED_READ_INCIDENT_MEMBERSHIP_UNAVAILABLE")
        source: tuple[str | int, ...]
        if self.source_system == "SIMULATOR" and self.source_binding_id is None:
            source = ("SIMULATOR",)
        elif self.source_system == "COMMERCE_HTTP" and self.source_binding_id is not None:
            binding = db.get(
                CommerceSourceBinding,
                self.source_binding_id,
                with_for_update={"read": True} if lock else None,
            )
            if (
                binding is None
                or binding.session_id != self.session_id
                or binding.world_epoch != self.world_epoch
                or not binding.is_enabled
                or binding.world_reset_required
                or not binding.base_url
                or (self.merchant_id is not None and binding.merchant_id != self.merchant_id)
                or (
                    self.commerce_session_id is not None
                    and binding.commerce_session_id != self.commerce_session_id
                )
            ):
                raise PermissionError("SHARED_READ_SCOPE_UNAVAILABLE")
            source = (
                "COMMERCE_HTTP",
                binding.id,
                binding.merchant_id,
                binding.commerce_session_id,
                binding.commerce_world_epoch,
                binding.connector_id,
                binding.base_url,
            )
        else:
            raise PermissionError("SHARED_READ_SCOPE_UNAVAILABLE")
        subject = (
            "g2-read-v1",
            self.session_id,
            epoch,
            model_budget_subject(db, self.session_id, self.case_id),
        )
        # Preserve existing simulator accounting when the cache contract
        # changes. Commerce adds a binding partition to its read identity.
        return digest(subject if self.source_system == "SIMULATOR" else (*subject, source))


class SharedReadAdmission:
    """Admission for simulator reads; only versioned exact order reads are reusable."""

    def __init__(
        self,
        engine: Engine,
        scope: SharedReadScope,
        *,
        logical_limit: int = 12,
        fresh_only: bool = False,
    ) -> None:
        if engine.dialect.name != "postgresql":
            raise ValueError("SHARED_READS_REQUIRE_POSTGRESQL")
        self._engine = engine
        self._scope = scope
        self._logical_limit = logical_limit
        self._fresh_only = fresh_only

    def _order_version(
        self, db: Session, tool: str, args: dict[str, object], *, lock: bool = False
    ) -> int | None:
        if (
            self._scope.source_system != "SIMULATOR"
            or tool != "get_order"
            or set(args) != {"order_id"}
        ):
            return None
        query = select(SimOrder.version).where(
            SimOrder.id == args["order_id"], SimOrder.session_id == self._scope.session_id
        )
        return db.scalar(query.with_for_update(read=True) if lock else query)

    def issue_order_refresh(self, order_id: str, prior_observation_id: str) -> str:
        """Issue one-use authorization based on an actual simulator order version change."""
        with Session(self._engine) as db, db.begin():
            subject = self._scope.validate(db)
            origin = db.scalar(
                select(SharedReadAttempt)
                .join(SharedReadConsumer, SharedReadConsumer.attempt_id == SharedReadAttempt.id)
                .where(
                    SharedReadAttempt.id == prior_observation_id,
                    SharedReadAttempt.subject_key == subject,
                    SharedReadConsumer.case_id == self._scope.case_id,
                )
                .limit(1)
            )
            args: dict[str, object] = {"order_id": order_id}
            version = self._order_version(db, "get_order", args)
            previous = origin.result_json.get("data", {}) if origin and origin.result_json else {}
            prior_version = previous.get("version")
            if (
                "get_order" not in self._scope.grants
                or previous.get("order_id") != order_id
                or type(prior_version) is not int
                or version is None
                or version <= prior_version
            ):
                raise PermissionError("REFRESH_REQUIRES_VERIFIED_VERSION_ADVANCE")
            scope_digest = digest((subject, sorted(self._scope.grants)))
            args_digest = digest(args)
            db.execute(text("SET LOCAL lock_timeout = '1s'"))
            db.execute(
                text("SELECT pg_advisory_xact_lock(:key)"),
                {
                    "key": _lock_key(
                        ("g2-refresh", self._scope.case_id, scope_digest, args_digest, version)
                    )
                },
            )
            existing = db.scalar(
                select(SharedReadRefresh).where(
                    SharedReadRefresh.case_id == self._scope.case_id,
                    SharedReadRefresh.scope_digest == scope_digest,
                    SharedReadRefresh.args_digest == args_digest,
                    SharedReadRefresh.required_version == version,
                )
            )
            if existing is not None:
                if existing.consumed_at is not None or existing.expires_at <= datetime.now(UTC):
                    raise PermissionError("REFRESH_ALREADY_USED_OR_EXPIRED")
                return existing.id
            ticket_id = uuid.uuid4().hex
            db.add(
                SharedReadRefresh(
                    id=ticket_id,
                    case_id=self._scope.case_id,
                    scope_digest=scope_digest,
                    args_digest=args_digest,
                    required_version=version,
                    expires_at=datetime.now(UTC) + timedelta(seconds=30),
                )
            )
            return ticket_id

    def _consume_refresh(
        self,
        db: Session,
        ticket: str,
        subject: str,
        tool: str,
        args: dict[str, object],
        version: int | None,
    ) -> None:
        now = datetime.now(UTC)
        consumed = (
            db.scalar(
                update(SharedReadRefresh)
                .where(
                    SharedReadRefresh.id == ticket,
                    SharedReadRefresh.case_id == self._scope.case_id,
                    SharedReadRefresh.scope_digest == digest((subject, sorted(self._scope.grants))),
                    SharedReadRefresh.args_digest == digest(args),
                    SharedReadRefresh.required_version == version,
                    SharedReadRefresh.expires_at > now,
                    SharedReadRefresh.consumed_at.is_(None),
                )
                .values(consumed_at=now)
                .returning(SharedReadRefresh.id)
            )
            if tool == "get_order"
            else None
        )
        if consumed is None:
            raise PermissionError("INVALID_OR_CONSUMED_REFRESH_TICKET")

    def _admit(
        self, db: Session, tool: str, args: dict[str, object], request_id: str
    ) -> tuple[str, int | None]:
        subject = self._scope.validate(db)
        db.execute(text("SET LOCAL lock_timeout = '1s'"))
        db.execute(
            text("SELECT pg_advisory_xact_lock(:key)"),
            {"key": _lock_key(("g2-logical", subject))},
        )
        db.execute(
            update(SharedReadConsumer)
            .where(
                SharedReadConsumer.subject_key == subject,
                SharedReadConsumer.use_kind == "REQUESTED",
                SharedReadConsumer.reserved_until <= func.now(),
            )
            .values(use_kind="REFUNDED_NOT_STARTED")
        )
        count = db.scalar(
            select(func.count())
            .select_from(SharedReadConsumer)
            .where(
                SharedReadConsumer.subject_key == subject,
                SharedReadConsumer.use_kind != "REFUNDED_NOT_STARTED",
            )
        )
        if count is None or count >= self._logical_limit:
            raise PermissionError("SHARED_LOGICAL_READ_LIMIT")
        db.add(
            SharedReadConsumer(
                id=request_id,
                case_id=self._scope.case_id,
                subject_key=subject,
                run_id=self._scope.run_id,
                use_kind="REQUESTED",
                reserved_until=datetime.now(UTC) + timedelta(seconds=30),
            )
        )
        return subject, self._order_version(db, tool, args)

    def execute(
        self,
        tool: str,
        args: dict[str, object],
        perform: Callable[[], ToolResult],
        deadline: float | None,
        guard: Callable[[str], None] | None,
        *,
        refresh_ticket: str | None = None,
    ) -> ToolResult:
        try:
            return self.read(
                tool, args, perform, deadline=deadline, guard=guard, refresh_ticket=refresh_ticket
            )
        except PermissionError as exc:
            return ToolResult(
                tool_name=tool,
                status="ERROR",
                source="SHARED_READ_ADMISSION",
                source_ref=tool,
                observed_at=datetime.now(UTC),
                data={"error_code": str(exc)},
            )

    def read(
        self,
        tool: str,
        args: dict[str, object],
        perform: Callable[[], ToolResult],
        *,
        deadline: float | None,
        guard: Callable[[str], None] | None,
        refresh_ticket: str | None = None,
    ) -> ToolResult:
        if tool not in self._scope.grants:
            raise PermissionError("SHARED_READ_NOT_GRANTED")
        partition = self._scope.receipt_partition(tool, args)
        if argument_errors(
            tool,
            args,
            source_system=self._scope.source_system,
            include_server_tools=partition is not None,
        ):
            raise PermissionError("SHARED_READ_NOT_GRANTED")
        deadline = min(deadline if deadline is not None else float("inf"), time.monotonic() + 30)
        self._check(deadline, guard)
        request_id = uuid.uuid4().hex
        with Session(self._engine) as db, db.begin():
            subject, version = self._admit(db, tool, args, request_id)
            reusable = (
                not self._fresh_only
                and (version is not None or partition is not None)
                and refresh_ticket is None
            )
            key = digest(
                (
                    "g2-contract-v2",
                    partition or subject,
                    self._scope.order_projection
                    if version is not None and self._scope.order_projection
                    else sorted(self._scope.grants),
                    tool,
                    args,
                    version,
                    None if reusable else request_id,
                )
            )
            if reusable and partition is None:
                # A committed observation does not need a physical flight slot.
                # Concurrent and uncertain owners still use the flight path.
                running = (
                    select(SharedReadAttempt.id)
                    .where(SharedReadAttempt.read_key == key, SharedReadAttempt.state == "RUNNING")
                    .correlate(None)
                    .exists()
                )
                cached = db.scalar(self._cache_query(key).where(~running))
                if cached is not None and cached.result_json is not None:
                    if (
                        self._scope.validate(db, lock=True) != subject
                        or self._order_version(db, tool, args, lock=True) != version
                    ):
                        raise PermissionError("SHARED_READ_CAUSAL_CHANGE")
                    if cached.expires_at is not None and cached.expires_at > datetime.now(UTC):
                        self._check(deadline, guard)
                        result = self._reuse(cached, tool, args, version, "CACHE_HIT")
                        self._link(db, request_id, cached.id, "CACHE_HIT")
                        return result
        lock_key = _lock_key(("g2-flight", key))
        followed = False
        try:
            while True:
                self._check(deadline, guard)
                with (
                    _flight_pool(self._engine)
                    .connect()
                    .execution_options(isolation_level="AUTOCOMMIT") as conn
                ):
                    if _try_lock(conn, lock_key):
                        try:
                            return self._read_with_flight(
                                conn,
                                subject,
                                key,
                                request_id,
                                tool,
                                args,
                                version,
                                followed,
                                perform,
                                deadline,
                                guard,
                                refresh_ticket=refresh_ticket,
                            )
                        finally:
                            try:
                                conn.execute(
                                    text("SELECT pg_advisory_unlock(:key)"), {"key": lock_key}
                                )
                            except Exception:
                                conn.invalidate()
                                raise
                # Release the SQLAlchemy connection before polling again. The
                # leader may need another pooled connection to publish.
                followed = True
                time.sleep(min(0.025, max(0, deadline - time.monotonic())))
        except BaseException:
            # A normal return has already linked the request to a durable
            # attempt. Only a failed admission/flight can leave REQUESTED.
            with Session(self._engine) as db, db.begin():
                db.execute(
                    update(SharedReadConsumer)
                    .where(
                        SharedReadConsumer.id == request_id,
                        SharedReadConsumer.use_kind == "REQUESTED",
                    )
                    .values(use_kind="REFUNDED_NOT_STARTED")
                )
            raise

    @staticmethod
    def _check(deadline: float | None, guard: Callable[[str], None] | None) -> None:
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError("SHARED_READ_DEADLINE")
        if guard is not None:
            guard("shared_read")

    @staticmethod
    def _cache_query(key: str) -> Select[Any]:
        return (
            select(SharedReadAttempt)
            .where(
                SharedReadAttempt.read_key == key,
                SharedReadAttempt.state == "COMPLETE",
                SharedReadAttempt.expires_at > datetime.now(UTC),
            )
            .order_by(SharedReadAttempt.started_at.desc())
            .limit(1)
        )

    def _reuse(
        self,
        cached: SharedReadAttempt,
        tool: str,
        args: dict[str, object],
        version: int | None,
        use: str,
    ) -> ToolResult:
        payload = cached.result_json
        if payload is None:
            raise PermissionError("SHARED_CACHE_SCOPE_UNAVAILABLE")
        result = ToolResult.model_validate(payload)
        attestation = ReadScopeAttestation.model_validate(payload.get("read_scope"))
        result._scope = attestation
        if self._scope.receipt_partition(tool, args) is not None:
            if self._scope.receipt_projection(tool, args, result) is None:
                raise PermissionError("SHARED_CACHE_SCOPE_UNAVAILABLE")
        elif (
            attestation.session_id != self._scope.session_id
            or attestation.source_system != "SIMULATOR"
            or result.tool_name != tool
            or result.data.get("order_id") != args.get("order_id")
            or result.data.get("version") != version
        ):
            raise PermissionError("SHARED_CACHE_SCOPE_UNAVAILABLE")
        result._shared_attempt_id = cached.id
        result._shared_use = use
        return result

    def _reconcile_abandoned(self, db: Session, subject: str, current_key: str) -> None:
        """Quarantine old starts only when their PostgreSQL owner lock is gone."""
        now = datetime.now(UTC)
        attempts = db.execute(
            select(SharedReadAttempt.id, SharedReadAttempt.read_key)
            .where(
                SharedReadAttempt.subject_key == subject,
                SharedReadAttempt.state == "RUNNING",
                SharedReadAttempt.read_key != current_key,
                SharedReadAttempt.started_at < now - timedelta(seconds=30),
            )
            .order_by(SharedReadAttempt.started_at)
            .limit(8)
        )
        for attempt_id, read_key in attempts:
            free = db.scalar(
                text("SELECT pg_try_advisory_xact_lock(:key)"),
                {"key": _lock_key(("g2-flight", read_key))},
            )
            if free:
                db.execute(
                    update(SharedReadAttempt)
                    .where(
                        SharedReadAttempt.id == attempt_id,
                        SharedReadAttempt.state == "RUNNING",
                    )
                    .values(state="UNKNOWN", completed_at=now)
                )

    def _read_with_flight(
        self,
        conn: Connection,
        subject: str,
        key: str,
        request_id: str,
        tool: str,
        args: dict[str, object],
        version: int | None,
        followed: bool,
        perform: Callable[[], ToolResult],
        deadline: float | None,
        guard: Callable[[str], None] | None,
        *,
        refresh_ticket: str | None,
    ) -> ToolResult:
        with Session(self._engine) as db, db.begin():
            db.execute(text("SET LOCAL lock_timeout = '1s'"))
            now = datetime.now(UTC)
            if (
                self._scope.validate(db, lock=True) != subject
                or self._order_version(db, tool, args, lock=True) != version
            ):
                raise PermissionError("SHARED_READ_CAUSAL_CHANGE")
            # An advisory connection can disappear while the old caller is
            # still in I/O. Acquiring its lock does not prove the caller exited.
            orphan = db.scalar(
                select(SharedReadAttempt)
                .where(SharedReadAttempt.read_key == key, SharedReadAttempt.state == "RUNNING")
                .with_for_update()
            )
            if orphan is not None:
                if orphan.started_at >= now - timedelta(seconds=30):
                    raise PermissionError("SHARED_READ_PRIOR_OWNER_UNCERTAIN")
                orphan.state = "UNKNOWN"
                orphan.completed_at = now
            self._reconcile_abandoned(db, subject, key)
            cached = db.scalar(self._cache_query(key))
            if cached is not None and cached.result_json is not None:
                self._check(deadline, guard)
                use = "FLIGHT_FOLLOWER" if followed else "CACHE_HIT"
                result = self._reuse(cached, tool, args, version, use)
                self._link(db, request_id, cached.id, use)
                return result
        if followed:
            raise PermissionError("SHARED_FLIGHT_NO_REUSABLE_RESULT")
        slot_source = self._scope.source_binding_id or self._scope.session_id
        with _physical_slots(conn, f"{self._scope.source_system}:{slot_source}") as acquired:
            if not acquired:
                raise PermissionError("SHARED_PHYSICAL_READ_LIMIT")
            self._check(deadline, guard)
            return self._perform(
                conn,
                subject,
                key,
                request_id,
                tool,
                args,
                version,
                perform,
                deadline,
                guard,
                refresh_ticket,
            )

    @staticmethod
    def _link(db: Session, request_id: str, attempt_id: str, kind: str) -> None:
        linked = db.scalar(
            update(SharedReadConsumer)
            .where(
                SharedReadConsumer.id == request_id,
                SharedReadConsumer.use_kind == "REQUESTED",
                SharedReadConsumer.reserved_until > func.now(),
            )
            .values(attempt_id=attempt_id, use_kind=kind)
            .returning(SharedReadConsumer.id)
        )
        if linked is None:
            raise PermissionError("SHARED_READ_RESERVATION_EXPIRED")

    def _perform(
        self,
        owner: Connection,
        subject: str,
        key: str,
        request_id: str,
        tool: str,
        args: dict[str, object],
        version: int | None,
        perform: Callable[[], ToolResult],
        deadline: float | None,
        guard: Callable[[str], None] | None,
        refresh_ticket: str | None,
    ) -> ToolResult:
        attempt_id = f"OBS-{uuid.uuid4().hex}"
        with Session(self._engine) as db, db.begin():
            db.execute(text("SET LOCAL lock_timeout = '1s'"))
            if (
                self._scope.validate(db, lock=True) != subject
                or self._order_version(db, tool, args, lock=True) != version
            ):
                raise PermissionError("SHARED_READ_CAUSAL_CHANGE")
            if refresh_ticket is not None:
                self._consume_refresh(db, refresh_ticket, subject, tool, args, version)
            db.add(
                SharedReadAttempt(
                    id=attempt_id,
                    session_id=self._scope.session_id,
                    subject_key=subject,
                    read_key=key,
                    state="RUNNING",
                    started_at=datetime.now(UTC),
                )
            )
            db.flush()
            self._link(db, request_id, attempt_id, "PHYSICAL")
        outcome, result = "FAILED", None
        try:
            result = perform()
            outcome = "LATE"
            self._check(deadline, guard)
            if owner.invalidated or owner.scalar(text("SELECT 1")) != 1:
                raise PermissionError("SHARED_READ_OWNER_LOST")
            if refresh_ticket is not None and (
                result.status != "OK"
                or result.data.get("version") != version
                or result.data.get("order_id") != args.get("order_id")
            ):
                raise PermissionError("SHARED_READ_CAUSAL_BARRIER_UNVERIFIED")
            outcome = "COMPLETE" if result.status in ("OK", "NOT_FOUND") else result.status
        finally:
            with Session(self._engine) as db, db.begin():
                db.execute(text("SET LOCAL lock_timeout = '1s'"))
                stale = False
                scope = None
                if outcome == "COMPLETE":
                    try:
                        stale = (
                            self._scope.validate(db, lock=True) != subject
                            or self._order_version(db, tool, args, lock=True) != version
                        )
                    except PermissionError:
                        stale = True
                    if stale:
                        outcome = "LATE"
                    elif self._scope.source_system == "COMMERCE_HTTP":
                        scope = commerce_scope_expectation(
                            db, self._scope.session_id, self._scope.source_binding_id
                        )
                observation_kind = (
                    classify_observation(
                        tool,
                        result,
                        scope=scope,
                        expected_session=self._scope.session_id,
                        expected_source=self._scope.source_system,
                    )
                    if result is not None and outcome != "LATE"
                    else ObservationKind.UNKNOWN
                )
                reusable = (
                    outcome == "COMPLETE"
                    and not self._fresh_only
                    and version is not None
                    and result is not None
                    and observation_kind == ObservationKind.OBSERVED_FACT
                    and result.source == "SIM_ORDERS_DB"
                    and result.source_mode == "MOCK"
                    and result.data.get("order_id") == args.get("order_id")
                    and result.data.get("version") == version
                )
                record = (
                    _record_observation(result, kind=observation_kind, reusable=reusable)
                    if result is not None
                    else None
                )
                if (
                    record is not None
                    and result is not None
                    and outcome == "COMPLETE"
                    and observation_kind == ObservationKind.OBSERVED_FACT
                ):
                    projection = self._scope.diagnostic_projection(tool, args, result)
                    if projection is not None:
                        record["diagnostic_projection"] = projection
                batch_projection = (
                    self._scope.receipt_projection(tool, args, result)
                    if record is not None
                    and result is not None
                    and outcome == "COMPLETE"
                    and not self._fresh_only
                    and observation_kind == ObservationKind.OBSERVED_FACT
                    else None
                )
                expires_at = (
                    result.observed_at + timedelta(seconds=30)
                    if reusable and result is not None
                    else None
                )
                if batch_projection is not None and record is not None and result is not None:
                    record["data"] = batch_projection
                    expires_at = result.observed_at + timedelta(hours=24)
                published = db.scalar(
                    update(SharedReadAttempt)
                    .where(SharedReadAttempt.id == attempt_id, SharedReadAttempt.state == "RUNNING")
                    .values(
                        state=outcome,
                        completed_at=datetime.now(UTC),
                        expires_at=expires_at,
                        result_json=record,
                    )
                    .returning(SharedReadAttempt.id)
                )
            if published is None:
                raise PermissionError("SHARED_READ_OWNER_LOST")
            if stale:
                raise PermissionError("SHARED_READ_CAUSAL_CHANGE")
        if result is None:
            raise RuntimeError("Shared read completed without a result")
        result._shared_attempt_id = attempt_id
        result._shared_use = "PHYSICAL"
        return result


def _record_observation(
    result: ToolResult, *, kind: ObservationKind, reusable: bool
) -> dict[str, object]:
    # Only typed simulator order fields are replayable. No notes or contact data.
    allowed = {
        "order_id",
        "found",
        "amount",
        "subtotal",
        "discount",
        "tax",
        "shipping",
        "grand_total",
        "currency",
        "status",
        "payment_status",
        "fulfillment_status",
        "version",
    }
    payload = result.model_dump(mode="json", exclude={"data"})
    if not reusable:
        payload["source_ref"] = "sha256:" + digest(result.source_ref)
    payload["read_scope"] = result.read_scope.model_dump(mode="json") if result.read_scope else None
    payload["observation_kind"] = kind.value
    payload["data"] = {
        key: value
        for key, value in result.data.items()
        if reusable and key in allowed and type(value) in (str, int, bool)
    }
    return payload
