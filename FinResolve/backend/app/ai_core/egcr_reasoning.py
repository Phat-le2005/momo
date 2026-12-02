"""Bounded diagnostic contributions within the AC-01 task lifecycle."""

from __future__ import annotations

import json
from dataclasses import dataclass
from itertools import combinations
from typing import Any

from app.ai_core.adaptive_obligations import Capability, Evaluation, select_frontier
from app.ai_core.adaptive_tasks import CooperativeRead
from app.ai_core.agents.budget import BudgetLimits, BudgetNode
from app.ai_core.agents.definitions import AgentActivationState, AgentDefinition, AgentRole
from app.ai_core.agents.finance.evidence import (
    ExtractedFinancialBundle,
    ExtractedOrderFact,
    ExtractedPaymentFact,
)
from app.ai_core.agents.finance.reconciliation import reconcile_financial_state
from app.ai_core.agents.finance.schemas import FinancialReconciliationSummary
from app.ai_core.agents.registry import build_default_agent_registry
from app.ai_core.agents.runtime import ModelAgentPlannerAdapter, reason_once
from app.ai_core.agents.schemas import AgentStepActionKind, AgentStepDecision
from app.ai_core.agents.state import AgentRunState
from app.ai_core.commerce_investigation import (
    CommerceOrder,
    CommercePayment,
    CommerceRefundExposure,
)
from app.ai_core.egcr_knowledge import (
    DeliveryProjection,
    Knowledge,
    Observation,
    OrderProjection,
    PaymentProjection,
    RefundProjection,
)
from app.ai_core.gemini_gateway import GEMINI_TASK, ManagedGeminiAdapter
from app.ai_core.gemini_provider import generation_payload
from app.ai_core.gemini_types import GeminiTask, task_profile
from app.ai_core.model_adapter import get_model_adapter
from app.ai_core.shadow_safety import ShadowAccess, ShadowRead, ShadowRole, permits_shadow_read
from app.ai_core.shared_reads import digest
from app.core.config import ModelMode, get_settings

_VERSION = "1.0.0-egcr"
_OBJECTIVES = frozenset({"PAYMENT_SYNC", "PAYMENT_DELIVERY", "REFUND_REVIEW"})
_PREDICTIONS = {
    "CALLBACK_RECORDED": frozenset({"RECEIVED"}),
    "CALLBACK_NOT_RECORDED": frozenset({"ABSENT_IN_COVERED_HISTORY"}),
}
_DELIVERY_FINDINGS = {
    "RECEIVED": "CALLBACK_RECEIVED",
    "ABSENT_IN_COVERED_HISTORY": "CALLBACK_ABSENT_IN_COVERED_HISTORY",
}
_CATALOG = {
    "INSPECT_REFUND_EXPOSURE": Capability(
        "exposure_check",
        "refund_exposure",
        CooperativeRead(name="exposure_check", role=ShadowRole.RISK, tool=ShadowRead.REFUNDS),
    ),
    "INSPECT_DELIVERY_HISTORY": Capability(
        "history_check",
        "callback_history",
        CooperativeRead(name="history_check", role="operations_agent", tool=ShadowRead.OPERATIONS),
    ),
    "INTERPRET_DELIVERY": Capability(
        "interpret_delivery",
        "callback_interpretation",
        CooperativeRead(
            name="interpret_delivery",
            role="operations_agent",
            kind="REASON",
            tool=ShadowRead.OPERATIONS,
            alternative=ShadowRead.ORDER,
        ),
    ),
    "CHECK_FINANCIAL_CONFLICT": Capability(
        "critique_amount",
        "payment_consistency",
        CooperativeRead(
            name="critique_amount",
            role="critic_agent",
            kind="REASON",
            tool=ShadowRead.PAYMENT,
            alternative=ShadowRead.ORDER,
        ),
    ),
}


def diagnostic_capability(code: str) -> Capability:
    return _CATALOG[code]


def discover_authorized_capabilities(
    knowledge: Knowledge,
    seen_nodes: frozenset[str] | set[str],
) -> dict[str, CooperativeRead]:
    """Dynamically discover unexplored, authorized, relevant read capabilities.

    Uses the existing EGCR `_CATALOG`, `build_default_agent_registry()`, and
    `permits_shadow_read()` without hardcoding a fixed 2-tool list or leaking
    benchmark metadata.
    """
    registry = build_default_agent_registry()
    active_agents = {
        defn.agent_id
        for defn in registry.list_definitions()
        if defn.activation_state != AgentActivationState.DISABLED
    }
    discovered: dict[str, CooperativeRead] = {}
    for code, cap in _CATALOG.items():
        node = cap.task
        if node.kind != "READ":
            continue
        if node.name in seen_nodes or node.tool in knowledge.facts:
            continue
        role_val = node.role.value if isinstance(node.role, ShadowRole) else str(node.role)
        if active_agents and role_val not in active_agents and role_val != ShadowRole.LEAD.value:
            continue
        try:
            shadow_role = ShadowRole(role_val)
            shadow_tool = ShadowRead(node.tool)
        except ValueError:
            continue
        if not permits_shadow_read(shadow_role, shadow_tool):
            continue
        discovered[code] = node
    return discovered


