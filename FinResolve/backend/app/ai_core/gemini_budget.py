"""Budget participation in GeminiStore's short PostgreSQL transactions."""

from contextvars import ContextVar
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.ai_core.gemini_types import GatewayError, Route, Usage
from app.ai_core.pricebook import PROMOTION_END, TextRates, standard_text_rates
from app.ai_core.telemetry import (
    BudgetExhaustedError,
    JobSupersededError,
    assert_execution_fencing_in_txn,
    get_execution_context,
)
from app.core.config import Settings
from app.models.enums import LlmExecutionState
from app.models.gemini import GeminiAttempt
from app.models.session import DemoSession
from app.models.supervisor import SupervisorState

RESOURCE_LOCK = "__resource_budget__"
RESEARCH_SCOPE: ContextVar[tuple[str, str] | None] = ContextVar(
    "gemini_research_scope", default=None
)


def scoped_state(db: Session, row: GeminiAttempt, *, fence: bool) -> SupervisorState | None:
    if row.budget_session_id is None:
        return None
    state = db.get(SupervisorState, row.budget_session_id, with_for_update=True)
    if not fence:
        return state if state and state.world_epoch == row.budget_epoch else None
    session = db.get(DemoSession, row.budget_session_id)
    if (
        state is None
        or state.world_epoch != row.budget_epoch
        or session is None
        or not session.is_active
    ):
        raise JobSupersededError("Gemini attempt scope is stale")
    ctx = get_execution_context()
    if (
        ctx is None
        or not ctx.durable_scope
        or ctx.session_id != row.budget_session_id
        or ctx.world_epoch != row.budget_epoch
        or (ctx.job_id or None) != row.job_id
    ):
        raise JobSupersededError("Gemini reservation owner changed")
    assert_execution_fencing_in_txn(db, session_id=row.budget_session_id)
    return state


def bind_scope(row: GeminiAttempt, logical_turn_id: str | None) -> None:
    row.logical_turn_id = logical_turn_id or row.id
    research = RESEARCH_SCOPE.get()
    if research is not None:
        row.budget_subject, row.budget_task_id = research
    ctx = get_execution_context()
    if ctx is not None:
        row.agent_id = ctx.model_agent_id
    if ctx is not None and ctx.durable_scope:
        row.budget_session_id = ctx.session_id
        row.budget_subject = ctx.budget_subject or ctx.session_id
        row.budget_epoch = ctx.world_epoch
        row.job_id = ctx.job_id or None
        row.budget_task_id = ctx.task_budget.task_id if ctx.task_budget is not None else None
        row.budget_case_id = ctx.budget_case_id


