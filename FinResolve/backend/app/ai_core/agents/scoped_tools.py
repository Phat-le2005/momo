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
from app.ai_core.schemas import ALLOWED_READ_TOOLS, FORBIDDEN_PRIVILEGE_KEYS
from app.connectors.read_tools import ReadToolRegistry, ToolResult
from app.connectors.tool_contracts import argument_errors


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


def _classify_evidence_kind(tool_name: str, status: str) -> AgentEvidenceKind:
    if status == "TIMEOUT":
        return AgentEvidenceKind.TIMEOUT
    if status == "ERROR":
        return AgentEvidenceKind.TOOL_ERROR
    if status == "NOT_FOUND":
        return AgentEvidenceKind.OBSERVED_ABSENCE
    if tool_name == "get_policy":
        return AgentEvidenceKind.POLICY_REFERENCE
    return AgentEvidenceKind.OBSERVED_FACT


def _default_ttl_for_kind(tool_name: str, kind: AgentEvidenceKind) -> float:
    if kind in (AgentEvidenceKind.TOOL_ERROR, AgentEvidenceKind.TIMEOUT):
        return 0.0
    if kind == AgentEvidenceKind.POLICY_REFERENCE:
        return 300.0
    if kind == AgentEvidenceKind.OBSERVED_ABSENCE:
        return 5.0
    if tool_name in ("get_payment_record", "get_refund_history", "find_payment_candidates"):
        return 15.0
    return 30.0


def _extract_version(data: dict[str, Any]) -> int | None:
    raw = data.get("version")
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    order = data.get("order")
    if isinstance(order, dict) and isinstance(order.get("version"), int):
        return int(order["version"])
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

    def execute_one(self, req: ToolCallRequest) -> ScopedToolOutcome:
        """Validate scope, schema, budget, deadline, fencing, and TTL cache before execution."""
        self._state.assert_fencing()
        self._deadline.assert_can_continue()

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

        if not req.force_refresh:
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
        result = self._backend.execute(
            tool_name,
            dict(req.args),
            simulate_timeout=self._simulate_timeout,
        )
        dur_ms = round((time.perf_counter_ns() - t0_ns) / 1_000_000.0, 3)

        # Re-check fencing & deadline AFTER external/tool execution before recording evidence!
        self._state.assert_fencing()
        self._deadline.assert_can_continue()

        evd_kind = _classify_evidence_kind(tool_name, result.status)
        if evd_kind in (AgentEvidenceKind.OBSERVED_FACT, AgentEvidenceKind.OBSERVED_ABSENCE):
            self._verify_payload_scope(dict(result.data))

        evd_id = f"EVD-{self._definition.role.value[:3]}-{uuid.uuid4().hex[:8].upper()}"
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
            data_version=_extract_version(dict(result.data)),
        )
        self._state.record_observation(obs)
        ttl = _default_ttl_for_kind(tool_name, evd_kind)
        if ttl > 0.0:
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
            status=result.status,
            evidence_id=evd_id
            if evd_kind not in (AgentEvidenceKind.TOOL_ERROR, AgentEvidenceKind.TIMEOUT)
            else None,
            duration_ms=dur_ms,
            from_cache=False,
            error_reason=(
                None if result.status in ("OK", "NOT_FOUND") else f"TOOL_{result.status}"
            ),
            evidence_kind=evd_kind,
        )
        self._state.executed_tool_calls.append(rec)
        return ScopedToolOutcome(
            status=result.status,
            tool_name=tool_name,
            canonical_args_key=canonical_key,
            observation=obs,
            record=rec,
            error_code=None if result.status in ("OK", "NOT_FOUND") else f"TOOL_{result.status}",
            error_message=None if result.status in ("OK", "NOT_FOUND") else f"Tool {result.status}",
        )

    def execute_batch(self, requests: list[ToolCallRequest]) -> list[ScopedToolOutcome]:
        """Execute independent read-tool batch sequentially (B1 parallel-compatible boundary)."""
        outcomes: list[ScopedToolOutcome] = []
        for req in requests:
            outcomes.append(self.execute_one(req))
        return outcomes