def diagnostic_target(code: str) -> str:
    return "payment" if code in {"CHECK_FINANCIAL_CONFLICT", "INSPECT_REFUND_EXPOSURE"} else "order"


def resolve_generalized_hypotheses(
    hypotheses: list[dict[str, Any]],
    knowledge: Knowledge,
    executed_handoffs: set[str],
) -> list[dict[str, Any]]:
    """Deterministically verify each hypothesis strictly against its own relevant evidence.

    Rules (Prompt 22.2 Phase 3):
    - Never verify a delivery hypothesis with refund evidence, or vice versa.
    - Reject observations whose order_id/payment_id scope does not match known targets.
    - Zero refund records NEVER confirm a general conflict hypothesis -> INCONCLUSIVE.
    - Multiple hypotheses in the same investigation are evaluated independently.
    - Gemini can never self-promote a hypothesis to SUPPORTED.
    """
    known_order_ids = {
        o.value.order_id
        for o in knowledge.observations
        if isinstance(o.value, (OrderProjection, CommerceOrder))
    }
    known_payment_ids = {
        o.value.payment_id
        for o in knowledge.observations
        if isinstance(o.value, (PaymentProjection, CommercePayment))
    }

    def _in_scope_refund(obs: Observation) -> bool:
        val = obs.value
        if isinstance(val, RefundProjection):
            if known_order_ids and val.order_id not in known_order_ids:
                return False
            if known_payment_ids and val.payment_id not in known_payment_ids:
                return False
            return True
        return isinstance(val, CommerceRefundExposure)

    def _in_scope_ops(obs: Observation) -> bool:
        val = obs.value
        if isinstance(val, DeliveryProjection):
            if known_order_ids and val.order_id not in known_order_ids:
                return False
            return True
        return False

    refund_obs = [
        o for o in knowledge.observations if o.tool == ShadowRead.REFUNDS and _in_scope_refund(o)
    ]
    ops_obs = [
        o for o in knowledge.observations if o.tool == ShadowRead.OPERATIONS and _in_scope_ops(o)
    ]
    delivery_outcome = "UNKNOWN"
    for obs in ops_obs:
        if isinstance(obs.value, DeliveryProjection):
            if any(
                str(ev.event_type) in {"WEBHOOK_RECEIVED", "CALLBACK_RECEIVED"}
                for ev in obs.value.timeline
            ):
                delivery_outcome = "RECEIVED"
            elif obs.value.coverage == "COMPLETE":
                delivery_outcome = "ABSENT_IN_COVERED_HISTORY"
            break

    resolved: list[dict[str, Any]] = []
    for raw in hypotheses:
        h = dict(raw)
        tests = [str(t) for t in (h.get("candidate_tests") or [])]
        desc_low = str(h.get("description") or "").lower()
        sup = list(h.get("supporting_evidence_refs") or [])
        con = list(h.get("contradicting_evidence_refs") or [])
        ver_refs: list[str] = []
        status = "PROPOSED"
        required_cap: str | None = tests[0] if tests else None
        ver_tool: str | None = h.get("verification_tool") or required_cap
        ver_cond = str(h.get("verification_condition") or "Verify against bound diagnostic read")
        ver_result = "PENDING_DIAGNOSTIC_TOOL"
        actual_obs_summary = "NONE"

        if required_cap == "INSPECT_REFUND_EXPOSURE":
            ver_tool = "get_refund_history"
            if refund_obs:
                ver_refs = sorted({o.ref for o in refund_obs})
                ref_val = refund_obs[0].value
                if isinstance(ref_val, RefundProjection):
                    refund_count = ref_val.refund_count
                    coverage_complete = ref_val.coverage == "COMPLETE"
                elif isinstance(ref_val, CommerceRefundExposure):
                    refund_count = (
                        1
                        if (
                            ref_val.completed_minor > 0
                            or ref_val.pending_minor > 0
                            or ref_val.unknown_minor > 0
                        )
                        else 0
                    )
                    coverage_complete = True
                else:
                    refund_count = 0
                    coverage_complete = False
                cov_lbl = "COMPLETE" if coverage_complete else "INCOMPLETE"
                actual_obs_summary = f"refund_count={refund_count},coverage={cov_lbl}"
                expects_refund = any(
                    k in desc_low
                    for k in (
                        "partial refund",
                        "refund exists",
                        "prior refund",
                        "already refunded",
                        "refund exposure",
                    )
                )
                expects_no_refund = any(
                    k in desc_low
                    for k in ("no refund", "zero refund", "not refunded", "without refund")
                )
                if refund_count > 0:
                    if expects_no_refund:
                        status = "CONTRADICTED"
                        con = sorted(set(con) | set(ver_refs))
                        ver_result = f"CONTRADICTED_REFUND_RECORDS_FOUND(count={refund_count})"
                    elif expects_refund:
                        status = "SUPPORTED"
                        sup = sorted(set(sup) | set(ver_refs))
                        ver_result = f"SUPPORTED_REFUND_RECORDS_FOUND(count={refund_count})"
                    else:
                        status = "INCONCLUSIVE"
                        ver_result = (
                            f"INCONCLUSIVE_REFUND_RECORDS_UNBOUND_PREDICATE(count={refund_count})"
                        )
                elif coverage_complete:
                    if expects_refund:
                        status = "CONTRADICTED"
                        con = sorted(set(con) | set(ver_refs))
                        ver_result = "CONTRADICTED_NO_PRIOR_REFUNDS_IN_LEDGER"
                    elif expects_no_refund:
                        status = "SUPPORTED"
                        sup = sorted(set(sup) | set(ver_refs))
                        ver_result = "SUPPORTED_ZERO_REFUNDS_CONFIRMED"
                    else:
                        status = "INCONCLUSIVE"
                        ver_result = "INCONCLUSIVE_ZERO_REFUND_DOES_NOT_EXPLAIN_CONFLICT"
                else:
                    status = "INCONCLUSIVE"
                    ver_result = "INCONCLUSIVE_REFUND_COVERAGE_INCOMPLETE"
            elif "exposure_check" in executed_handoffs:
                status = "INCONCLUSIVE"
                ver_result = "INCONCLUSIVE_NO_IN_SCOPE_REFUND_EVIDENCE"
        elif required_cap == "INSPECT_DELIVERY_HISTORY":
            ver_tool = "get_order_events"
            if ops_obs:
                ver_refs = sorted({o.ref for o in ops_obs})
                actual_obs_summary = f"delivery_outcome={delivery_outcome}"
                expects_absent = any(
                    k in desc_low
                    for k in ("missing", "absent", "dropped", "not received", "unprocessed")
                )
                expects_received = any(
                    k in desc_low for k in ("callback received", "webhook received", "delivered")
                )
                if delivery_outcome == "RECEIVED":
                    if expects_absent:
                        status = "CONTRADICTED"
                        con = sorted(set(con) | set(ver_refs))
                        ver_result = "CONTRADICTED_CALLBACK_RECEIVED_IN_EVENTS"
                    elif expects_received:
                        status = "SUPPORTED"
                        sup = sorted(set(sup) | set(ver_refs))
                        ver_result = "SUPPORTED_CALLBACK_RECEIVED_IN_EVENTS"
                    else:
                        status = "INCONCLUSIVE"
                        ver_result = "INCONCLUSIVE_CALLBACK_RECEIVED_UNBOUND_PREDICATE"
                elif delivery_outcome == "ABSENT_IN_COVERED_HISTORY":
                    if expects_absent:
                        status = "SUPPORTED"
                        sup = sorted(set(sup) | set(ver_refs))
                        ver_result = "SUPPORTED_CALLBACK_ABSENT_IN_COVERED_HISTORY"
                    elif expects_received:
                        status = "CONTRADICTED"
                        con = sorted(set(con) | set(ver_refs))
                        ver_result = "CONTRADICTED_CALLBACK_ABSENT_IN_COVERED_HISTORY"
                    else:
                        status = "INCONCLUSIVE"
                        ver_result = "INCONCLUSIVE_CALLBACK_ABSENT_UNBOUND_PREDICATE"
                else:
                    status = "INCONCLUSIVE"
                    ver_result = f"INCONCLUSIVE_DELIVERY_OUTCOME_{delivery_outcome}"
            elif "history_check" in executed_handoffs:
                status = "INCONCLUSIVE"
                ver_result = "INCONCLUSIVE_NO_IN_SCOPE_DELIVERY_EVIDENCE"
        elif executed_handoffs:
            status = "INCONCLUSIVE"
            ver_result = "INCONCLUSIVE_NO_BOUND_CAPABILITY"

        h.update(
            {
                "status": status,
                "required_capability": required_cap,
                "supporting_evidence_refs": sup,
                "contradicting_evidence_refs": con,
                "verification_tool": ver_tool,
                "verification_condition": ver_cond,
                "actual_observation": actual_obs_summary,
                "verification_result": ver_result,
                "verification_evidence_refs": ver_refs,
                "verified": status in {"SUPPORTED", "CONTRADICTED"},
            }
        )
        resolved.append(h)
    return resolved