def reserve(
    db: Session,
    row: GeminiAttempt,
    route: Route,
    settings: Settings,
    now: float,
    output_bound: int,
) -> None:
    state = scoped_state(db, row, fence=True)
    live = (
        GeminiAttempt.accounted_input.is_not(None),
        GeminiAttempt.status.not_in(("RELEASED_UNSENT", "SKIPPED", "EXPIRED")),
    )
    counts = db.execute(
        select(
            func.count().filter(GeminiAttempt.kind == "GENERATE"),
            func.count().filter(GeminiAttempt.kind == "COUNT"),
            func.count().filter(GeminiAttempt.kind.in_(("CATALOG", "KEY_LOOKUP"))),
            func.coalesce(func.sum(GeminiAttempt.accounted_input), 0),
            func.coalesce(func.sum(GeminiAttempt.accounted_output), 0),
            func.coalesce(func.sum(GeminiAttempt.accounted_cost_usd), 0),
            func.count().filter(
                GeminiAttempt.kind == "GENERATE",
                GeminiAttempt.budget_session_id == row.budget_session_id,
                GeminiAttempt.budget_subject == row.budget_subject,
            ),
        ).where(*live)
    ).one()
    generations, count_calls, probes, total_in, total_out, total_cost, subject_generations = counts
    if row.kind in ("CATALOG", "KEY_LOOKUP"):
        if probes >= settings.gemini_budget_global_catalog_requests:
            raise BudgetExhaustedError("Gemini administrative request cap reached")
        row.reserved_output = row.accounted_input = row.accounted_output = 0
        row.accounted_cost_usd = Decimal(0)
        row.status, row.deadline = "RESERVED", now + 60
        return
    is_generate = row.kind == "GENERATE"
    input_bound = row.reserved_input if is_generate else 0
    result_bound = output_bound if is_generate else 0
    price_bound = Decimal(0)
    if is_generate:
        rates = reference_rates(route, now)
        high = standard_text_rates(
            route.model, max(datetime.fromtimestamp(now, UTC), PROMOTION_END)
        )
        price_bound = (
            input_bound
            * max((rate.input for rate in (rates, high) if rate is not None), default=Decimal(10))
            + result_bound
            * max((rate.output for rate in (rates, high) if rate is not None), default=Decimal(10))
        ) / 1_000_000
        row.outcome_metadata = {
            **(row.outcome_metadata or {}),
            "reserved_reference": rates.version if rates else None,
            "reserved_cost_usd": str(price_bound),
        }

    if (
        (generations >= settings.gemini_budget_global_generations)
        or (not is_generate and count_calls >= settings.gemini_budget_global_count_requests)
        or (
            not is_generate
            and (
                (total_in or 0) >= settings.gemini_budget_global_input_tokens
                or (total_out or 0) >= settings.gemini_budget_global_output_tokens
                or (total_cost or 0) >= settings.gemini_budget_global_usd
            )
        )
        or (total_in or 0) + input_bound > settings.gemini_budget_global_input_tokens
        or (total_out or 0) + result_bound > settings.gemini_budget_global_output_tokens
        or (total_cost or 0) + price_bound > settings.gemini_budget_global_usd
        or (
            is_generate
            and row.budget_subject is not None
            and subject_generations >= settings.gemini_budget_subject_generations
        )
    ):
        raise BudgetExhaustedError("Gemini durable resource cap reached")
    ctx = get_execution_context()
    case_id = row.budget_case_id
    case_usd = settings.gemini_budget_case_usd
    case_token_cap_enabled = settings.gemini_dynamic_routing_enabled or bool(
        settings.env_gemini_projects
    )
    if case_id is not None and (case_token_cap_enabled or case_usd is not None):
        case_tokens, case_cost = db.execute(
            select(
                func.coalesce(
                    func.sum(GeminiAttempt.accounted_input + GeminiAttempt.accounted_output), 0
                ),
                func.coalesce(func.sum(GeminiAttempt.accounted_cost_usd), 0),
            ).where(
                *live,
                GeminiAttempt.kind == "GENERATE",
                GeminiAttempt.budget_session_id == row.budget_session_id,
                or_(
                    GeminiAttempt.budget_case_id == case_id,
                    GeminiAttempt.budget_case_id.is_(None)
                    & (GeminiAttempt.budget_subject == case_id),
                ),
            )
        ).one()
        if case_token_cap_enabled and (
            (case_tokens or 0) + input_bound + result_bound > settings.gemini_budget_case_tokens
        ):
            raise BudgetExhaustedError("Gemini Case token budget exhausted")
        if case_usd is not None and (case_cost or Decimal(0)) + price_bound > case_usd:
            raise BudgetExhaustedError("Gemini Case cost budget exhausted")
    task_budget = ctx.task_budget if ctx and row.budget_task_id else None
    if task_budget is not None:
        calls, spent_in, spent_out, spent_cost = db.execute(
            select(
                func.count(),
                func.coalesce(func.sum(GeminiAttempt.accounted_input), 0),
                func.coalesce(func.sum(GeminiAttempt.accounted_output), 0),
                func.coalesce(func.sum(GeminiAttempt.accounted_cost_usd), 0),
            ).where(
                *live,
                GeminiAttempt.kind == "GENERATE",
                GeminiAttempt.budget_session_id == row.budget_session_id,
                GeminiAttempt.budget_task_id == task_budget.task_id,
            )
        ).one()
        needed_in = (spent_in or 0) + input_bound
        needed_out = (spent_out or 0) + result_bound
        if (
            calls >= task_budget.max_calls
            or needed_in > task_budget.max_input
            or needed_out > task_budget.max_output
            or needed_in + needed_out > task_budget.max_total
            or (spent_cost or 0) + price_bound > Decimal(str(task_budget.max_cost))
        ):
            raise BudgetExhaustedError("Gemini task budget exhausted")

    if state is not None:
        session_calls, session_tokens = db.execute(
            select(
                func.count(),
                func.coalesce(
                    func.sum(GeminiAttempt.accounted_input + GeminiAttempt.accounted_output), 0
                ),
            ).where(
                *live,
                GeminiAttempt.kind == "GENERATE",
                GeminiAttempt.budget_session_id == row.budget_session_id,
            )
        ).one()
        if (
            max(session_calls, state.llm_attempts_count + state.llm_reserved_calls)
            >= state.llm_budget_calls
            or max(session_tokens or 0, state.llm_tokens_used + state.llm_reserved_tokens)
            + input_bound
            + result_bound
            > state.llm_budget_tokens
        ):
            raise BudgetExhaustedError("Session LLM budget exhausted")
        if is_generate:
            state.llm_reserved_calls += 1
            state.llm_reserved_tokens += input_bound + result_bound

    row.reserved_output = result_bound
    row.accounted_input = input_bound
    row.accounted_output = result_bound
    row.accounted_cost_usd = price_bound
    row.status = "RESERVED"
    row.deadline = now + settings.model_timeout_seconds + 30


