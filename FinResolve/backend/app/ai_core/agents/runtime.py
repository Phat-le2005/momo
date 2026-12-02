"""Independent Agent Runtime: hardened deadline, unified retry, pricing, fencing & validators.

Hard Domain Invariants (Prompt 17.2 Phase A):
1. Single unified retry & fallback layer: `ModelAgentPlannerAdapter` bridges `LLMModelAdapter` via
   `RuntimeExecutionContext` so EVERY HTTP attempt (primary, retry, fallback) checks fencing +
   deadline + atomic budget reservation BEFORE dispatch and settles via `PricingRegistry`.
2. Real deadline propagation: `timeout_seconds` and `deadline_monotonic` are passed into
   `LLMModelAdapter.generate_structured_json(...)` -> HTTP `client.post(..., timeout=...)`.
3. Fencing checked BEFORE & AFTER provider calls, BEFORE & AFTER tool execution, and BEFORE
   result finalization.
4. Pluggable `DomainEvidenceValidator` and `ResultBuilder` support specialized domain schemas
   (e.g. `FinanceInvestigationResult`) without duplicating the runtime loop.
"""

from __future__ import annotations

import inspect
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Literal, Protocol

import httpx
from pydantic import ValidationError
from sqlalchemy import select

from app.ai_core.agents.budget import (
    BudgetLimits,
    BudgetNode,
    BudgetReservation,
    DeadlineController,
)
from app.ai_core.agents.context import ContextBuilderProtocol, RoleContextBuilder
from app.ai_core.agents.definitions import (
    AgentActivationState,
    AgentDefinition,
    SystemPromptLoader,
)
from app.ai_core.agents.pricing import (
    DEFAULT_PRICING_REGISTRY,
    PricingRegistry,
    estimate_text_tokens,
)
from app.ai_core.agents.schemas import (
    AgentExecutionMetrics,
    AgentHandoffRequest,
    AgentInvestigationResult,
    AgentOutcome,
    AgentRunStatus,
    AgentStepActionKind,
    AgentStepDecision,
    AgentTerminationReason,
    FindingVerificationStatus,
)
from app.ai_core.agents.scoped_tools import (
    EvidenceCacheBackend,
    ReadToolBackend,
    ScopedAgentToolExecutor,
)
from app.ai_core.agents.state import AgentEvidenceKind, AgentRunState
from app.ai_core.context_packet import ContextPacketOverflowError
from app.ai_core.model_adapter import LLMModelAdapter, ModelAdapter
from app.ai_core.telemetry import (
    BudgetExhaustedError,
    JobCancelledError,
    JobSupersededError,
    LlmInvocationRecord,
    LlmRequestDescriptor,
    ModelTaskBudget,
    RuntimeExecutionContext,
    get_execution_context,
    get_investigation_deadline,
    reset_execution_context,
    set_execution_context,
)
from app.db.session import get_sessionmaker
from app.models.gemini import GeminiAttempt


@dataclass(frozen=True)
class PlannerTurnResult:
    """Result of one planner turn (deterministic or live LLM provider invocation)."""

    decision: AgentStepDecision
    is_deterministic: bool = False
    provider: str = "deterministic"
    model_name: str = "deterministic"
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    thinking_tokens: int | None = None
    total_tokens: int | None = None
    estimated_cost_usd: float | None = None
    usage_completeness: Literal["EXACT", "PARTIAL", "UNKNOWN"] = "EXACT"
    is_fallback: bool = False


class AgentPlannerAdapter(Protocol):
    """Protocol for planner adapters plugged into `IndependentAgentRuntime`."""

    def decide_next_step(
        self,
        *,
        system_prompt: str,
        user_message: str,
        state: AgentRunState,
        definition: AgentDefinition,
        budget: BudgetNode,
        deadline: DeadlineController,
    ) -> PlannerTurnResult: ...