def hypothesis_state(code: str, observed: str) -> str:
    expected = _PREDICTIONS.get(code)
    if observed == "UNKNOWN" or not expected:
        return "OPEN"
    return "SUPPORTED" if observed in expected else "REFUTED"


def delivery_finding(observed: str) -> str | None:
    return _DELIVERY_FINDINGS.get(observed)


def uses_egcr(objective: str, payment_id: object) -> bool:
    return (
        get_settings().agent_egcr_enabled
        and objective in _OBJECTIVES
        and isinstance(payment_id, str)
    )


def _reconciliation(knowledge: Knowledge) -> FinancialReconciliationSummary | None:
    if knowledge.conflicts.keys() & {ShadowRead.ORDER, ShadowRead.PAYMENT}:
        return None
    order = next((item for item in knowledge.observations if item.tool == ShadowRead.ORDER), None)
    payment = next(
        (item for item in knowledge.observations if item.tool == ShadowRead.PAYMENT), None
    )
    if (
        order
        and payment
        and isinstance(order.value, CommerceOrder)
        and isinstance(payment.value, CommercePayment)
    ):
        commerce_order, commerce_payment = order.value, payment.value
        refund = next(
            (item for item in knowledge.observations if item.tool == ShadowRead.REFUNDS), None
        )
        exposure = (
            refund.value if refund and isinstance(refund.value, CommerceRefundExposure) else None
        )
        linked, amount_matches = (
            commerce_payment.order_id == commerce_order.order_id,
            commerce_payment.amount_vnd == commerce_order.amount,
        )
        return FinancialReconciliationSummary(
            currency=commerce_order.currency,
            order_amount_minor=commerce_order.amount,
            confirmed_paid_amount_minor=commerce_payment.amount_vnd
            if commerce_payment.confirmed
            else None,
            completed_refund_amount_minor=exposure.completed_minor if exposure else None,
            pending_refund_amount_minor=exposure.pending_minor if exposure else None,
            unknown_refund_amount_minor=exposure.unknown_minor if exposure else None,
            payment_order_linked=linked,
            merchant_consistent=True,
            currency_consistent=True,
            amount_consistent=amount_matches,
            completeness_status="COMPLETE" if exposure else "PARTIAL",
            evidence_references=[order.ref, payment.ref] + ([refund.ref] if refund else []),
            contradictions=[] if linked and amount_matches else ["COMMERCE_PAYMENT_ORDER_MISMATCH"],
        )
    if (
        order is None
        or payment is None
        or not isinstance(order.value, OrderProjection)
        or not isinstance(payment.value, PaymentProjection)
    ):
        return None
    o, p = order.value, payment.value
    bundle = ExtractedFinancialBundle(
        orders={
            o.order_id: ExtractedOrderFact(
                o.order_id,
                o.status,
                o.payment_status,
                o.grand_total,
                o.currency,
                None,
                o.version,
                order.ref,
                order.record.source,
            )
        },
        payments={
            p.payment_id: ExtractedPaymentFact(
                p.payment_id,
                p.order_id,
                p.status,
                p.amount,
                p.currency,
                None,
                None,
                p.verified_at.isoformat() if p.verified_at else None,
                payment.ref,
                payment.record.source,
                p.authoritative_success,
            )
        },
        has_order_observation=True,
        has_payment_observation=True,
        evidence_ids=[order.ref, payment.ref],
    )
    state = AgentRunState(
        "finance_agent",
        "",
        "MERCHANT_MOCK_01",
        1,
        "EGCR reconciliation",
        target_entities={"order_id": o.order_id, "payment_id": p.payment_id},
    )
    return reconcile_financial_state(state, bundle).summary