def _activity(
    db: Session,
    row: GeminiAttempt,
    kind: LlmExecutionState,
    title: str,
    *,
    total: int | None = None,
    reason: str | None = None,
) -> None:
    if row.job_id is None or row.budget_session_id is None or row.budget_epoch is None:
        return
    from app.supervisor.service import record_activity

    record_activity(
        db,
        session_id=row.budget_session_id,
        world_epoch=row.budget_epoch,
        job_id=row.job_id,
        kind=kind.value,
        title_vi=title,
        metadata_json={
            "attempt_id": row.id,
            "model_task": row.task,
            "agent_id": row.agent_id,
            "model_name": row.model,
            "total_tokens": total,
            "failure_category": reason,
        },
    )


def reference_rates(route: Route, now: float) -> TextRates | None:
    if route.input_rate is not None and route.output_rate is not None:
        version = f"operator:{route.input_rate}:{route.cached_rate}:{route.output_rate}"
        return TextRates(route.input_rate, route.cached_rate, route.output_rate, version)
    return standard_text_rates(route.model, datetime.fromtimestamp(now, UTC))


def dispatched(db: Session, row: GeminiAttempt, route: Route, now: float) -> None:
    if row.kind == "GENERATE" and (rates := reference_rates(route, now)) is not None:
        exposure = (
            row.reserved_input * rates.input + (row.reserved_output or 0) * rates.output
        ) / 1_000_000
        if exposure > (row.accounted_cost_usd or 0):
            raise GatewayError("DISPATCH_PRICE_EXCEEDS_RESERVATION")
        row.price_snapshot = {
            "input": str(rates.input),
            "cached": str(rates.cached_input) if rates.cached_input is not None else None,
            "output": str(rates.output),
            "version": rates.version,
        }
    row.started_at = now
    state = scoped_state(db, row, fence=True)
    if state is not None and row.kind == "GENERATE":
        state.llm_dispatched_count += 1
        state.llm_execution_state = LlmExecutionState.LLM_CALL_STARTED.value
        _activity(db, row, LlmExecutionState.LLM_CALL_STARTED, "Đang gọi mô hình Gemini")
    row.status = "DISPATCH_INTENT"


