"""Independent Agent Runtime: shared bounded loop with isolated state, budget, and fencing.

Hard Domain Invariants (Prompt 17.1 Sections 8, 12, 13, 14, 15, 16, 19):
1. Shared runtime library — never duplicates 7 near-identical runtime loops.
2. Each run gets an isolated `AgentRunState`, `BudgetNode`, `DeadlineController`,
   `RoleContextBuilder`, and `ScopedAgentToolExecutor`.
3. Backend enforces permissions, schema validation, duplicate suppression, stop conditions,
   hierarchical budgets, monotonic deadlines, cancellation, and worker fencing.
4. Planner calls clamp timeout to remaining deadline, enforce bounded retryable-only backoff,
   reserve budget BEFORE every attempt (including retries/fallbacks), and never disable TLS.
5. Never accepts LLM self-reported confidence or ungrounded completion when required evidence is
   missing.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Literal, Protocol

import httpx
from pydantic import ValidationError

from app.ai_core.agents.budget import BudgetLimits, BudgetNode, DeadlineController
from app.ai_core.agents.context import RoleContextBuilder
from app.ai_core.agents.definitions import (
    AgentActivationState,
    AgentDefinition,
    SystemPromptLoader,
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
from app.ai_core.agents.state import AgentRunState
from app.ai_core.model_adapter import ModelAdapter
from app.ai_core.telemetry import BudgetExhaustedError, JobCancelledError, JobSupersededError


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


class RetryableProviderError(RuntimeError):
    """Raised by provider adapters when a failure is safe to retry within budget & deadline."""


class ModelAgentPlannerAdapter:
    """Bridges existing `ModelAdapter.generate_structured_json` with budget, deadline, & retry."""

    def __init__(
        self,
        model_adapter: ModelAdapter,
        *,
        max_retries: int = 2,
        base_backoff_seconds: float = 0.25,
        per_request_timeout_seconds: float = 20.0,
        estimated_tokens_per_call: int = 2500,
        estimated_cost_per_call_usd: float = 0.002,
    ) -> None:
        self._adapter = model_adapter
        self._max_retries = max(0, max_retries)
        self._base_backoff_seconds = max(0.01, base_backoff_seconds)
        self._per_request_timeout_seconds = max(0.5, per_request_timeout_seconds)
        self._estimated_tokens = estimated_tokens_per_call
        self._estimated_cost = estimated_cost_per_call_usd
        self.in_flight_uncertain_requests = 0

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
        last_err: Exception | None = None
        for attempt in range(self._max_retries + 1):
            deadline.assert_can_continue()
            eff_timeout = deadline.effective_request_timeout(self._per_request_timeout_seconds)
            if eff_timeout <= 0.0:
                raise TimeoutError("DEADLINE_EXCEEDED: insufficient time left before provider call")

            reservation = budget.reserve_provider_invocation(
                estimated_tokens=self._estimated_tokens,
                estimated_cost_usd=self._estimated_cost,
                is_retry=attempt > 0,
                is_fallback=False,
            )
            try:
                raw_res = self._adapter.generate_structured_json(system_prompt, user_message)
                if raw_res is None:
                    budget.settle_provider_invocation(reservation, usage_completeness="PARTIAL")
                    raise RetryableProviderError("Provider returned empty structured JSON")

                decision = AgentStepDecision.model_validate(raw_res.data)
                completeness: Literal["EXACT", "PARTIAL", "UNKNOWN"] = (
                    "EXACT" if raw_res.total_tokens > 0 else "PARTIAL"
                )
                est_cost: float | None = None
                if completeness == "EXACT":
                    est_cost = round(
                        (raw_res.prompt_tokens / 1_000_000.0) * 0.15
                        + (raw_res.completion_tokens / 1_000_000.0) * 0.60,
                        8,
                    )
                budget.settle_provider_invocation(
                    reservation,
                    prompt_tokens=raw_res.prompt_tokens,
                    completion_tokens=raw_res.completion_tokens,
                    total_tokens=raw_res.total_tokens,
                    estimated_cost_usd=est_cost,
                    usage_completeness=completeness,
                )
                return PlannerTurnResult(
                    decision=decision,
                    is_deterministic=False,
                    provider=raw_res.provider,
                    model_name=raw_res.model_name,
                    prompt_tokens=raw_res.prompt_tokens,
                    completion_tokens=raw_res.completion_tokens,
                    total_tokens=raw_res.total_tokens,
                    estimated_cost_usd=est_cost,
                    usage_completeness=completeness,
                    is_fallback=raw_res.is_fallback,
                )
            except (httpx.TimeoutException, TimeoutError) as exc:
                # Provider does not support in-flight cancellation: record uncertain request!
                self.in_flight_uncertain_requests += 1
                budget.settle_provider_invocation(reservation, usage_completeness="UNKNOWN")
                last_err = exc
            except (RetryableProviderError, httpx.HTTPStatusError, httpx.TransportError) as exc:
                is_retryable = isinstance(exc, (RetryableProviderError, httpx.TransportError)) or (
                    isinstance(exc, httpx.HTTPStatusError)
                    and exc.response.status_code in (429, 500, 502, 503, 504)
                )
                budget.settle_provider_invocation(reservation, usage_completeness="PARTIAL")
                last_err = exc
                if not is_retryable:
                    raise
            except ValidationError as exc:
                budget.settle_provider_invocation(reservation, usage_completeness="PARTIAL")
                raise ValueError(f"PLANNER_SCHEMA_INVALID: {exc}") from exc

            if attempt < self._max_retries:
                backoff = self._base_backoff_seconds * (2**attempt)
                if deadline.remaining_seconds() <= backoff + 0.05:
                    raise TimeoutError("DEADLINE_EXCEEDED: cannot start retry before deadline")
                time.sleep(backoff)

        raise RuntimeError(f"PROVIDER_EXHAUSTED_RETRIES: {last_err}") from last_err


class IndependentAgentRuntime:
    """Shared bounded investigation loop executing an isolated specialized Agent run."""

    def __init__(
        self,
        *,
        definition: AgentDefinition,
        planner: AgentPlannerAdapter,
        tool_backend: ReadToolBackend,
        prompt_loader: SystemPromptLoader | None = None,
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
        self._context_builder = RoleContextBuilder(
            definition=definition,
            loaded_prompt=self._loaded_prompt,
        )

    @property
    def definition(self) -> AgentDefinition:
        return self._definition

    @property
    def context_builder(self) -> RoleContextBuilder:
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
        """Backend verification of `AgentStopCondition` — never trusts LLM completion claims."""
        sc = self._definition.stop_conditions
        if len(state.authoritative_observations) < sc.min_authoritative_observations:
            return (
                False,
                f"INSUFFICIENT_OBSERVATIONS: need >= {sc.min_authoritative_observations} "
                f"authoritative observations, have {len(state.authoritative_observations)}",
            )
        missing_tools = sc.required_tools_before_complete - state.successful_tool_names()
        if missing_tools:
            return (
                False,
                f"MISSING_REQUIRED_TOOLS: must execute {sorted(missing_tools)} before COMPLETE",
            )
        if sc.require_evidence_refs_for_supported_findings:
            known_set = set(state.known_evidence_refs)
            for finding in decision.findings:
                if finding.verification_status == FindingVerificationStatus.SUPPORTED:
                    if not finding.evidence_refs:
                        return (
                            False,
                            f"UNGROUNDED_FINDING: finding '{finding.finding_id}' marked SUPPORTED "
                            "without evidence_refs",
                        )
                    unknown_refs = [r for r in finding.evidence_refs if r not in known_set]
                    if unknown_refs:
                        return (
                            False,
                            f"UNKNOWN_EVIDENCE_REFS: finding '{finding.finding_id}' cites "
                            f"unobserved refs {unknown_refs}",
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
        deadline = DeadlineController(
            max_wall_time_seconds=self._definition.max_wall_time_seconds,
            parent=parent_deadline,
        )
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
                turn = self._planner.decide_next_step(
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
                    outcomes = tool_exec.execute_batch(decision.tool_calls)
                    for oc in outcomes:
                        if oc.status == "CACHED":
                            dup_suppressed += 1
                        elif oc.status == "DENIED":
                            unauth_attempts += 1
                            state.validation_feedback = oc.error_message
                        elif oc.status == "INVALID_ARGS":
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

            # Final fencing check before finalizing result!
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
        except TimeoutError:
            state.run_status = AgentRunStatus.TIMED_OUT
            outcome = AgentOutcome.TIMED_OUT
            term_reason = AgentTerminationReason.DEADLINE_EXCEEDED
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
            "tool_calls": c.tool_calls,
            "replans": c.replans,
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

        in_flight_uncertain = getattr(self._planner, "in_flight_uncertain_requests", 0)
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
            in_flight_uncertain_requests=int(in_flight_uncertain),
        )

        # Downgrade any ungrounded SUPPORTED findings if run ended early without verification
        safe_findings = []
        known_set = set(state.known_evidence_refs)
        for f in state.findings:
            if f.verification_status == FindingVerificationStatus.SUPPORTED and (
                not f.evidence_refs or any(r not in known_set for r in f.evidence_refs)
            ):
                safe_findings.append(
                    f.model_copy(
                        update={
                            "verification_status": FindingVerificationStatus.INSUFFICIENT_EVIDENCE
                        }
                    )
                )
            else:
                safe_findings.append(f)

        return AgentInvestigationResult(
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