def _outcome(knowledge: Knowledge) -> str:
    fact = knowledge.facts.get(ShadowRead.OPERATIONS)
    if fact is None or fact.data.get("coverage") != "COMPLETE":
        return "UNKNOWN"
    return "RECEIVED" if fact.data.get("webhook") else "ABSENT_IN_COVERED_HISTORY"


def discrimination(codes: set[str]) -> int:
    """Count only registered, disjoint pairs for the covered-history test."""
    return sum(
        1
        for a, b in combinations(sorted(codes & _PREDICTIONS.keys()), 2)
        if _PREDICTIONS[a].isdisjoint(_PREDICTIONS[b])
    )


@dataclass(frozen=True)
class RolePacket:
    role: ShadowRole
    allowed: frozenset[str]
    facts: dict[str, Observation]
    snapshot: str
    wire: str


def _offers(
    role: ShadowRole, objective: str, knowledge: Knowledge, mismatch: bool
) -> frozenset[str]:
    if objective != "PAYMENT_DELIVERY":
        return frozenset()
    if role == ShadowRole.LEAD:
        delivery = (
            "INSPECT_DELIVERY_HISTORY"
            if ShadowRead.OPERATIONS not in knowledge.facts
            else "INTERPRET_DELIVERY"
        )
        return frozenset({delivery, "CHECK_FINANCIAL_CONFLICT"} if mismatch else {delivery})
    if role == ShadowRole.OPERATIONS and mismatch:
        return frozenset({"CHECK_FINANCIAL_CONFLICT"})
    return frozenset()


