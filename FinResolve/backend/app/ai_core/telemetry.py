"""Execution guard, cooperative cancellation, fencing, and Model Adapter telemetry."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai_core.gemini_types import Usage


class JobCancelledError(RuntimeError):
    """Raised when a running SupervisorJob has cooperative cancellation requested."""


class JobSupersededError(RuntimeError):
    """Raised when a running job loses fencing ownership, world_epoch, or active session."""


class BudgetExhaustedError(RuntimeError):
    """Raised when a session or investigation exhausts its configured LLM call or token budget."""


@dataclass(frozen=True)
class LlmRequestDescriptor:
    """Payload-aware request metadata passed to budget reservation before each provider attempt.

    Raw prompt contents are used strictly for token estimation and NEVER written to audit logs.
    """

    provider: str
    model: str
    system_prompt: str
    user_message: str
    output_token_limit: int = 1024
    thinking_token_allowance: int | None = None
    tool_definitions_chars: int = 0
    attempt_number: int = 1
    is_fallback_model: bool = False


@dataclass(frozen=True)
class LlmInvocationRecord:
    """Exact telemetry recorded at the ModelAdapter invocation boundary (per provider attempt)."""

    provider: str
    model_name: str
    succeeded: bool
    timed_out: bool = False
    is_fallback: bool = False
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    thinking_tokens: int | None = None
    total_tokens: int | None = None
    tokens_unknown: bool = False
    output_truncated: bool = False
    failure_category: str | None = None
    error_summary: str | None = None
    reservation_id: str | None = None
    usage: Usage | None = None
    model_version: str | None = None
    finish_reason: str | None = None
    structured_result: str | None = None


@dataclass(frozen=True)
class ModelTaskBudget:
    task_id: str
    max_calls: int
    max_input: int
    max_output: int
    max_total: int
    max_cost: float


@dataclass
class RuntimeExecutionContext:
    """Context-local hooks injected by the Autonomous Supervisor worker during job execution."""

    job_id: str
    session_id: str
    claim_token: str
    world_epoch: int
    check_guard: Callable[[str], None]
    before_llm_call: Callable[..., str | None]
    record_llm_outcome: Callable[[LlmInvocationRecord], None]
    emit_activity: Callable[[str, str, str | None, dict[str, Any] | None], None]
    release_llm_reservation: Callable[..., None] | None = None
    durable_scope: bool = False
    budget_subject: str | None = None
    task_budget: ModelTaskBudget | None = None
    budget_case_id: str | None = None
    model_agent_id: str | None = None


_CURRENT_EXECUTION_CONTEXT: ContextVar[RuntimeExecutionContext | None] = ContextVar(
    "finresolve_supervisor_exec_ctx",
    default=None,
)

_INVESTIGATION_DEADLINE: ContextVar[float | None] = ContextVar(
    "finresolve_investigation_deadline", default=None
)


def get_investigation_deadline() -> float | None:
    return _INVESTIGATION_DEADLINE.get()


@contextmanager
def investigation_deadline_scope(deadline: float) -> Iterator[None]:
    parent = get_investigation_deadline()
    token = _INVESTIGATION_DEADLINE.set(min(parent, deadline) if parent else deadline)
    try:
        yield
    finally:
        _INVESTIGATION_DEADLINE.reset(token)


def get_execution_context() -> RuntimeExecutionContext | None:
    return _CURRENT_EXECUTION_CONTEXT.get()


def set_execution_context(ctx: RuntimeExecutionContext | None) -> Any:
    return _CURRENT_EXECUTION_CONTEXT.set(ctx)


def reset_execution_context(token: Any) -> None:
    _CURRENT_EXECUTION_CONTEXT.reset(token)


def assert_execution_fencing_in_txn(db: Session, *, session_id: str) -> None:
    """Verify claim_token, job status, world_epoch, and active DemoSession inside the SAME
    database transaction right before committing consequential business writes.

    Consistent lock ordering to prevent deadlocks:
        DemoSession -> SupervisorState -> SupervisorJob -> (domain rows)
    """
    ctx = get_execution_context()
    if ctx is None or (not ctx.durable_scope and not ctx.job_id):
        return
    if ctx.session_id != session_id:
        raise JobSupersededError("Execution context session_id mismatch during fenced write")

    from app.models.enums import SupervisorJobStatus
    from app.models.session import DemoSession
    from app.models.supervisor import SupervisorJob, SupervisorState

    # Workers serialize with reset through the job row. Direct writers share-lock
    # the epoch row before taking Case locks, in the same order as world reset.
    if ctx.job_id:
        job = db.scalar(
            select(SupervisorJob).where(SupervisorJob.id == ctx.job_id).with_for_update()
        )
        if (
            job is None
            or job.claim_token != ctx.claim_token
            or (job.locked_until is not None and job.locked_until <= datetime.now(UTC))
        ):
            raise JobSupersededError(
                "FENCING_VIOLATION: Worker lost claim_token ownership before write commit"
            )
        if (
            job.status
            in (SupervisorJobStatus.CANCELLING.value, SupervisorJobStatus.CANCELLED.value)
            or job.cancel_requested_at is not None
        ):
            raise JobCancelledError("Job cancellation detected inside fenced write transaction")
        if job.status != SupervisorJobStatus.RUNNING.value:
            raise JobSupersededError(f"Job is no longer RUNNING (status={job.status})")

    sess = db.scalar(select(DemoSession).where(DemoSession.id == session_id))
    if sess is None or not sess.is_active:
        raise JobSupersededError("DemoSession expired or inactive before fenced write commit")

    state_query = select(SupervisorState).where(SupervisorState.session_id == session_id)
    if not ctx.job_id:
        state_query = state_query.with_for_update(read=True)
    state = db.scalar(state_query.execution_options(populate_existing=True))
    if state is None or state.world_epoch != ctx.world_epoch:
        raise JobSupersededError("world_epoch changed (session reset) before fenced write commit")


def sanitize_provider_error(exc: Exception) -> str:
    """Return a short, safe error summary without API keys, bearer tokens, or headers."""
    name = type(exc).__name__
    msg = str(exc)
    for marker in ("Bearer ", "x-goog-api-key", "x-api-key", "api_key", "AIza", "AQ.", "sk-"):
        if marker.lower() in msg.lower():
            return f"{name}: provider call failed (sensitive details redacted)"
    clean = " ".join(msg.split())
    return f"{name}: {clean[:220]}" if clean else name