class DomainEvidenceValidator(Protocol):
    """Domain-specific completion & evidence validator hook (Finance/Ops/Risk/Support)."""

    def validate_completion(
        self,
        *,
        decision: AgentStepDecision,
        state: AgentRunState,
        definition: AgentDefinition,
    ) -> tuple[bool, str | None]: ...


ResultBuilder = Callable[
    [AgentInvestigationResult, AgentRunState, AgentDefinition],
    AgentInvestigationResult,
]


class RetryableProviderError(RuntimeError):
    """Raised by provider adapters when a failure is safe to retry within budget & deadline."""


def reason_once(
    planner: AgentPlannerAdapter,
    *,
    system_prompt: str,
    user_message: str,
    state: AgentRunState,
    definition: AgentDefinition,
    budget: BudgetNode,
    deadline: DeadlineController,
) -> PlannerTurnResult:
    """One guarded reasoning quantum. The caller owns tool dispatch and continuation."""
    state.assert_fencing()
    deadline.assert_can_continue()
    turn = planner.decide_next_step(
        system_prompt=system_prompt,
        user_message=user_message,
        state=state,
        definition=definition,
        budget=budget,
        deadline=deadline,
    )
    state.assert_fencing()
    deadline.assert_can_continue()
    return turn


class ModelAgentPlannerAdapter:
    """Bridges `ModelAdapter.generate_structured_json` with unified budget, pricing, & deadline.

    Eliminates nested retries: when wrapping `LLMModelAdapter`, delegates retry/fallback to
    `LLMModelAdapter._invoke_provider` while wiring every single HTTP attempt into
    `RuntimeExecutionContext` for pre-call fencing, deadline, atomic budget reservation, and
    `PricingRegistry` settlement.
    """

    def __init__(
        self,
        model_adapter: ModelAdapter,
        *,
        pricing_registry: PricingRegistry = DEFAULT_PRICING_REGISTRY,
        per_request_timeout_seconds: float = 20.0,
        output_token_limit: int = 1536,
        thinking_budget_tokens: int = 256,
        max_retries_override: int | None = None,
        allow_fallback: bool = True,
    ) -> None:
        self._adapter = model_adapter
        self._pricing = pricing_registry
        self._per_request_timeout_seconds = max(0.1, per_request_timeout_seconds)
        self._output_token_limit = max(128, output_token_limit)
        self._thinking_budget_tokens = max(0, thinking_budget_tokens)
        self._max_retries_override = max_retries_override
        self._allow_fallback = allow_fallback

    def decide_next_step(
        self,
        *,
        system_prompt: str,
        user_message: str,
        state: AgentRunState,
        definition: AgentDefinition,
        budget: BudgetNode,
        deadline: DeadlineController,
    ) -> PlannerTurnResult:
        state.assert_fencing()
        deadline.assert_can_continue()
        eff_timeout = deadline.effective_request_timeout(self._per_request_timeout_seconds)
        if eff_timeout <= 0.0:
            raise TimeoutError("DEADLINE_EXCEEDED: insufficient time left before provider call")

        # Per-attempt reservation stack managed via RuntimeExecutionContext (no nested retries!)
        active_res: list[BudgetReservation] = []
        hook_invoked = {"count": 0}
        last_record: list[LlmInvocationRecord] = []

        def _before_llm_call(descriptor: LlmRequestDescriptor | None = None) -> None:
            hook_invoked["count"] += 1
            state.assert_fencing()
            deadline.assert_can_continue()
            prov = descriptor.provider if descriptor else (definition.model_provider or "gemini")
            mdl = descriptor.model if descriptor else (definition.model_name or "gemini-3.6-flash")
            est_in = estimate_text_tokens(system_prompt) + estimate_text_tokens(user_message)
            est_out = descriptor.output_token_limit if descriptor else self._output_token_limit
            est_th = (
                int(descriptor.thinking_token_allowance or 0)
                if descriptor
                else self._thinking_budget_tokens
            )
            est_cost, _ = self._pricing.estimate_reservation_cost(
                provider=prov,
                model_name=mdl,
                estimated_input_tokens=est_in,
                output_token_limit=est_out,
                thinking_budget_tokens=est_th,
            )
            res = budget.reserve_provider_invocation(
                estimated_input_tokens=est_in,
                estimated_output_tokens=est_out,
                estimated_tokens=est_in + est_out + est_th,
                estimated_cost_usd=est_cost,
                is_retry=(descriptor.attempt_number > 1 and not descriptor.is_fallback_model)
                if descriptor
                else False,
                is_fallback=descriptor.is_fallback_model if descriptor else False,
            )
            active_res.append(res)

        def _release_reservation() -> None:
            if active_res:
                budget.release_reservation(active_res.pop())

        def _record_llm_outcome(record: LlmInvocationRecord) -> None:
            last_record.append(record)
            res = active_res.pop() if active_res else None
            if res is None:
                return
            calc = self._pricing.calculate_cost(
                provider=record.provider,
                model_name=record.model_name,
                prompt_tokens=record.prompt_tokens,
                completion_tokens=record.completion_tokens,
                thinking_tokens=record.thinking_tokens,
                tokens_unknown=record.tokens_unknown,
                usage=record.usage,
            )
            budget.settle_provider_invocation(
                res,
                prompt_tokens=record.prompt_tokens,
                completion_tokens=record.completion_tokens,
                thinking_tokens=record.thinking_tokens,
                total_tokens=record.total_tokens,
                estimated_cost_usd=calc.calculated_cost_usd,
                usage_completeness=calc.completeness,
                failed=not record.succeeded,
                uncertain_in_flight=record.timed_out,
            )

        parent = get_execution_context()

        def _check_guard(stage: str) -> None:
            if parent is not None:
                parent.check_guard(stage)
            state.assert_fencing()
            deadline.assert_can_continue()

        exec_ctx = RuntimeExecutionContext(
            job_id="",
            session_id=state.session_id,
            claim_token="",
            world_epoch=state.world_epoch,
            check_guard=_check_guard,
            before_llm_call=_before_llm_call,
            record_llm_outcome=_record_llm_outcome,
            emit_activity=lambda *_a: None,
            release_llm_reservation=_release_reservation,
            model_agent_id=definition.agent_id,
        )
        if parent is not None:
            exec_ctx = replace(
                parent,
                check_guard=_check_guard,
                budget_subject=state.incident_id or parent.budget_subject or state.case_id,
                budget_case_id=state.case_id or parent.budget_case_id,
                model_agent_id=definition.agent_id,
                task_budget=ModelTaskBudget(
                    state.agent_run_id,
                    budget.limits.max_llm_requests,
                    budget.limits.max_input_tokens,
                    budget.limits.max_output_tokens,
                    budget.limits.max_total_tokens,
                    budget.limits.max_cost_usd,
                ),
            )
        ctx_token = set_execution_context(exec_ctx)
        try:
            supports_kwargs = isinstance(self._adapter, LLMModelAdapter) or (
                "timeout_seconds"
                in inspect.signature(self._adapter.generate_structured_json).parameters
            )
            if supports_kwargs:
                raw_res = self._adapter.generate_structured_json(  # type: ignore[call-arg]
                    system_prompt,
                    user_message,
                    timeout_seconds=eff_timeout,
                    deadline_monotonic=deadline.deadline_monotonic,
                    max_retries_override=self._max_retries_override,
                    allow_fallback=self._allow_fallback,
                )
            else:
                # Fallback path for simple/fake ModelAdapters that do not invoke hooks
                _before_llm_call(None)
                try:
                    raw_res = self._adapter.generate_structured_json(system_prompt, user_message)
                except (httpx.TimeoutException, TimeoutError):
                    if active_res:
                        budget.settle_provider_invocation(
                            active_res.pop(),
                            usage_completeness="UNKNOWN",
                            failed=True,
                            uncertain_in_flight=True,
                        )
                    raise
                except Exception:
                    if active_res:
                        budget.settle_provider_invocation(
                            active_res.pop(), usage_completeness="PARTIAL", failed=True
                        )
                    raise
                if raw_res is not None and active_res:
                    calc = self._pricing.calculate_cost(
                        provider=raw_res.provider,
                        model_name=raw_res.model_name,
                        prompt_tokens=raw_res.prompt_tokens if raw_res.total_tokens > 0 else None,
                        completion_tokens=(
                            raw_res.completion_tokens if raw_res.total_tokens > 0 else None
                        ),
                        tokens_unknown=raw_res.total_tokens <= 0,
                    )
                    budget.settle_provider_invocation(
                        active_res.pop(),
                        prompt_tokens=raw_res.prompt_tokens,
                        completion_tokens=raw_res.completion_tokens,
                        total_tokens=raw_res.total_tokens,
                        estimated_cost_usd=calc.calculated_cost_usd,
                        usage_completeness=calc.completeness,
                    )
        finally:
            while active_res:
                budget.release_reservation(active_res.pop())
            reset_execution_context(ctx_token)
            if exec_ctx.durable_scope:
                self._project_durable_usage(state, budget)

        # Reject late-arriving responses or stale workers AFTER provider returns!
        state.assert_fencing()
        deadline.assert_can_continue()

        if raw_res is None:
            raise RetryableProviderError("Provider returned empty structured JSON")
        try:
            decision = AgentStepDecision.model_validate(raw_res.data)
        except ValidationError as exc:
            raise ValueError(f"PLANNER_SCHEMA_INVALID: {exc}") from exc

        calc_final = self._pricing.calculate_cost(
            provider=raw_res.provider,
            model_name=raw_res.model_name,
            prompt_tokens=raw_res.prompt_tokens if raw_res.total_tokens > 0 else None,
            completion_tokens=raw_res.completion_tokens if raw_res.total_tokens > 0 else None,
            tokens_unknown=raw_res.total_tokens <= 0,
        )
        return PlannerTurnResult(
            decision=decision,
            is_deterministic=False,
            provider=raw_res.provider,
            model_name=raw_res.model_name,
            prompt_tokens=raw_res.prompt_tokens,
            completion_tokens=raw_res.completion_tokens,
            total_tokens=raw_res.total_tokens,
            estimated_cost_usd=calc_final.calculated_cost_usd,
            usage_completeness=calc_final.completeness,
            is_fallback=bool(last_record and last_record[-1].is_fallback),
        )

    @staticmethod
    def _project_durable_usage(state: AgentRunState, budget: BudgetNode) -> None:
        with get_sessionmaker()() as db:
            rows = db.scalars(
                select(GeminiAttempt).where(
                    GeminiAttempt.kind == "GENERATE",
                    GeminiAttempt.budget_session_id == state.session_id,
                    GeminiAttempt.budget_task_id == state.agent_run_id,
                    GeminiAttempt.status.in_(("SUCCESS", "FAILED", "UNKNOWN")),
                )
            ).all()
            for attempt in rows:
                in_tokens = attempt.accounted_input or 0
                out_tokens = attempt.accounted_output or 0
                known_cost = attempt.paid_estimate_usd
                budget.settle_provider_invocation(
                    BudgetReservation(
                        attempt.id,
                        in_tokens,
                        out_tokens,
                        in_tokens + out_tokens,
                        float(attempt.accounted_cost_usd or 0),
                    ),
                    prompt_tokens=attempt.input_tokens,
                    completion_tokens=attempt.output_tokens,
                    thinking_tokens=attempt.thinking_tokens,
                    total_tokens=attempt.total_tokens,
                    estimated_cost_usd=float(known_cost) if known_cost is not None else None,
                    usage_completeness=(
                        "EXACT"
                        if known_cost is not None
                        else "UNKNOWN"
                        if attempt.status == "UNKNOWN"
                        else "PARTIAL"
                    ),
                    failed=attempt.error is not None,
                    uncertain_in_flight=attempt.status == "UNKNOWN",
                    durable_projection=True,
                )