def compile_packet(
    role: ShadowRole,
    objective: str,
    question: str,
    knowledge: Knowledge,
    state: dict[str, Any],
    obligations: list[dict[str, Any]],
    material: str,
    grants: frozenset[str],
    *,
    residual_choices: frozenset[str] | None = None,
) -> RolePacket:
    visible = [
        item
        for item in knowledge.observations
        if item.tool in grants and permits_shadow_read(role, item.tool)
    ]
    if len(visible) > 8:
        raise PermissionError("CONTEXT_PACKET_OVERFLOW")
    aliases = {f"f{i}": item for i, item in enumerate(visible, 1)}
    reverse = {item.ref: alias for alias, item in aliases.items()}
    finance = _reconciliation(knowledge)
    mismatch = bool(
        finance and (finance.amount_consistent is False or finance.currency_consistent is False)
    )
    allowed = (
        _offers(role, objective, knowledge, mismatch)
        if residual_choices is None
        else residual_choices
    )
    facts = []
    for alias, observation in aliases.items():
        values = observation.value.model_dump(mode="json", exclude={"order_id", "payment_id"})
        if isinstance(observation.value, DeliveryProjection):
            values["timeline"] = [
                event.model_dump(mode="json", exclude={"id"})
                for event in observation.value.timeline
            ]
        facts.append(
            {
                "ref": alias,
                "tool": observation.tool,
                "source": observation.record.source,
                "value": values,
                "observed_at": observation.record.observed_at.isoformat(),
            }
        )
    projection = {
        "schema_version": 1,
        "role": role,
        "objective": objective,
        "question": question,
        "obligations": [
            {key: item[key] for key in ("predicate", "state", "required_for", "blocking")}
            for item in obligations
        ],
        "facts": facts,
        "conflicts": [
            [reverse[ref] for ref in refs if ref in reverse]
            for refs in knowledge.conflicts.values()
        ],
        "hypotheses": {code: item["state"] for code, item in state.get("hypotheses", {}).items()},
        "findings": [
            code
            for code, finding in state.get("findings", {}).items()
            if set(finding["refs"]) <= reverse.keys()
        ],
        "offers": [
            {
                "capability": item,
                "target": diagnostic_target(item),
            }
            for item in sorted(allowed)
        ],
        "delivery_outcomes": {code: sorted(values) for code, values in _PREDICTIONS.items()}
        if "INSPECT_DELIVERY_HISTORY" in allowed
        else {},
        "finance": {
            "linked": finance.payment_order_linked,
            "amount_equal": finance.amount_consistent,
            "currency_equal": finance.currency_consistent,
        }
        if finance and role in {ShadowRole.FINANCE, ShadowRole.CRITIC, ShadowRole.LEAD}
        else None,
        "authority": "ONE_READ_ONLY_QUANTUM",
        **({"contribution": "SELECT_ONE_DIAGNOSTIC_TEST"} if residual_choices else {}),
    }
    wire = json.dumps(projection, sort_keys=True, separators=(",", ":"))
    if len(wire.encode("utf-8")) > 4600:
        raise PermissionError("CONTEXT_PACKET_OVERFLOW")
    pinned = digest((material, state.get("revision"), wire, list(reverse)))
    return RolePacket(role, allowed, aliases, pinned, wire)


