"""Specialized Finance Agent definition, result builder, handoff logic, and registry hook.

Note on Default Budget Configuration (Prompt 17.2 Section 29):
    The default Finance Agent limits (`max_steps=6`, `max_replans=2`, `max_llm_requests=8`,
    `max_tool_calls=12`, `max_wall_time_seconds=45.0`, `max_cost_usd=0.06`) are PROVISIONAL
    defaults aligned with the current system envelope until full end-to-end benchmarking.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from app.ai_core.agents.definitions import (
    AgentActivationState,
    AgentDefinition,
    AgentRole,
    AgentStopCondition,
    LoadedSystemPrompt,
)
from app.ai_core.agents.finance.context import FinanceContextBuilder
from app.ai_core.agents.finance.evidence import extract_financial_bundle
from app.ai_core.agents.finance.reconciliation import reconcile_financial_state
from app.ai_core.agents.finance.schemas import (
    FinanceInvestigationResult,
    FinancialDiagnosisType,
    VerifiedFinancialFact,
)
from app.ai_core.agents.finance.validators import FinanceEvidenceValidator
from app.ai_core.agents.schemas import AgentHandoffRequest, AgentInvestigationResult
from app.ai_core.agents.state import AgentRunState

if TYPE_CHECKING:
    from app.ai_core.agents.registry import AgentRegistry

FINANCE_ALLOWED_READ_TOOLS: frozenset[str] = frozenset(
    {
        "get_order",
        "get_payment_record",
        "find_payment_candidates",
        "get_refund_history",
        "get_order_events",
        "get_policy",
        "get_incident_experience",
    }
)


def build_finance_agent_definition(
    *,
    model_provider: str | None = None,
    model_name: str | None = None,
    activation_state: AgentActivationState = AgentActivationState.EXPERIMENTAL,
) -> AgentDefinition:
    """Return the immutable Specialized Finance Agent definition (provisional budget)."""
    return AgentDefinition(
        agent_id="finance_agent",
        agent_name="Specialized Finance Investigation Agent",
        role=AgentRole.FINANCE,
        description=(
            "Independent read-only financial investigator for payment verification, "
            "reconciliation, refund exposure, and structured handoffs."
        ),
        system_prompt_path="finance_agent.md",
        prompt_version="2.0.0-specialized",
        model_provider=model_provider,
        model_name=model_name,
        allowed_read_tools=FINANCE_ALLOWED_READ_TOOLS,
        allowed_capability_categories=frozenset(
            {"payment_ledger", "refund_history", "order_state", "policy_lookup", "experience"}
        ),
        max_steps=6,
        max_replans=2,
        max_llm_requests=8,
        max_input_tokens=32_000,
        max_output_tokens=8_000,
        max_total_tokens=40_000,
        max_wall_time_seconds=45.0,
        max_tool_calls=12,
        max_cost_usd=0.06,
        stop_conditions=AgentStopCondition(
            require_evidence_refs_for_supported_findings=True,
            min_authoritative_observations=1,
            required_tools_before_complete=frozenset(),
            allow_early_stop_on_insufficient_evidence=True,
            allow_early_stop_on_missing_capability=True,
        ),
        output_schema="FinanceInvestigationResult",
        activation_state=activation_state,
    )


def _derive_structured_handoffs(
    *,
    state: AgentRunState,
    diag_type: FinancialDiagnosisType,
    entities: dict[str, str],
    evidence_refs: list[str],
    existing_handoffs: list[AgentHandoffRequest],
) -> list[AgentHandoffRequest]:
    """Synthesize structured handoff requests (never executes downstream agents in 17.2)."""
    handoffs = list(existing_handoffs)
    existing_targets = {h.target_agent_id for h in handoffs}

    def _add(target: str, objective: str, priority: str = "MEDIUM") -> None:
        if target in existing_targets:
            return
        handoffs.append(
            AgentHandoffRequest(
                handoff_id=f"HO-FIN-{uuid.uuid4().hex[:6].upper()}",
                source_agent_id="finance_agent",
                target_agent_id=target,
                task_objective=objective,
                related_entities=dict(entities),
                verified_evidence_refs=list(evidence_refs),
                unresolved_hypotheses=[
                    h.statement for h in state.current_hypotheses if h.status == "OPEN"
                ],
                missing_information=list(state.missing_information),
                priority="HIGH" if priority == "HIGH" else "MEDIUM",
                deadline_iso=state.deadline.isoformat(),
                remaining_budget_snapshot=dict(state.budget_consumption),
            )
        )
        existing_targets.add(target)

    if diag_type == FinancialDiagnosisType.PAYMENT_SYNC_MISMATCH:
        _add(
            "operations_agent",
            "Investigate order sync pipeline for confirmed payment not reflected on order.",
            priority="HIGH",
        )
        _add(
            "recovery_agent",
            "Evaluate policy-gated ORDER_SYNC recovery proposal using verified payment evidence.",
            priority="HIGH",
        )
    elif diag_type in (
        FinancialDiagnosisType.DUPLICATE_PAYMENT_SUSPECTED,
        FinancialDiagnosisType.PAYMENT_AMOUNT_MISMATCH,
        FinancialDiagnosisType.PAYMENT_ORDER_LINK_MISMATCH,
        FinancialDiagnosisType.REFUND_UNKNOWN_OUTCOME,
    ):
        _add(
            "risk_agent",
            f"Assess financial risk and policy constraints for {diag_type.value}.",
            priority="HIGH",
        )
    elif diag_type in (
        FinancialDiagnosisType.AMBIGUOUS_PAYMENT,
        FinancialDiagnosisType.INSUFFICIENT_FINANCIAL_EVIDENCE,
    ):
        _add(
            "support_agent",
            f"Request disambiguating transaction identifiers from customer for {diag_type.value}.",
            priority="MEDIUM",
        )
    elif diag_type == FinancialDiagnosisType.LATE_PAYMENT_AFTER_CANCELLATION:
        _add(
            "recovery_agent",
            "Evaluate policy-gated refund vs manual review for late payment on cancelled order.",
            priority="HIGH",
        )

    return handoffs


def build_finance_result(
    base_result: AgentInvestigationResult,
    state: AgentRunState,
    definition: AgentDefinition,
) -> FinanceInvestigationResult:
    """Build specialized `FinanceInvestigationResult` grounded in deterministic reconciliation."""
    bundle = extract_financial_bundle(state)
    rec = reconcile_financial_state(state, bundle)

    facts: list[VerifiedFinancialFact] = []
    for o in bundle.orders.values():
        facts.append(
            VerifiedFinancialFact(
                fact_type="ORDER",
                entity_id=o.order_id,
                status=o.status,
                amount_minor=o.amount_minor,
                currency=o.currency,
                source=o.source,
                evidence_id=o.evidence_id,
                data_version=o.version,
            )
        )
    for p in bundle.payments.values():
        facts.append(
            VerifiedFinancialFact(
                fact_type="PAYMENT",
                entity_id=p.payment_id,
                status=p.status,
                amount_minor=p.amount_minor,
                currency=p.currency,
                source=p.source,
                evidence_id=p.evidence_id,
            )
        )
    for r in bundle.refunds.values():
        facts.append(
            VerifiedFinancialFact(
                fact_type="REFUND",
                entity_id=r.refund_id,
                status=r.status,
                amount_minor=r.amount_minor,
                currency=r.currency,
                source=r.source,
                evidence_id=r.evidence_id,
            )
        )

    handoffs = _derive_structured_handoffs(
        state=state,
        diag_type=rec.diagnosis.diagnosis_type,
        entities=rec.diagnosis.affected_entity_ids,
        evidence_refs=base_result.supporting_evidence_refs,
        existing_handoffs=base_result.requested_handoffs,
    )

    return FinanceInvestigationResult(
        **base_result.model_dump(exclude={"requested_handoffs"}),
        requested_handoffs=handoffs,
        financial_diagnosis=rec.diagnosis,
        affected_orders=sorted(bundle.orders.keys()),
        affected_payments=sorted(bundle.payments.keys()),
        affected_refunds=sorted(bundle.refunds.keys()),
        verified_financial_facts=facts,
        reconciliation=rec.summary,
        unknown_financial_states=rec.unknown_financial_states,
        policy_considerations=list(bundle.policy_refs),
        financial_risk_indicators=rec.risk_indicators,
    )


def _finance_context_factory(
    definition: AgentDefinition, loaded_prompt: LoadedSystemPrompt
) -> FinanceContextBuilder:
    return FinanceContextBuilder(definition=definition, loaded_prompt=loaded_prompt)


def register_finance_agent(
    registry: AgentRegistry,
    *,
    definition: AgentDefinition | None = None,
) -> AgentDefinition:
    """Register Specialized Finance Agent schema, definition, context, validator & builder."""
    defn = definition or build_finance_agent_definition()
    registry.register_output_schema("FinanceInvestigationResult", FinanceInvestigationResult)
    registry.register(defn, validate_prompt=True)
    registry.register_domain_hooks(
        defn.agent_id,
        context_builder_factory=_finance_context_factory,
        evidence_validator=FinanceEvidenceValidator(),
        result_builder=build_finance_result,
    )
    return defn