def release(db: Session, row: GeminiAttempt) -> None:
    state = scoped_state(db, row, fence=False)
    if state is not None and row.kind == "GENERATE" and row.status == "RESERVED":
        state.llm_reserved_calls = max(0, state.llm_reserved_calls - 1)
        state.llm_reserved_tokens = max(
            0, state.llm_reserved_tokens - row.reserved_input - (row.reserved_output or 0)
        )
    row.status = "RELEASED_UNSENT"
    row.started_at = None
    row.accounted_input = row.accounted_output = 0
    row.accounted_cost_usd = Decimal(0)


def settle(
    db: Session,
    row: GeminiAttempt,
    usage: Usage,
    error: GatewayError | None,
    model_version: str | None,
    *,
    recovered: bool = False,
) -> None:
    if row.kind != "GENERATE":
        row.status = "FAILED" if error else "SUCCESS"
        return
    state = scoped_state(db, row, fence=False)
    previous_tokens = (row.accounted_input or 0) + (row.accounted_output or 0)
    uncertain = usage.completeness != "COMPLETE"
    if row.price_snapshot and (model_version is None or row.model == model_version):
        snapshot = row.price_snapshot
        cache = snapshot.get("cached")
        rates = TextRates(
            Decimal(snapshot["input"] or "0"),
            Decimal(cache) if cache is not None else None,
            Decimal(snapshot["output"] or "0"),
            snapshot["version"] or "unknown",
        )
        row.paid_estimate_usd = rates.reference_cost(usage)

    row.accounted_input = (
        max(row.accounted_input or 0, usage.input or 0) if uncertain else usage.input
    )
    output = (usage.output or 0) + (usage.thinking or 0)
    row.accounted_output = max(row.accounted_output or 0, output) if uncertain else output
    if row.paid_estimate_usd is not None:
        row.accounted_cost_usd = row.paid_estimate_usd
    row.status = "UNKNOWN" if usage.completeness == "UNKNOWN" else "FAILED" if error else "SUCCESS"
    if state is None:
        return
    if recovered:
        state.llm_tokens_used = max(0, state.llm_tokens_used - previous_tokens) + max(
            usage.total or 0, (row.accounted_input or 0) + (row.accounted_output or 0)
        )
        if not uncertain:
            state.llm_tokens_unknown_count = max(0, state.llm_tokens_unknown_count - 1)
        return
    state.llm_reserved_calls = max(0, state.llm_reserved_calls - 1)
    state.llm_reserved_tokens = max(
        0, state.llm_reserved_tokens - row.reserved_input - (row.reserved_output or 0)
    )
    state.llm_attempts_count += 1
    state.llm_tokens_used += max(
        usage.total or 0, (row.accounted_input or 0) + (row.accounted_output or 0)
    )
    if uncertain:
        state.llm_tokens_unknown_count += 1
    now = datetime.now(UTC)
    if error is None:
        state.llm_succeeded_count += 1
        state.llm_calls_count += 1
        state.last_llm_succeeded_at = now
        state.llm_execution_state = LlmExecutionState.LLM_CALL_SUCCEEDED.value
        state.last_llm_error = None
    else:
        state.llm_failed_count += 1
        state.llm_timeout_count += int(error.code == "PROVIDER_TIMEOUT")
        state.last_llm_failed_at = now
        state.llm_execution_state = LlmExecutionState.LLM_CALL_FAILED.value
        state.last_llm_error = error.code
    state.updated_at = now
    _activity(
        db,
        row,
        LlmExecutionState.LLM_CALL_SUCCEEDED
        if error is None
        else LlmExecutionState.LLM_CALL_FAILED,
        "Đã ghi nhận phản hồi Gemini" if error is None else "Đã ghi nhận lỗi từ Gemini",
        total=usage.total,
        reason=error.code if error else None,
    )