def reason(access: ShadowAccess, packet: RolePacket) -> AgentStepDecision:
    settings = get_settings()
    if not (
        settings.agent_egcr_enabled
        and settings.gemini_gateway_enabled
        and (settings.agent_specialist_b1_enabled or settings.agent_generalized_reasoning_enabled)
        and settings.model_mode == ModelMode.LLM_API
    ):
        raise PermissionError("EGCR_MANAGED_REASONING_UNAVAILABLE")
    adapter = get_model_adapter()
    if not isinstance(adapter, ManagedGeminiAdapter):
        raise PermissionError("EGCR_MANAGED_GATEWAY_REQUIRED")
    registry = build_default_agent_registry()
    role = packet.role
    agent_id = "lead_egcr" if role == ShadowRole.LEAD else role.value
    path = role.value.removesuffix("_agent") + "_egcr.md"
    if role == ShadowRole.LEAD:
        registry.register(
            AgentDefinition(
                agent_id=agent_id,
                agent_name="EGCR Lead",
                role=AgentRole.LEAD,
                description="Grounded diagnostic triage with read-only authority.",
                system_prompt_path=path,
                prompt_version=_VERSION,
                max_llm_requests=1,
                allowed_read_tools=frozenset({ShadowRead.ORDER, ShadowRead.PAYMENT}),
                activation_state=AgentActivationState.ENABLED,
            ),
            validate_prompt=True,
        )
    else:
        original = registry.resolve(agent_id)
        # Replace only the private role definition in this one-step registry.
        from app.ai_core.agents.registry import AgentRegistry

        registry = AgentRegistry()
        definition = original.model_copy(
            update={
                "system_prompt_path": path,
                "prompt_version": _VERSION,
                "activation_state": AgentActivationState.ENABLED,
            }
        )
        registry.register(definition, validate_prompt=True)
    definition = registry.resolve(agent_id)
    prompt = registry.load_prompt(agent_id).body
    profile = {
        ShadowRole.LEAD: GeminiTask.PLANNER,
        ShadowRole.CRITIC: GeminiTask.ROLE_SYNTHESIS,
    }.get(role, GeminiTask.ROLE_SELECTION)
    # G1 independently bounds and reserves the exact selected provider payload.
    envelope = generation_payload("gemini-mock", prompt, packet.wire, task_profile(profile, 1))
    if len(json.dumps(envelope, ensure_ascii=True).encode("utf-8")) > 8500:
        raise PermissionError("CONTEXT_PACKET_OVERFLOW")
    state = registry.create_isolated_state(
        agent_id,
        session_id=access.scope.session_id,
        merchant_id="MERCHANT_MOCK_01",
        case_id=access.scope.case_id,
        incident_id=access.scope.incident_id,
        world_epoch=access.scope.world_epoch,
        assigned_objective="Scoped diagnostic inference",
        fencing_checker=access._fence,
    )
    state.agent_run_id = access.scope.run_id
    token = GEMINI_TASK.set((profile, 1))
    try:
        turn = reason_once(
            ModelAgentPlannerAdapter(adapter, max_retries_override=0, allow_fallback=False),
            system_prompt=prompt,
            user_message=packet.wire,
            state=state,
            definition=definition,
            budget=BudgetNode(scope_name="adaptive-task", limits=BudgetLimits(max_llm_requests=1)),
            deadline=access.deadline,
        )
    finally:
        GEMINI_TASK.reset(token)
    return turn.decision