class IndependentAgentRuntime:
    """Shared bounded investigation loop executing an isolated specialized Agent run."""

    def __init__(
        self,
        *,
        definition: AgentDefinition,
        planner: AgentPlannerAdapter,
        tool_backend: ReadToolBackend,
        prompt_loader: SystemPromptLoader | None = None,
        context_builder: ContextBuilderProtocol | None = None,
        evidence_validator: DomainEvidenceValidator | None = None,
        result_builder: ResultBuilder | None = None,
        allow_experimental: bool = True,
    ) -> None:
        if definition.activation_state == AgentActivationState.DISABLED:
            raise ValueError(
                f"AGENT_DISABLED: agent '{definition.agent_id}' is disabled and cannot be executed"
            )
        if (
            definition.activation_state == AgentActivationState.EXPERIMENTAL
            and not allow_experimental
        ):
            raise ValueError(
                f"AGENT_EXPERIMENTAL_BLOCKED: agent '{definition.agent_id}' requires "
                "allow_experimental=True"
            )
        self._definition = definition
        self._planner = planner
        self._tool_backend = tool_backend
        self._prompt_loader = prompt_loader or SystemPromptLoader()
        self._loaded_prompt = self._prompt_loader.load_for_definition(definition)
        self._context_builder: ContextBuilderProtocol = context_builder or RoleContextBuilder(
            definition=definition,
            loaded_prompt=self._loaded_prompt,
        )
        self._evidence_validator = evidence_validator
        self._result_builder = result_builder

    @property
    def definition(self) -> AgentDefinition:
        return self._definition

    @property
    def context_builder(self) -> ContextBuilderProtocol:
        return self._context_builder

    def _build_agent_budget(self, parent_budget: BudgetNode | None) -> BudgetNode:
        limits = BudgetLimits(
            max_llm_requests=self._definition.max_llm_requests,
            max_input_tokens=self._definition.max_input_tokens,
            max_output_tokens=self._definition.max_output_tokens,
            max_total_tokens=self._definition.max_total_tokens,
            max_cost_usd=self._definition.max_cost_usd,
            max_tool_calls=self._definition.max_tool_calls,
            max_replans=self._definition.max_replans,
            max_wall_time_seconds=self._definition.max_wall_time_seconds,
        )
        return BudgetNode(
            scope_name=f"agent:{self._definition.agent_id}",
            limits=limits,
            parent=parent_budget,
        )

    def _verify_completion_contract(
        self,
        *,
        decision: AgentStepDecision,
        state: AgentRunState,
    ) -> tuple[bool, str | None]:
        """Backend verification of evidence kinds, scope, grounding, & domain validator."""
        sc = self._definition.stop_conditions
        factual_obs = [
            o
            for o in state.authoritative_observations
            if o.evidence_kind
            in (AgentEvidenceKind.OBSERVED_FACT, AgentEvidenceKind.OBSERVED_ABSENCE)
        ]
        if len(factual_obs) < sc.min_authoritative_observations:
            return (
                False,
                f"INSUFFICIENT_OBSERVATIONS: need >= {sc.min_authoritative_observations} "
                f"authoritative factual observations, have {len(factual_obs)}",
            )
        missing_tools = sc.required_tools_before_complete - state.successful_tool_names()
        if missing_tools:
            return (
                False,
                f"MISSING_REQUIRED_TOOLS: must execute {sorted(missing_tools)} before COMPLETE",
            )
        if sc.require_evidence_refs_for_supported_findings:
            for finding in decision.findings:
                if finding.verification_status == FindingVerificationStatus.SUPPORTED:
                    if not finding.evidence_refs:
                        return (
                            False,
                            f"UNGROUNDED_FINDING: finding '{finding.finding_id}' marked SUPPORTED "
                            "without evidence_refs",
                        )
                    has_factual_ref = False
                    for ref in finding.evidence_refs:
                        obs = state.find_observation(ref)
                        if obs is None:
                            return (
                                False,
                                f"UNKNOWN_EVIDENCE_REFS: finding '{finding.finding_id}' cites "
                                f"unobserved ref '{ref}'",
                            )
                        if (obs.scope_session_id and obs.scope_session_id != state.session_id) or (
                            obs.scope_merchant_id and obs.scope_merchant_id != state.merchant_id
                        ):
                            return (
                                False,
                                f"EVIDENCE_SCOPE_MISMATCH: ref '{ref}' outside agent scope",
                            )
                        if obs.evidence_kind in (
                            AgentEvidenceKind.OBSERVED_FACT,
                            AgentEvidenceKind.OBSERVED_ABSENCE,
                        ):
                            has_factual_ref = True
                    if not has_factual_ref:
                        return (
                            False,
                            f"POLICY_ONLY_EVIDENCE: finding '{finding.finding_id}' cannot be "
                            "SUPPORTED using only POLICY_REFERENCE without factual observation",
                        )

        if self._evidence_validator is not None:
            return self._evidence_validator.validate_completion(
                decision=decision,
                state=state,
                definition=self._definition,
            )
        return True, None

    def run(
        self,
        state: AgentRunState,
        *,
        parent_budget: BudgetNode | None = None,
        parent_deadline: DeadlineController | None = None,
        evidence_cache: EvidenceCacheBackend | None = None,
        simulate_timeout: bool = False,
    ) -> AgentInvestigationResult:
        """Execute an isolated bounded investigation run and return structured result."""
        if state.agent_id != self._definition.agent_id:
            raise ValueError(
                f"STATE_AGENT_MISMATCH: state.agent_id '{state.agent_id}' != "
                f"runtime '{self._definition.agent_id}'"
            )

        budget = self._build_agent_budget(parent_budget)
        wall_time = self._definition.max_wall_time_seconds
        inherited_deadline = get_investigation_deadline()
        if inherited_deadline is not None:
            wall_time = min(wall_time, max(0.0, inherited_deadline - time.monotonic()))
        deadline = DeadlineController(max_wall_time_seconds=wall_time, parent=parent_deadline)
        # Synchronize AgentRunState.deadline with DeadlineController (single source of truth)
        state.deadline = deadline.deadline_utc

        tool_exec = ScopedAgentToolExecutor(
            definition=self._definition,
            state=state,
            tool_backend=self._tool_backend,
            budget=budget,
            deadline=deadline,
            evidence_cache=evidence_cache,
            simulate_timeout=simulate_timeout,
        )

        state.run_status = AgentRunStatus.RUNNING
        outcome = AgentOutcome.INCOMPLETE
        term_reason = AgentTerminationReason.MAX_STEPS_REACHED
        recommended_next_steps: list[str] = []
        requested_handoffs: list[AgentHandoffRequest] = []
        dup_suppressed = 0
        unauth_attempts = 0

        try:
            while state.current_step < self._definition.max_steps:
                state.assert_fencing()
                deadline.assert_can_continue()
                state.current_step += 1

                sys_prompt, user_msg = self._context_builder.build_messages(
                    state=state,
                    budget=budget,
                    deadline=deadline,
                )
                deadline.assert_can_continue()

                turn = reason_once(
                    self._planner,
                    system_prompt=sys_prompt,
                    user_message=user_msg,
                    state=state,
                    definition=self._definition,
                    budget=budget,
                    deadline=deadline,
                )

                if turn.is_deterministic:
                    budget.record_deterministic_round()

                decision = turn.decision
                state.validation_feedback = None
                if decision.hypotheses:
                    state.current_hypotheses = list(decision.hypotheses)
                if decision.findings:
                    state.findings = list(decision.findings)
                if decision.missing_information:
                    state.missing_information = list(decision.missing_information)
                if decision.missing_capabilities:
                    state.missing_capabilities = list(decision.missing_capabilities)
                if decision.recommended_next_steps:
                    recommended_next_steps = list(decision.recommended_next_steps)
                if decision.requested_handoffs:
                    requested_handoffs = list(decision.requested_handoffs)

                kind = decision.action_kind
                if kind in (AgentStepActionKind.READ_TOOL, AgentStepActionKind.PARALLEL_READ_TOOLS):
                    try:
                        outcomes = tool_exec.execute_graph(decision.tool_calls, decision.read_tasks)
                    except ValueError as exc:
                        state.validation_feedback = str(exc)
                        continue
                    for oc in outcomes:
                        if oc.status == "CACHED":
                            dup_suppressed += 1
                        elif oc.status == "DENIED":
                            unauth_attempts += 1
                            state.validation_feedback = oc.error_message
                        elif oc.status in ("INVALID_ARGS", "TIMEOUT", "ERROR"):
                            state.validation_feedback = oc.error_message
                    continue

                if kind == AgentStepActionKind.REPLAN:
                    budget.consume_replan()
                    state.replan_count += 1
                    continue

                if kind == AgentStepActionKind.COMPLETE:
                    ok, err = self._verify_completion_contract(decision=decision, state=state)
                    if not ok:
                        state.validation_feedback = err
                        continue
                    outcome = AgentOutcome.COMPLETED
                    term_reason = AgentTerminationReason.OBJECTIVE_ACHIEVED
                    state.run_status = AgentRunStatus.COMPLETED
                    break

                if kind == AgentStepActionKind.ESCALATE:
                    outcome = AgentOutcome.ESCALATED
                    term_reason = (
                        AgentTerminationReason.MISSING_CAPABILITY
                        if state.missing_capabilities
                        else AgentTerminationReason.INSUFFICIENT_EVIDENCE
                    )
                    state.run_status = AgentRunStatus.COMPLETED
                    break

                if kind == AgentStepActionKind.REQUEST_HANDOFF:
                    outcome = AgentOutcome.ESCALATED
                    term_reason = AgentTerminationReason.INSUFFICIENT_EVIDENCE
                    state.run_status = AgentRunStatus.COMPLETED
                    break

                if kind == AgentStepActionKind.STOP:
                    if state.missing_capabilities:
                        outcome = AgentOutcome.CAPABILITY_GAP
                        term_reason = AgentTerminationReason.MISSING_CAPABILITY
                    elif state.missing_information:
                        outcome = AgentOutcome.INCOMPLETE
                        term_reason = AgentTerminationReason.INSUFFICIENT_EVIDENCE
                    else:
                        outcome = AgentOutcome.INCOMPLETE
                        term_reason = AgentTerminationReason.NO_REMAINING_TOOLS
                    state.run_status = AgentRunStatus.COMPLETED
                    break

            state.assert_fencing()
            if state.run_status == AgentRunStatus.RUNNING:
                state.run_status = AgentRunStatus.COMPLETED
                outcome = AgentOutcome.INCOMPLETE
                term_reason = AgentTerminationReason.MAX_STEPS_REACHED

        except JobSupersededError:
            state.run_status = AgentRunStatus.SUPERSEDED
            outcome = AgentOutcome.CANCELLED
            term_reason = AgentTerminationReason.FENCING_LOST
            raise
        except JobCancelledError:
            state.run_status = AgentRunStatus.CANCELLED
            outcome = AgentOutcome.CANCELLED
            term_reason = AgentTerminationReason.CANCELLED
        except (TimeoutError, httpx.TimeoutException):
            state.run_status = AgentRunStatus.TIMED_OUT
            outcome = AgentOutcome.TIMED_OUT
            term_reason = AgentTerminationReason.DEADLINE_EXCEEDED
        except ContextPacketOverflowError:
            state.missing_information.append("CONTEXT_PACKET_OVERFLOW")
            state.run_status = AgentRunStatus.COMPLETED
            outcome = AgentOutcome.INCOMPLETE
            term_reason = AgentTerminationReason.INSUFFICIENT_EVIDENCE
        except BudgetExhaustedError:
            state.run_status = AgentRunStatus.BUDGET_EXHAUSTED
            outcome = AgentOutcome.BUDGET_EXHAUSTED
            term_reason = AgentTerminationReason.BUDGET_EXHAUSTED
        except Exception:
            state.run_status = AgentRunStatus.FAILED
            outcome = AgentOutcome.FAILED
            term_reason = AgentTerminationReason.PROVIDER_ERROR

        state.termination_reason = term_reason
        c = budget.consumption
        state.budget_consumption = {
            "deterministic_planner_rounds": c.deterministic_planner_rounds,
            "llm_api_requests": c.llm_api_requests,
            "retry_requests": c.retry_requests,
            "fallback_requests": c.fallback_requests,
            "failed_requests": c.failed_requests,
            "in_flight_uncertain_requests": c.in_flight_uncertain_requests,
            "tool_calls": c.tool_calls,
            "replans": c.replans,
            "prompt_tokens": c.prompt_tokens,
            "completion_tokens": c.completion_tokens,
            "total_tokens": c.total_tokens,
            "reported_cost_usd": c.reported_cost_usd,
            "usage_completeness": c.usage_completeness,
        }

        supporting_refs = list(state.known_evidence_refs)
        contradicting_refs: list[str] = []
        for h in state.current_hypotheses:
            for ref in h.contradicting_evidence_refs:
                if ref not in contradicting_refs:
                    contradicting_refs.append(ref)

        metrics = AgentExecutionMetrics(
            steps_executed=state.current_step,
            replan_count=state.replan_count,
            tool_calls_executed=c.tool_calls,
            duplicate_tool_calls_suppressed=dup_suppressed,
            unauthorized_tool_attempts=unauth_attempts,
            deterministic_planner_rounds=c.deterministic_planner_rounds,
            llm_api_requests=c.llm_api_requests,
            retry_requests=c.retry_requests,
            fallback_requests=c.fallback_requests,
            prompt_tokens=c.prompt_tokens,
            completion_tokens=c.completion_tokens,
            thinking_tokens=c.thinking_tokens,
            total_tokens=c.total_tokens,
            estimated_cost_usd=c.reported_cost_usd,
            usage_completeness=c.usage_completeness,
            elapsed_ms=deadline.elapsed_ms(),
            in_flight_uncertain_requests=c.in_flight_uncertain_requests,
        )

        safe_findings = []
        for f in state.findings:
            if f.verification_status == FindingVerificationStatus.SUPPORTED:
                valid_factual = any(
                    (obs := state.find_observation(r)) is not None
                    and obs.evidence_kind
                    in (AgentEvidenceKind.OBSERVED_FACT, AgentEvidenceKind.OBSERVED_ABSENCE)
                    for r in f.evidence_refs
                )
                if not f.evidence_refs or not valid_factual:
                    insuff = FindingVerificationStatus.INSUFFICIENT_EVIDENCE
                    safe_findings.append(f.model_copy(update={"verification_status": insuff}))
                    continue
            safe_findings.append(f)

        base_result = AgentInvestigationResult(
            agent_run_id=state.agent_run_id,
            agent_id=self._definition.agent_id,
            role=self._definition.role.value,
            objective=state.assigned_objective,
            outcome=outcome,
            findings=safe_findings,
            hypotheses=list(state.current_hypotheses),
            supporting_evidence_refs=supporting_refs,
            contradicting_evidence_refs=contradicting_refs,
            unknowns=list(state.missing_information),
            missing_capabilities=list(state.missing_capabilities),
            recommended_next_steps=recommended_next_steps,
            requested_handoffs=requested_handoffs,
            termination_reason=term_reason,
            execution_metrics=metrics,
        )

        if self._result_builder is not None:
            return self._result_builder(base_result, state, self._definition)
        return base_result
