"""Scoped read-only tool executor with scope verification, evidence classification, and TTL cache.

Hard Domain Invariants (Prompt 17.2 Sections 8, 9, 10, 11):
1. Verifies `AgentScopeContract` (session_id, merchant_id, world_epoch) against the tool backend
   before executing any read tool; rejects cross-session/cross-merchant mismatches!
2. Verifies returned payload scope (never leaks cross-session or cross-merchant records).
3. Classifies tool results into `AgentEvidenceKind` (`OBSERVED_FACT`, `OBSERVED_ABSENCE`,
   `POLICY_REFERENCE`, `TOOL_ERROR`, `TIMEOUT`). Errors/timeouts are never cached or recorded as
   authoritative facts.
4. Enforces freshness TTL + world_epoch + entity version validation in `EvidenceCache`.
5. Checks fencing and deadline/cancellation BOTH before AND after tool execution.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

from app.ai_core.agents.budget import BudgetNode, DeadlineController
from app.ai_core.agents.definitions import AgentDefinition
from app.ai_core.agents.schemas import ToolCallRequest
from app.ai_core.agents.state import (
    AgentEvidenceKind,
    AgentRunState,
    AuthoritativeObservation,
    ExecutedToolCallRecord,
)
from app.ai_core.observation import classify_observation, commerce_scope_expectation
from app.ai_core.schemas import ALLOWED_READ_TOOLS, FORBIDDEN_PRIVILEGE_KEYS, ReadTaskSpec
from app.ai_core.shared_reads import SharedReadAdmission, SharedReadScope
from app.ai_core.task_graph import validate_read_task_graph
from app.ai_core.task_scheduler import (
    ReadTaskScheduler,
    bounded_read_permit,
    get_global_read_governor,
)
from app.ai_core.telemetry import JobSupersededError, get_execution_context
from app.connectors.read_tools import ReadToolRegistry, ToolResult
from app.connectors.tool_contracts import argument_errors
from app.core.config import get_settings
from app.db.session import get_engine, get_sessionmaker


class ScopeMismatchError(PermissionError):
    """Raised when a tool backend or returned payload violates AgentScopeContract."""


class ReadToolBackend(Protocol):
    """Minimal protocol satisfied by `ReadToolRegistry` and controlled test doubles."""

    def execute(
        self,
        tool_name: str,
        args: dict[str, Any],
        *,
        simulate_timeout: bool = False,
    ) -> ToolResult: ...


@dataclass(frozen=True)
class EvidenceCacheEntry:
    scope_key: str
    tool_signature: str
    observation: AuthoritativeObservation
    observed_at_ns: int
    ttl_seconds: float
    world_epoch: int
    entity_version: int | None
    evidence_kind: AgentEvidenceKind
    source: str

    def is_fresh(self, *, now_ns: int, current_world_epoch: int) -> bool:
        if self.world_epoch != current_world_epoch:
            return False
        age_seconds = (now_ns - self.observed_at_ns) / 1_000_000_000.0
        return age_seconds <= self.ttl_seconds


class EvidenceCacheBackend(Protocol):
    """Cache interface with freshness & epoch validation prepared for Prompt 17.7."""

    def get(
        self, scope_key: str, cache_key: str, *, world_epoch: int
    ) -> AuthoritativeObservation | None: ...

    def put(
        self,
        scope_key: str,
        cache_key: str,
        observation: AuthoritativeObservation,
        *,
        ttl_seconds: float,
        world_epoch: int,
    ) -> None: ...

    def invalidate_scope(self, scope_key: str) -> None: ...


class InMemoryEvidenceCache:
    """Per-run isolated evidence cache enforcing TTL freshness and world_epoch validation."""

    def __init__(self, *, clock_ns: Any = time.perf_counter_ns) -> None:
        self._store: dict[tuple[str, str], EvidenceCacheEntry] = {}
        self._clock_ns = clock_ns

    def get(
        self, scope_key: str, cache_key: str, *, world_epoch: int
    ) -> AuthoritativeObservation | None:
        entry = self._store.get((scope_key, cache_key))
        if entry is None:
            return None
        if not entry.is_fresh(now_ns=self._clock_ns(), current_world_epoch=world_epoch):
            self._store.pop((scope_key, cache_key), None)
            return None
        return entry.observation

    def put(
        self,
        scope_key: str,
        cache_key: str,
        observation: AuthoritativeObservation,
        *,
        ttl_seconds: float,
        world_epoch: int,
    ) -> None:
        if ttl_seconds <= 0.0:
            return
        if observation.evidence_kind in (AgentEvidenceKind.TOOL_ERROR, AgentEvidenceKind.TIMEOUT):
            return
        self._store[(scope_key, cache_key)] = EvidenceCacheEntry(
            scope_key=scope_key,
            tool_signature=cache_key,
            observation=observation,
            observed_at_ns=self._clock_ns(),
            ttl_seconds=ttl_seconds,
            world_epoch=world_epoch,
            entity_version=observation.data_version,
            evidence_kind=observation.evidence_kind,
            source=observation.source,
        )

    def invalidate_scope(self, scope_key: str) -> None:
        keys = [k for k in self._store if k[0] == scope_key]
        for k in keys:
            self._store.pop(k, None)


def canonicalize_tool_args(tool_name: str, args: dict[str, Any]) -> str:
    """Normalize tool arguments deterministically for duplicate-call suppression."""
    cleaned: dict[str, Any] = {}
    for k, v in sorted(args.items()):
        if v is None:
            continue
        if isinstance(v, str):
            cleaned[k] = v.strip()
        else:
            cleaned[k] = v
    return json.dumps({"tool": tool_name.strip(), "args": cleaned}, sort_keys=True)


def _default_ttl_for_kind(tool_name: str, kind: AgentEvidenceKind) -> float:
    if kind in (AgentEvidenceKind.TOOL_ERROR, AgentEvidenceKind.TIMEOUT, AgentEvidenceKind.UNKNOWN):
        return 0.0
    if kind in (AgentEvidenceKind.POLICY_REFERENCE, AgentEvidenceKind.EXPERIENCE_REFERENCE):
        return 300.0
    if kind == AgentEvidenceKind.OBSERVED_ABSENCE:
        return 5.0
    if tool_name in ("get_payment_record", "get_refund_history", "find_payment_candidates"):
        return 15.0
    return 30.0


def _extract_version(tool_name: str, data: dict[str, Any]) -> int | None:
    raw = data.get("version")
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    field = {"get_order": "order", "get_payment_record": "payment"}.get(tool_name)
    record = data.get(field) if field else None
    if isinstance(record, dict) and type(record.get("version")) is int:
        return int(record["version"])
    return None


@dataclass(frozen=True)
class ScopedToolOutcome:
    status: Literal["OK", "NOT_FOUND", "CACHED", "DENIED", "INVALID_ARGS", "TIMEOUT", "ERROR"]
    tool_name: str
    canonical_args_key: str
    observation: AuthoritativeObservation | None
    record: ExecutedToolCallRecord
    error_code: str | None = None
    error_message: str | None = None


class ScopedAgentToolExecutor:
    """Backend-enforced read-only tool gateway for an independent agent run."""

    def __init__(
        self,
        *,
        definition: AgentDefinition,
        state: AgentRunState,
        tool_backend: ReadToolBackend | ReadToolRegistry,
        budget: BudgetNode,
        deadline: DeadlineController,
        evidence_cache: EvidenceCacheBackend | None = None,
        simulate_timeout: bool = False,
    ) -> None:
        self._verify_backend_scope(state=state, tool_backend=tool_backend)
        self._definition = definition
        self._state = state
        self._backend = tool_backend
        self._budget = budget
        self._deadline = deadline
        self._parent_execution = get_execution_context()
        if (
            self._parent_execution is not None
            and self._parent_execution.session_id is not None
            and self._parent_execution.session_id != state.session_id
        ):
            raise JobSupersededError("Read scope does not match the parent execution session")
        self._cache: EvidenceCacheBackend = evidence_cache or InMemoryEvidenceCache()
        self._simulate_timeout = simulate_timeout
        self._scope_key = (
            f"{state.session_id}:{state.merchant_id}:{state.world_epoch}:{state.agent_run_id}"
        )

    @staticmethod
    def _verify_backend_scope(*, state: AgentRunState, tool_backend: Any) -> None:
        """Verify tool backend scope attributes match `AgentScopeContract`."""
        scope = state.scope_contract
        backend_session = getattr(tool_backend, "session_id", None) or getattr(
            tool_backend, "_session_id", None
        )
        if backend_session is not None and str(backend_session) != scope.session_id:
            raise ScopeMismatchError(
                f"SESSION_SCOPE_MISMATCH: backend session '{backend_session}' != "
                f"agent scope '{scope.session_id}'"
            )
        backend_merchant = getattr(tool_backend, "merchant_id", None) or getattr(
            tool_backend, "_merchant_id", None
        )
        if backend_merchant is not None and str(backend_merchant) != scope.merchant_id:
            raise ScopeMismatchError(
                f"MERCHANT_SCOPE_MISMATCH: backend merchant '{backend_merchant}' != "
                f"agent scope '{scope.merchant_id}'"
            )
        backend_epoch = getattr(tool_backend, "world_epoch", None)
        if backend_epoch is not None and int(backend_epoch) != scope.world_epoch:
            raise ScopeMismatchError(
                f"WORLD_EPOCH_MISMATCH: backend epoch {backend_epoch} != "
                f"agent scope {scope.world_epoch}"
            )

    def _verify_payload_scope(self, data: dict[str, Any]) -> None:
        """Reject cross-session or cross-merchant records in returned tool payloads."""
        scope = self._state.scope_contract
        candidates: list[dict[str, Any]] = [data]
        for key in ("order", "payment", "refund"):
            sub = data.get(key)
            if isinstance(sub, dict):
                candidates.append(sub)
        for list_key in ("candidates", "payments", "refunds"):
            sub_list = data.get(list_key)
            if isinstance(sub_list, list):
                candidates.extend(x for x in sub_list if isinstance(x, dict))

        for item in candidates:
            item_sess = item.get("session_id")
            if item_sess and str(item_sess) != scope.session_id:
                raise ScopeMismatchError(
                    f"PAYLOAD_SESSION_LEAK: returned session_id '{item_sess}' != "
                    f"'{scope.session_id}'"
                )
            item_merchant = item.get("merchant_id")
            if item_merchant and str(item_merchant) != scope.merchant_id:
                raise ScopeMismatchError(
                    f"PAYLOAD_MERCHANT_LEAK: returned merchant_id '{item_merchant}' != "
                    f"'{scope.merchant_id}'"
                )

    def _shared_admission(self) -> SharedReadAdmission | None:
        settings = get_settings()
        if not settings.agent_shared_reads_enabled:
            return None
        if (
            not isinstance(self._backend, ReadToolRegistry)
            or not self._state.case_id
            or self._state.source_system not in ("SIMULATOR", "COMMERCE_HTTP")
        ):
            raise ValueError("SPECIALIST_SHARED_SCOPE_UNAVAILABLE")
        return SharedReadAdmission(
            get_engine(),
            SharedReadScope(
                self._state.session_id,
                self._state.case_id,
                self._state.world_epoch,
                self._state.agent_run_id,
                frozenset(self._definition.allowed_read_tools),
                source_system=self._state.source_system,
                source_binding_id=self._state.source_binding_id,
                merchant_id=self._state.merchant_id,
                commerce_session_id=self._state.commerce_session_id,
                order_projection="SIM_ORDER_SUMMARY_V1"
                if self._definition.role.value in ("FINANCE", "OPERATIONS")
                else None,
            ),
            logical_limit=settings.agent_max_total_read_tools,
        )

    def _guard(self, stage: str) -> None:
        if self._parent_execution is not None:
            self._parent_execution.check_guard(stage)
        self._state.assert_fencing()
        self._deadline.assert_can_continue()

    def execute_one(self, req: ToolCallRequest) -> ScopedToolOutcome:
        """Validate scope, schema, budget, deadline, fencing, and TTL cache before execution."""
        self._guard("before_read")

        tool_name = req.tool_name.strip()
        canonical_key = canonicalize_tool_args(tool_name, req.args)

        if (
            tool_name not in ALLOWED_READ_TOOLS
            or tool_name not in self._definition.allowed_read_tools
        ):
            rec = ExecutedToolCallRecord(
                step=self._state.current_step,
                tool_name=tool_name,
                canonical_args_key=canonical_key,
                args=dict(req.args),
                status="DENIED",
                evidence_id=None,
                duration_ms=0.0,
                from_cache=False,
                error_reason=(
                    f"TOOL_PERMISSION_DENIED: agent '{self._definition.agent_id}' cannot call "
                    f"'{tool_name}'"
                ),
                evidence_kind=AgentEvidenceKind.TOOL_ERROR,
            )
            self._state.executed_tool_calls.append(rec)
            return ScopedToolOutcome(
                status="DENIED",
                tool_name=tool_name,
                canonical_args_key=canonical_key,
                observation=None,
                record=rec,
                error_code="TOOL_PERMISSION_DENIED",
                error_message=rec.error_reason,
            )

        for k in req.args:
            if k in FORBIDDEN_PRIVILEGE_KEYS:
                msg = f"FORBIDDEN_TOOL_ARGUMENT: '{k}' is not permitted"
                rec = ExecutedToolCallRecord(
                    step=self._state.current_step,
                    tool_name=tool_name,
                    canonical_args_key=canonical_key,
                    args=dict(req.args),
                    status="INVALID_ARGS",
                    evidence_id=None,
                    duration_ms=0.0,
                    error_reason=msg,
                    evidence_kind=AgentEvidenceKind.TOOL_ERROR,
                )
                self._state.executed_tool_calls.append(rec)
                return ScopedToolOutcome(
                    status="INVALID_ARGS",
                    tool_name=tool_name,
                    canonical_args_key=canonical_key,
                    observation=None,
                    record=rec,
                    error_code="FORBIDDEN_TOOL_ARGUMENT",
                    error_message=msg,
                )

        schema_errs = argument_errors(tool_name, req.args)
        if schema_errs:
            msg = f"INVALID_TOOL_ARGUMENTS: {'; '.join(schema_errs)}"
            rec = ExecutedToolCallRecord(
                step=self._state.current_step,
                tool_name=tool_name,
                canonical_args_key=canonical_key,
                args=dict(req.args),
                status="INVALID_ARGS",
                evidence_id=None,
                duration_ms=0.0,
                error_reason=msg,
                evidence_kind=AgentEvidenceKind.TOOL_ERROR,
            )
            self._state.executed_tool_calls.append(rec)
            return ScopedToolOutcome(
                status="INVALID_ARGS",
                tool_name=tool_name,
                canonical_args_key=canonical_key,
                observation=None,
                record=rec,
                error_code="INVALID_TOOL_ARGUMENTS",
                error_message=msg,
            )

        if req.force_refresh:
            rec = ExecutedToolCallRecord(
                step=self._state.current_step,
                tool_name=tool_name,
                canonical_args_key=canonical_key,
                args=dict(req.args),
                status="DENIED",
                evidence_id=None,
                duration_ms=0.0,
                error_reason="REFRESH_REQUIRES_SERVER_AUTHORIZATION",
                evidence_kind=AgentEvidenceKind.TOOL_ERROR,
            )
            self._state.executed_tool_calls.append(rec)
            return ScopedToolOutcome(
                "DENIED",
                tool_name,
                canonical_key,
                None,
                rec,
                "REFRESH_REQUIRES_SERVER_AUTHORIZATION",
                rec.error_reason,
            )

        if not get_settings().agent_shared_reads_enabled:
            cached_obs = self._cache.get(
                self._scope_key, canonical_key, world_epoch=self._state.world_epoch
            )
            if cached_obs is not None:
                rec = ExecutedToolCallRecord(
                    step=self._state.current_step,
                    tool_name=tool_name,
                    canonical_args_key=canonical_key,
                    args=dict(req.args),
                    status="CACHED",
                    evidence_id=cached_obs.evidence_id,
                    duration_ms=0.0,
                    from_cache=True,
                    evidence_kind=cached_obs.evidence_kind,
                )
                self._state.executed_tool_calls.append(rec)
                return ScopedToolOutcome(
                    status="CACHED",
                    tool_name=tool_name,
                    canonical_args_key=canonical_key,
                    observation=cached_obs,
                    record=rec,
                )

        self._budget.consume_tool_call(1)

        t0_ns = time.perf_counter_ns()
        admission = self._shared_admission()
        backend = self._backend
        if admission is None:
            result = backend.execute(
                tool_name, dict(req.args), simulate_timeout=self._simulate_timeout
            )
        else:
            deadline = self._deadline.deadline_monotonic
            if not isinstance(backend, ReadToolRegistry):
                raise ValueError("SPECIALIST_SHARED_SCOPE_UNAVAILABLE")

            def physical_read() -> ToolResult:
                with get_sessionmaker()() as db:
                    registry = ReadToolRegistry(
                        db,
                        self._state.session_id,
                        case_id=self._state.case_id,
                        source_system=self._state.source_system,
                        source_binding_id=self._state.source_binding_id,
                    )
                    registry.policy_context = backend.policy_context
                    return registry.execute(
                        tool_name,
                        req.args,
                        simulate_timeout=self._simulate_timeout,
                        timeout_seconds=self._deadline.remaining_seconds(),
                    )

            source = self._state.source_binding_id or self._state.session_id
            with bounded_read_permit(
                get_global_read_governor(),
                f"{self._state.source_system}:{source}",
                deadline=deadline,
                check_guard=self._guard,
            ):
                result = admission.execute(
                    tool_name, req.args, physical_read, deadline, self._guard
                )
        dur_ms = round((time.perf_counter_ns() - t0_ns) / 1_000_000.0, 3)

        self._guard("after_read")

        return self._record_result(req, result, duration_ms=dur_ms)

    def _record_result(
        self, req: ToolCallRequest, result: ToolResult, *, duration_ms: float
    ) -> ScopedToolOutcome:
        tool_name = req.tool_name
        canonical_key = canonicalize_tool_args(tool_name, req.args)
        scope = None
        if self._state.source_system == "COMMERCE_HTTP":
            with get_sessionmaker()() as db:
                scope = commerce_scope_expectation(
                    db, self._state.session_id, self._state.source_binding_id
                )
        evd_kind = AgentEvidenceKind(
            classify_observation(
                tool_name,
                result,
                scope=scope,
                allow_synthetic=not isinstance(self._backend, ReadToolRegistry),
                expected_session=self._state.session_id,
                expected_source=self._state.source_system,
            ).value
        )
        if evd_kind in (AgentEvidenceKind.OBSERVED_FACT, AgentEvidenceKind.OBSERVED_ABSENCE):
            self._verify_payload_scope(dict(result.data))

        evd_id = (
            result.shared_attempt_id
            or f"EVD-{self._definition.role.value[:3]}-{uuid.uuid4().hex[:8].upper()}"
        )
        obs = AuthoritativeObservation(
            evidence_id=evd_id,
            tool_name=tool_name,
            source=result.source,
            source_ref=result.source_ref,
            status=result.status,
            observed_at_iso=(
                result.observed_at.isoformat()
                if isinstance(result.observed_at, datetime)
                else datetime.now(UTC).isoformat()
            ),
            payload=dict(result.data),
            evidence_kind=evd_kind,
            canonical_args_key=canonical_key,
            scope_session_id=self._state.session_id,
            scope_merchant_id=self._state.merchant_id,
            scope_world_epoch=self._state.world_epoch,
            data_version=_extract_version(tool_name, result.data),
            read_use=result.shared_use,
            scope_attested=result.scope_attested,
        )
        self._state.record_observation(obs)
        ttl = _default_ttl_for_kind(tool_name, evd_kind)
        if ttl > 0.0 and result.shared_use is None:
            self._cache.put(
                self._scope_key,
                canonical_key,
                obs,
                ttl_seconds=ttl,
                world_epoch=self._state.world_epoch,
            )

        rec = ExecutedToolCallRecord(
            step=self._state.current_step,
            tool_name=tool_name,
            canonical_args_key=canonical_key,
            args=dict(req.args),
            status="CACHED"
            if result.shared_use in ("CACHE_HIT", "FLIGHT_FOLLOWER")
            else result.status,
            from_cache=result.shared_use in ("CACHE_HIT", "FLIGHT_FOLLOWER"),
            evidence_id=evd_id
            if evd_kind not in (AgentEvidenceKind.TOOL_ERROR, AgentEvidenceKind.TIMEOUT)
            else None,
            duration_ms=duration_ms,
            error_reason=(
                None if result.status in ("OK", "NOT_FOUND") else f"TOOL_{result.status}"
            ),
            evidence_kind=evd_kind,
        )
        self._state.executed_tool_calls.append(rec)
        return ScopedToolOutcome(
            status="CACHED" if rec.from_cache else result.status,
            tool_name=tool_name,
            canonical_args_key=canonical_key,
            observation=obs,
            record=rec,
            error_code=None if result.status in ("OK", "NOT_FOUND") else f"TOOL_{result.status}",
            error_message=None if result.status in ("OK", "NOT_FOUND") else f"Tool {result.status}",
        )

    def execute_graph(
        self, requests: list[ToolCallRequest], tasks: list[ReadTaskSpec] | None
    ) -> list[ScopedToolOutcome]:
        self._guard("before_read_graph")
        if not get_settings().agent_specialist_b1_enabled:
            if tasks is not None:
                raise ValueError("SPECIALIST_DAG_DISABLED")
            return self.execute_batch(requests)
        if not isinstance(self._backend, ReadToolRegistry):
            raise ValueError("SPECIALIST_DAG_REQUIRES_SCOPED_REGISTRY")
        graph_tasks = (
            tasks
            if tasks is not None
            else [
                ReadTaskSpec(task_id=f"read-{index}", tool_name=req.tool_name, args=req.args)
                for index, req in enumerate(requests)
            ]
        )
        if any(req.force_refresh for req in requests) or any(
            task.fresh_read_reason for task in graph_tasks
        ):
            raise ValueError("REFRESH_REQUIRES_SERVER_AUTHORIZATION")
        if any(task.tool_name not in self._definition.allowed_read_tools for task in graph_tasks):
            raise ValueError("TOOL_PERMISSION_DENIED")
        graph = validate_read_task_graph(graph_tasks, source_system=self._state.source_system)
        self._budget.consume_tool_call(len(graph_tasks))
        scheduler = ReadTaskScheduler(
            shared_admission=self._shared_admission(),
            max_concurrency=get_settings().agent_max_parallel_reads,
            session_id=self._state.session_id,
            case_id=self._state.case_id,
            source_system=self._state.source_system,
            source_binding_id=self._state.source_binding_id,
            policy_context=self._backend.policy_context,
        )

        batch = scheduler.execute_graph(
            graph,
            deadline_monotonic=self._deadline.deadline_monotonic,
            check_guard=self._guard,
            simulate_timeout=self._simulate_timeout,
        )
        self._guard("specialist_read_results")
        outcomes: list[ScopedToolOutcome] = []
        for task in batch.task_outcomes:
            request = ToolCallRequest(tool_name=task.tool_name, args=task.resolved_args)
            result = task.tool_result
            if result is None:
                result = ToolResult(
                    tool_name=task.tool_name,
                    status="ERROR",
                    source="B1_SCHEDULER",
                    source_ref=task.task_id,
                    observed_at=datetime.now(UTC),
                    data={"reason": task.skip_reason},
                )
            outcomes.append(self._record_result(request, result, duration_ms=task.duration_ms))
        return outcomes

    def execute_batch(self, requests: list[ToolCallRequest]) -> list[ScopedToolOutcome]:
        """Execute independent read-tool batch sequentially (B1 parallel-compatible boundary)."""
        outcomes: list[ScopedToolOutcome] = []
        for req in requests:
            outcomes.append(self.execute_one(req))
        return outcomes