def validate_delta(
    decision: AgentStepDecision,
    packet: RolePacket,
    knowledge: Knowledge,
) -> dict[str, Any]:
    output = decision.egcr_delta
    handoff = decision.action_kind == AgentStepActionKind.REQUEST_HANDOFF
    is_generalized = bool(
        getattr(packet, "obligation", "").startswith("generalized_reason_r")
        or (output is not None and getattr(output, "generalized_hypotheses", None))
    )
    allowed_meta_fields = (
        {"action_kind", "egcr_delta", "reasoning_summary", "confidence", "notes", "next_focus"}
        if is_generalized
        else {"action_kind", "egcr_delta"}
    )
    if (
        output is None
        or handoff != bool(output.requests)
        or decision.action_kind
        not in {
            AgentStepActionKind.REQUEST_HANDOFF,
            AgentStepActionKind.COMPLETE,
            AgentStepActionKind.STOP,
        }
        or decision.model_fields_set - allowed_meta_fields
        or bool(output.requests) != (output.stop_reason == "NEEDS_EVIDENCE")
    ):
        raise ValueError("EGCR_INVALID_ACTION")

    def resolve(refs: list[str], tools: set[ShadowRead]) -> list[str]:
        cited = [packet.facts.get(ref) for ref in refs]
        if any(fact is None for fact in cited) or not cited:
            raise ValueError("EGCR_NON_ENTAILING_OR_FOREIGN_REF")
        if not is_generalized and {fact.tool for fact in cited if fact is not None} != tools:
            raise ValueError("EGCR_NON_ENTAILING_OR_FOREIGN_REF")
        return sorted({fact.ref for fact in cited if fact is not None})

    hypotheses = {}
    for item in output.hypotheses:
        if packet.role != ShadowRole.LEAD:
            raise ValueError("EGCR_HYPOTHESIS_NOT_GRANTED")
        hypotheses[item.code] = resolve(item.refs, {ShadowRead.ORDER, ShadowRead.PAYMENT})

    findings = {}
    for finding in output.findings:
        if (
            packet.role == ShadowRole.OPERATIONS
            and _DELIVERY_FINDINGS.get(_outcome(knowledge)) == finding.code
        ):
            refs = resolve(finding.refs, {ShadowRead.OPERATIONS})
        elif (
            packet.role in {ShadowRole.FINANCE, ShadowRole.CRITIC}
            and finding.code == "AMOUNT_OR_CURRENCY_CONFLICT"
        ):
            refs = resolve(finding.refs, {ShadowRead.ORDER, ShadowRead.PAYMENT})
            finance = _reconciliation(
                Knowledge(tuple(fact for fact in packet.facts.values() if fact.ref in refs))
            )
            if not finance or (
                finance.amount_consistent is not False and finance.currency_consistent is not False
            ):
                raise ValueError("EGCR_FINDING_NOT_ENTAILED")
        else:
            raise ValueError("EGCR_FINDING_NOT_ENTAILED")
        findings[finding.code] = refs

    forbidden_injection_tokens = (
        "ORDER_SYNC",
        "REFUND_EXECUTE",
        "APPROVE_ACTION",
        "BYPASS_POLICY",
    )
    generalized_hypotheses: list[dict[str, Any]] = []
    for gh in getattr(output, "generalized_hypotheses", ()) or ():
        if packet.role != ShadowRole.LEAD:
            raise ValueError("EGCR_HYPOTHESIS_NOT_GRANTED")
        desc_upper = gh.description.upper()
        if any(tok in desc_upper for tok in forbidden_injection_tokens):
            raise ValueError("EGCR_PROMPT_INJECTION_BLOCKED")
        sup_refs = [packet.facts.get(ref) for ref in gh.supporting_evidence_refs]
        if not sup_refs or any(fact is None for fact in sup_refs):
            raise ValueError("EGCR_NON_ENTAILING_OR_FOREIGN_REF")
        con_refs = [packet.facts.get(ref) for ref in gh.contradicting_evidence_refs]
        if any(fact is None for fact in con_refs):
            raise ValueError("EGCR_NON_ENTAILING_OR_FOREIGN_REF")
        for ct in gh.candidate_tests:
            if ct not in packet.allowed:
                raise ValueError("EGCR_CAPABILITY_NOT_GRANTED")
        generalized_hypotheses.append(
            {
                "description": gh.description,
                "status": "PROPOSED",
                "supporting_evidence_refs": sorted({f.ref for f in sup_refs if f is not None}),
                "contradicting_evidence_refs": sorted({f.ref for f in con_refs if f is not None}),
                "missing_facts": list(gh.missing_facts),
                "candidate_tests": list(gh.candidate_tests),
                "verification_tool": (gh.candidate_tests[0] if gh.candidate_tests else None),
                "verification_condition": (
                    gh.missing_facts[0] if gh.missing_facts else "Verify against diagnostic read"
                ),
                "verification_result": "PENDING_DIAGNOSTIC_TOOL",
                "verification_evidence_refs": [],
                "verified": False,
            }
        )

    requests = {}
    for request in output.requests:
        if request.capability not in packet.allowed or request.target != diagnostic_target(
            request.capability
        ):
            raise ValueError("EGCR_CAPABILITY_NOT_GRANTED")
        tools = (
            {ShadowRead.OPERATIONS}
            if packet.role == ShadowRole.OPERATIONS
            else {ShadowRead.ORDER, ShadowRead.PAYMENT}
        )
        requests[request.capability] = resolve(request.refs, tools)
    return {
        "outcome": output.stop_reason,
        "hypotheses": hypotheses,
        "generalized_hypotheses": generalized_hypotheses,
        "findings": findings,
        "requests": requests,
        "investigation_objective": getattr(output, "investigation_objective", None),
        "reason_to_continue": getattr(output, "reason_to_continue", None),
        "stop_condition": getattr(output, "stop_condition", None),
        "prompt_version": _VERSION,
        "snapshot": packet.snapshot,
        "reused_refs": len(packet.facts),
    }


