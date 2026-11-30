"""Scoped read-only tool executor with schema validation and duplicate suppression.

Hard Domain Invariants (Prompt 17.1 Sections 11, 14.3, 14.4, 19):
1. Enforces `AgentDefinition.allowed_read_tools` AND `ALLOWED_READ_TOOLS` in code; never trusts
   prompt instructions alone.
2. Validates arguments against `app.connectors.tool_contracts.argument_errors` and rejects
   privileged keys (`FORBIDDEN_PRIVILEGE_KEYS`) and SSRF URLs.
3. Enforces session, merchant, world_epoch, deadline, cancellation, fencing, and budget before
   delegating to `ReadToolRegistry`.
4. Suppresses duplicate calls using canonicalized argument keys unless `force_refresh=True`, and
   exposes `EvidenceCacheBackend` for future Shared Evidence Cache integration.
5. Unauthorized tool requests return a structured `DENIED` record so the agent can replan safely
   within budget without executing any forbidden tool.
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
from app.ai_core.agents.state import AgentRunState, AuthoritativeObservation, ExecutedToolCallRecord
from app.ai_core.schemas import ALLOWED_READ_TOOLS, FORBIDDEN_PRIVILEGE_KEYS
from app.connectors.read_tools import ReadToolRegistry, ToolResult
from app.connectors.tool_contracts import argument_errors


class ReadToolBackend(Protocol):
    """Minimal protocol satisfied by `ReadToolRegistry` and controlled test doubles."""

    def execute(
        self,
        tool_name: str,
        args: dict[str, Any],
        *,
        simulate_timeout: bool = False,
    ) -> ToolResult: ...


class EvidenceCacheBackend(Protocol):
    """Optional cache interface prepared for future Shared Evidence Cache integration."""

    def get(self, scope_key: str, cache_key: str) -> AuthoritativeObservation | None: ...

    def put(
        self, scope_key: str, cache_key: str, observation: AuthoritativeObservation
    ) -> None: ...


class InMemoryEvidenceCache:
    """Per-run isolated evidence cache (default when no shared cache backend is supplied)."""

    def __init__(self) -> None:
        self._store: dict[tuple[str, str], AuthoritativeObservation] = {}

    def get(self, scope_key: str, cache_key: str) -> AuthoritativeObservation | None:
        return self._store.get((scope_key, cache_key))

    def put(self, scope_key: str, cache_key: str, observation: AuthoritativeObservation) -> None:
        self._store[(scope_key, cache_key)] = observation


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

    def execute_one(self, req: ToolCallRequest) -> ScopedToolOutcome:
        """Validate scope, schema, budget, deadline, and duplicate cache before execution."""
        self._state.assert_fencing()
        self._deadline.assert_can_continue()

        tool_name = req.tool_name.strip()
        canonical_key = canonicalize_tool_args(tool_name, req.args)

        # 1. Permission & read-only enforcement (code-level, never prompt-only)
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

        # 2. Privileged argument & contract schema validation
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

        # 3. Duplicate suppression via canonical args cache (unless force_refresh=True)
        if not req.force_refresh:
            cached_obs = self._cache.get(self._scope_key, canonical_key)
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
                )
                self._state.executed_tool_calls.append(rec)
                return ScopedToolOutcome(
                    status="CACHED",
                    tool_name=tool_name,
                    canonical_args_key=canonical_key,
                    observation=cached_obs,
                    record=rec,
                )

        # 4. Hierarchical tool-call budget check
        self._budget.consume_tool_call(1)

        # 5. Execute scoped read tool and measure real monotonic latency
        t0_ns = time.perf_counter_ns()
        result = self._backend.execute(
            tool_name,
            dict(req.args),
            simulate_timeout=self._simulate_timeout,
        )
        dur_ms = round((time.perf_counter_ns() - t0_ns) / 1_000_000.0, 3)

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
        )
        self._state.record_observation(obs)
        if result.status in ("OK", "NOT_FOUND"):
            self._cache.put(self._scope_key, canonical_key, obs)

        rec = ExecutedToolCallRecord(
            step=self._state.current_step,
            tool_name=tool_name,
            canonical_args_key=canonical_key,
            args=dict(req.args),
            status=result.status,
            evidence_id=evd_id,
            duration_ms=dur_ms,
            from_cache=False,
            error_reason=(
                None if result.status in ("OK", "NOT_FOUND") else f"TOOL_{result.status}"
            ),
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
        """Execute a batch of independent read-tool requests sequentially (parallel-ready hook).

        Note: Preserves compatibility with B1 Parallel Tool Calling without duplicating B1's
        concurrent scheduler; callers or future B1 integration can dispatch independent read tools
        through this batch boundary while retaining per-call permission/budget/deadline checks.
        """
        outcomes: list[ScopedToolOutcome] = []
        for req in requests:
            outcomes.append(self.execute_one(req))
        return outcomes