def update_state(
    knowledge: Knowledge, children: dict[str, Any], previous: dict[str, Any]
) -> dict[str, Any]:
    observed = _outcome(knowledge)
    hypotheses, findings, requests = {}, {}, {}
    refs = {item.ref for item in knowledge.observations}
    for task in children.values():
        delta = (task.adaptive_receipt or {}).get("egcr_delta") or {}
        for code, support in delta.get("hypotheses", {}).items():
            if not set(support) <= refs:
                continue
            state = hypothesis_state(code, observed)
            hypotheses[code] = {
                "state": state,
                "refs": support,
                "author": task.role,
                "assessment_refs": [
                    item.ref
                    for item in knowledge.observations
                    if item.tool == ShadowRead.OPERATIONS
                ],
            }
        for code, support in delta.get("findings", {}).items():
            if set(support) <= refs and not knowledge.conflicts:
                findings[code] = {
                    "refs": support,
                    "author": task.role,
                    "verification": "RULE_VALIDATED",
                }
        for code, support in delta.get("requests", {}).items():
            if set(support) <= refs:
                requests[code] = {"refs": support, "author": task.role}
    finance = _reconciliation(knowledge)
    summary = (
        {
            "amount_equal": finance.amount_consistent,
            "currency_equal": finance.currency_consistent,
            "linked": finance.payment_order_linked,
        }
        if finance
        else None
    )
    semantic = digest(
        (
            sorted({item.semantic_digest for item in knowledge.observations}),
            sorted((k, v["state"]) for k, v in hypotheses.items()),
            sorted(findings),
            sorted(requests),
        )
    )
    changed = previous.get("digest") != semantic
    return {
        "schema": 1,
        "revision": int(previous.get("revision", 0)) + changed,
        "digest": semantic,
        "facts": [
            {
                "ref": item.ref,
                "tool": item.tool,
                "task": item.task_id,
                "semantic": item.semantic_digest,
            }
            for item in knowledge.observations
        ],
        "hypotheses": hypotheses,
        "findings": findings,
        "requests": requests,
        "comparable_conflicts": knowledge.conflicts,
        "finance": summary,
        "delivery_outcome": observed,
        "processing": "UNKNOWN",
        "discriminated_pairs": discrimination(set(hypotheses)),
    }


def egcr_frontier(
    objective: str,
    assessment: Evaluation,
    caps: tuple[Capability, ...],
    children: dict[str, Any],
    knowledge: Knowledge,
    state: dict[str, Any],
    *,
    reasoning: bool,
) -> tuple[CooperativeRead, ...]:
    mandatory = select_frontier(assessment, caps, set(children), reasoning=False)
    if mandatory or assessment.action_ready or assessment.disposition == "NO_ACTION":
        return mandatory
    if objective == "REFUND_REVIEW" or not reasoning:
        return ()
    requests = state["requests"]
    outcome = state["delivery_outcome"]
    financial = state.get("finance") or {}
    mismatch = financial.get("amount_equal") is False or financial.get("currency_equal") is False
    seen = set(children)
    feasible: dict[str, int] = {}
    if objective == "PAYMENT_DELIVERY":
        if "INSPECT_DELIVERY_HISTORY" in requests and not {"delivery", "history_check"} & seen:
            feasible["INSPECT_DELIVERY_HISTORY"] = discrimination(
                {code for code, item in state["hypotheses"].items() if item["state"] == "OPEN"}
            )
        needs_interpretation = {"INSPECT_DELIVERY_HISTORY", "INTERPRET_DELIVERY"} & requests.keys()
        if outcome != "UNKNOWN" and needs_interpretation and "interpret_delivery" not in seen:
            # A completed test leaves an interpretation obligation. Its existing
            # projection addresses that question without another physical read.
            return (_node(_CATALOG["INTERPRET_DELIVERY"]),)
    if (
        (mismatch or knowledge.conflicts)
        and "critique_amount" not in seen
        and (objective == "PAYMENT_SYNC" or "CHECK_FINANCIAL_CONFLICT" in requests)
    ):
        feasible["CHECK_FINANCIAL_CONFLICT"] = 0
    if feasible:
        selected = min(
            feasible, key=lambda code: (-feasible[code], _CATALOG[code].task.kind == "REASON", code)
        )
        return (_node(_CATALOG[selected]),)
    has_delivery_gap = any(
        item.predicate == "delivery_event" and item.state == "UNAVAILABLE"
        for item in assessment.obligations
    )
    if (
        objective == "PAYMENT_DELIVERY"
        and (mismatch or has_delivery_gap)
        and "lead_diagnosis" not in seen
    ):
        return (
            CooperativeRead(
                name="lead_diagnosis",
                role=ShadowRole.LEAD,
                kind="REASON",
                tool=ShadowRead.ORDER,
                alternative=ShadowRead.PAYMENT,
                obligation="callback_history",
            ),
        )
    return ()


def _node(cap: Capability) -> CooperativeRead:
    return cap.task.model_copy(
        update={"obligation": cap.predicate, "capability_version": cap.version}
    )
