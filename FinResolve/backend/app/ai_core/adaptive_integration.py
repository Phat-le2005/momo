"""Supervisor integration for the authorized LOCAL_MOCK order-sync recovery skill."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import asdict, replace
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai_core.adaptive_coordinator import (
    AdaptiveShadowCoordinator,
    RecoveryReceipt,
    ShadowReport,
)
from app.ai_core.adaptive_objectives import DEFAULT_OBJECTIVES, Objective, ObjectiveRegistry
from app.ai_core.adaptive_obligations import (
    Evaluation,
    current_observations,
    project_fact,
    select_frontier,
)
from app.ai_core.adaptive_tasks import (
    CooperativeRead,
    InvestigationContract,
    append_tasks,
    checkpoint_read_plan,
    checkpoint_tasks,
    child_tasks,
    claim_investigation,
    complete_investigation,
    graph_limit,
    has_current_child_receipt,
    objective_input_digest,
    queue_ready_children,
    recorded_generations,
    source_revision,
)
from app.ai_core.agents.budget import BudgetLimits, BudgetNode, DeadlineController
from app.ai_core.agents.registry import AgentRegistry, build_default_agent_registry
from app.ai_core.agents.runtime import AgentPlannerAdapter, ModelAgentPlannerAdapter
from app.ai_core.agents.schemas import AgentStepActionKind, AgentStepDecision
from app.ai_core.commerce_investigation import commerce_enabled, fetch_snapshot, source_pin
from app.ai_core.context_packet import DecisionObligation
from app.ai_core.egcr_knowledge import Knowledge, load_knowledge
from app.ai_core.egcr_reasoning import (
    RolePacket,
    compile_packet,
    egcr_frontier,
    resolve_generalized_hypotheses,
    update_state,
    uses_egcr,
    validate_delta,
)
from app.ai_core.egcr_reasoning import (
    reason as reason_egcr,
)
from app.ai_core.gemini_gateway import ManagedGeminiAdapter
from app.ai_core.gemini_types import GatewayError
from app.ai_core.model_adapter import get_model_adapter
from app.ai_core.reasoning_admission import (
    ResolutionMode,
    assess_resolution,
    can_afford_followup,
    close_knowledge,
    resource_counts,
)
from app.ai_core.runtime import BoundedAgentRuntime
from app.ai_core.schemas import ReadTaskSpec
from app.ai_core.shadow_safety import ShadowAccess, ShadowRead, ShadowRole
from app.ai_core.task_graph import ValidatedTaskGraph
from app.ai_core.task_scheduler import BatchExecutionResult
from app.ai_core.telemetry import (
    BudgetExhaustedError,
    assert_execution_fencing_in_txn,
    get_execution_context,
)
from app.cases.state_machine import transition_case
from app.connectors.read_tools import ToolResult
from app.core.config import ModelMode, SourceMode, get_settings
from app.models import (
    ActionProposal,
    AgentTask,
    Case,
    CaseEvent,
    Incident,
    IncidentCase,
    SharedReadConsumer,
    SupervisorState,
)
from app.models.enums import AgentTaskState, CaseState
from app.models.gemini import GeminiAttempt
from app.monitoring.recovery_planner import StructuredRecoveryPlan
from app.policy import recovery_skills
from app.policy.contracts import RecoverySkillBinding
from app.policy.engine import PolicyEngine
from app.policy.recovery_skills import RecoverySkill


def _build_recovery_plan(
    *,
    action_type: str,
    proposal_id: str | None,
    has_missing_delivery: bool = False,
) -> list[dict[str, Any]]:
    """Build an explicit multi-step recovery plan descriptor while preserving PolicyEngine."""
    steps: list[dict[str, Any]] = [
        {
            "step": 1,
            "kind": "PRECONDITION_VERIFY",
            "status": "COMPLETED",
            "detail": "Verified authoritative order, payment, and refund facts",
        },
        {
            "step": 2,
            "kind": "PROPOSE_PRIMARY_ACTION",
            "action_type": action_type,
            "proposal_id": proposal_id,
            "status": "WAITING_APPROVAL",
            "requires_approval": True,
        },
        {
            "step": 3,
            "kind": "POSTCONDITION_VERIFY",
            "status": "PENDING_EXECUTION",
            "detail": f"Verify post-execution ledger invariant for {action_type}",
        },
    ]
    if action_type == "ORDER_SYNC" and has_missing_delivery:
        steps.append(
            {
                "step": 4,
                "kind": "FOLLOWUP_DELIVERY_RECONCILIATION",
                "status": "ADVISORY",
                "detail": "Verify webhook/outbox delivery state after order sync completes",
            }
        )
    return steps


def _resolve_evidence_gap_disposition(
    *,
    stop: str,
    generalized_enabled: bool,
    has_accepted_deltas: bool,
    gen_hyps: list[dict[str, Any]],
    hyp_status_counts: dict[str, int],
) -> tuple[str, str | None, list[str]]:
    """Distinguish missing evidence (WAITING_EVIDENCE) from confirmed review (REVIEW_REQUIRED)."""
    missing_facts: list[str] = []
    for gh in gen_hyps:
        for mf in gh.get("missing_facts") or []:
            if isinstance(mf, str) and mf.strip() and mf.strip() not in missing_facts:
                missing_facts.append(mf.strip())
    if (
        generalized_enabled
        and stop == "REVIEW_REQUIRED"
        and has_accepted_deltas
        and gen_hyps
        and hyp_status_counts.get("SUPPORTED", 0) == 0
        and hyp_status_counts.get("INCONCLUSIVE", 0) > 0
        and missing_facts
    ):
        return "WAITING_EVIDENCE", "INCONCLUSIVE_HYPOTHESES_MISSING_EVIDENCE", missing_facts
    return stop, None, missing_facts


def _resolve_safe_payment_candidate(
    db: Session,
    session_id: str,
    order_id: str,
    case_goal: str | None,
    *,
    expected_merchant_id: str | None = None,
) -> tuple[str | None, str]:
    """Resolve an unambiguous SimPayment candidate within session/order/merchant scope.

    Never picks the "latest" payment when multiple candidates exist for an order:
    - Explicit payment_id must exist in (session_id, order_id) and match merchant_id.
    - Single candidate for (session_id, order_id) must match merchant_id -> unambiguous bind.
    - Multiple candidates -> fail closed with AMBIGUOUS_PAYMENT_CANDIDATES.
    """
    from app.ai_core.understanding import analyze_vietnamese_complaint
    from app.models import SimPayment

    goal_text = str(case_goal or "")
    parsed = analyze_vietnamese_complaint(goal_text)
    unique_refs = list(dict.fromkeys(parsed.extracted_payment_refs))
    if len(unique_refs) > 1:
        return None, "AMBIGUOUS_USER_PAYMENT_REFS"
    if len(unique_refs) == 1:
        explicit_ref = unique_refs[0]
        matched = db.scalar(
            select(SimPayment)
            .where(
                SimPayment.session_id == session_id,
                SimPayment.order_id == order_id,
                SimPayment.id == explicit_ref,
            )
            .limit(1)
        )
        if matched is None:
            return None, "USER_PAYMENT_REF_MISMATCH"
        if expected_merchant_id and matched.merchant_id != expected_merchant_id:
            return None, "MERCHANT_SCOPE_MISMATCH"
        return str(matched.id), "EXPLICIT_USER_MATCH"

    candidates = list(
        db.scalars(
            select(SimPayment)
            .where(SimPayment.session_id == session_id, SimPayment.order_id == order_id)
            .limit(10)
        ).all()
    )
    if len(candidates) == 1:
        candidate = candidates[0]
        if expected_merchant_id and candidate.merchant_id != expected_merchant_id:
            return None, "MERCHANT_SCOPE_MISMATCH"
        return str(candidate.id), "SINGLE_UNAMBIGUOUS_CANDIDATE"
    if len(candidates) > 1:
        return None, "AMBIGUOUS_PAYMENT_CANDIDATES"
    return None, "NO_LINKED_PAYMENT_FOR_ORDER"


def enabled_for_case(
    db: Session,
    case_id: str,
    session_id: str,
    *,
    objectives: ObjectiveRegistry | None = None,
) -> bool:
    if (
        not get_settings().adaptive_coordinator_enabled
        or get_settings().source_mode is not SourceMode.MOCK
    ):
        return False
    case = db.get(Case, case_id)
    if (
        case is None
        or case.session_id != session_id
        or case.state not in {"NEW", "WAITING_EVIDENCE"}
    ):
        return False
    if case.source_system == "COMMERCE_HTTP":
        state = db.get(SupervisorState, session_id)
        if (
            not commerce_enabled()
            or state is None
            or source_pin(db, case, state.world_epoch) is None
        ):
            return False
    elif case.source_system != "SIMULATOR" or case.source_binding_id is not None:
        return False
    links = list(
        db.scalars(
            select(IncidentCase)
            .where(IncidentCase.case_id == case_id, IncidentCase.session_id == session_id)
            .limit(2)
        )
    )
    if len(links) != 1:
        return False
    targets = links[0].causal_factors_json
    objective = (objectives or DEFAULT_OBJECTIVES).resolve(case, targets)
    order_id, payment_id = targets.get("order_id"), targets.get("payment_id")
    return bool(
        objective is not None
        and isinstance(order_id, str)
        and order_id
        and (
            (isinstance(payment_id, str) and payment_id)
            or (
                payment_id is None
                and objective.allow_order_only
                and objective.task_generator is None
            )
            or (
                payment_id is None
                and case.source_system == "SIMULATOR"
                and objective.code == "REFUND_REVIEW"
            )
        )
    )


_REFUND_INTENT_RE = re.compile(r"(hoàn|trả\s+lại|refund)", re.IGNORECASE)
_REFUND_AMOUNT_RE = re.compile(r"(\d{1,12})\s*(VND|USD)\b", re.IGNORECASE)
_REFUND_REQ_ID_RE = re.compile(r"\b(REQ-[A-Za-z0-9_-]{3,64})\b")


def _extract_refund_request(case: Case, targets: dict[str, Any]) -> tuple[int | None, str | None]:
    """Deterministically extract explicit refund amount and request_id from Case input."""
    raw_amt = targets.get("requested_amount")
    req_id = targets.get("request_id") if isinstance(targets.get("request_id"), str) else None
    goal = str(case.goal or "")
    if req_id is None:
        m_req = _REFUND_REQ_ID_RE.search(goal)
        if m_req:
            req_id = m_req.group(1)
    if isinstance(raw_amt, int) and not isinstance(raw_amt, bool) and raw_amt > 0:
        return raw_amt, req_id
    if _REFUND_INTENT_RE.search(goal):
        m_amt = _REFUND_AMOUNT_RE.search(goal)
        if m_amt:
            return int(m_amt.group(1)), req_id
    return None, req_id


def _publish_proposal(
    db: Session,
    case: Case,
    receipt: RecoveryReceipt,
    skill: RecoverySkill,
    *,
    requested_amount: int | None = None,
    request_id: str | None = None,
    merchant_id: str = "MERCHANT_MOCK_01",
) -> str:
    scope = receipt.access.scope
    is_refund = skill.action_type == "REFUND_EXECUTE"
    if (
        not scope.incident_id
        or scope.case_id != case.id
        or scope.session_id != case.session_id
        or not receipt.access.pair_matches(
            db,
            receipt.order,
            receipt.payment,
            require_empty_refunds=not is_refund,
            webhook_event=receipt.webhook_event,
        )
    ):
        raise PermissionError("ADAPTIVE_RECOVERY_STALE")
    runtime = BoundedAgentRuntime(db, manage_transactions=False)
    case = transition_case(
        db,
        case,
        CaseState.INVESTIGATING,
        expected_version=scope.case_version,
        reason="Điều tra thanh toán qua Coordinator",
        extra_payload={"run_id": scope.run_id},
    )
    records = [
        runtime._persist_tool_observation(case, 1, {}, result)[0]
        for result in (receipt.order, receipt.payment, receipt.refunds)
    ]
    proposal_ids: list[str] = []
    prop_amount = requested_amount if is_refund else receipt.payment.data.get("amount")
    prop_currency = str(
        receipt.payment.data.get("currency") or receipt.order.data.get("currency") or "VND"
    )
    prop_reason = (
        f"Hoàn tiền đã xác minh cho yêu cầu {request_id}"
        if (is_refund and request_id)
        else "Hoàn tiền đã xác minh từ sổ cái thanh toán"
    )
    runtime._handle_propose_action(
        case=case,
        session_id=scope.session_id,
        run_id=scope.run_id,
        action_name=skill.action_type,
        args=skill.proposal_arguments(
            order_id=scope.order_id,
            payment_id=scope.payment_id or "",
            amount=prop_amount,
            order_version=receipt.order.data.get("version"),
            currency=prop_currency,
            reason=prop_reason if is_refund else None,
            merchant_id=merchant_id,
        ),
        decision_summary=(
            "Đối soát hoàn tiền đủ bằng chứng. Chờ phê duyệt."
            if is_refund
            else "Đối soát LOCAL_MOCK đủ bằng chứng. Chờ phê duyệt."
        ),
        tool_observations=records,
        proposed_action_ids=proposal_ids,
        risk_signal_ids=[],
    )
    if len(proposal_ids) != 1:
        raise PermissionError("ADAPTIVE_LEGACY_PROPOSAL_GUARD_DENIED")
    proposal = db.get(ActionProposal, proposal_ids[0])
    verified_at = receipt.payment.data.get("verified_at")
    if proposal is None or not isinstance(verified_at, str):
        raise PermissionError("ADAPTIVE_PROPOSAL_BINDING_UNAVAILABLE")
    binding = RecoverySkillBinding(
        version=skill.version,
        incident_id=scope.incident_id,
        world_epoch=scope.world_epoch,
        payment_verified_at=verified_at,
        webhook_event_id=receipt.webhook_event,
    )
    proposal.params_json = {
        **proposal.params_json,
        "recovery_skill": binding.model_dump(mode="json"),
    }
    decision = PolicyEngine(db, scope.session_id).evaluate(proposal, lock_rows=True)
    if not decision.allowed:
        raise PermissionError("ADAPTIVE_RECOVERY_POLICY_DENIED")
    plan = StructuredRecoveryPlan(
        anomaly_id=scope.incident_id,
        problem_summary="LOCAL_MOCK order-sync mismatch",
        evidence_refs=list(proposal.evidence_refs),
        hypotheses=[],
        applicable_policies=[],
        similar_experiences=[],
        proposed_command=proposal.action_type,
        risk_level=proposal.risk_level,
        requires_human_approval=True,
        expected_version=receipt.order.data.get("version"),
        preconditions_met=True,
        expected_postconditions=list(decision.contract.expected_postconditions),
        planning_mode=binding.version,
    )
    db.add(
        CaseEvent(
            id=f"EVT-{uuid4().hex}",
            case_id=case.id,
            session_id=scope.session_id,
            type="ADAPTIVE_RECOVERY_POLICY_ACCEPTED",
            payload_json={
                "run_id": scope.run_id,
                "world_epoch": scope.world_epoch,
                "proposal_id": proposal.id,
                "policy_version": decision.policy_version,
                "recovery_plan": asdict(plan),
            },
        )
    )
    return proposal.id


def investigate(
    db: Session,
    case_id: str,
    session_id: str,
    *,
    planner: AgentPlannerAdapter | None = None,
    delegate_operations: bool = True,
    objectives: ObjectiveRegistry | None = None,
    agents: AgentRegistry | None = None,
    obligation_route: bool = False,
) -> ShadowReport:
    """Run under the existing worker claim without starting a nested runtime loop."""
    ctx = get_execution_context()
    if (
        ctx is None
        or ctx.session_id != session_id
        or not enabled_for_case(db, case_id, session_id, objectives=objectives)
    ):
        raise PermissionError("ADAPTIVE_WORKER_SCOPE_UNAVAILABLE")
    links = list(
        db.scalars(
            select(IncidentCase)
            .where(
                IncidentCase.case_id == case_id,
                IncidentCase.session_id == session_id,
            )
            .limit(2)
        )
    )
    case = db.get(Case, case_id)
    if case is None:
        raise PermissionError("ADAPTIVE_CASE_UNAVAILABLE")
    if len(links) != 1:
        raise PermissionError("ADAPTIVE_INCIDENT_SCOPE_UNAVAILABLE")
    linked = links[0]
    incident_id = linked.incident_id
    targets = dict(linked.causal_factors_json)
    order_id, payment_id = targets.get("order_id"), targets.get("payment_id")
    expected_merchant_id = (
        targets.get("merchant_id") if isinstance(targets.get("merchant_id"), str) else None
    )
    payment_resolution_reason = "PREBOUND"
    if obligation_route and isinstance(order_id, str) and case.source_system == "SIMULATOR":
        if payment_id is None:
            resolved_pid, payment_resolution_reason = _resolve_safe_payment_candidate(
                db,
                session_id,
                order_id,
                case.goal,
                expected_merchant_id=expected_merchant_id,
            )
            if resolved_pid is not None:
                payment_id = resolved_pid
                targets["payment_id"] = payment_id
                linked.causal_factors_json = targets
                db.flush()
        elif isinstance(payment_id, str):
            from app.models import SimPayment

            existing_payment = db.get(SimPayment, payment_id)
            if existing_payment is None:
                payment_id = None
                targets.pop("payment_id", None)
                linked.causal_factors_json = targets
                db.flush()
                payment_resolution_reason = "PREBOUND_PAYMENT_NOT_FOUND"
            elif existing_payment.session_id != session_id or existing_payment.order_id != order_id:
                payment_id = None
                targets.pop("payment_id", None)
                linked.causal_factors_json = targets
                db.flush()
                payment_resolution_reason = "PREBOUND_PAYMENT_SCOPE_MISMATCH"
            elif expected_merchant_id and existing_payment.merchant_id != expected_merchant_id:
                payment_id = None
                targets.pop("payment_id", None)
                linked.causal_factors_json = targets
                db.flush()
                payment_resolution_reason = "MERCHANT_SCOPE_MISMATCH"
    objective = (objectives or DEFAULT_OBJECTIVES).resolve(case, targets)
    if (
        objective is None
        or not isinstance(order_id, str)
        or (payment_id is not None and not isinstance(payment_id, str))
    ):
        raise PermissionError("ADAPTIVE_OBJECTIVE_UNAVAILABLE")
    version = 2 if obligation_route else 1
    settings = get_settings()
    vara_enabled = settings.agent_reasoning_admission_enabled
    if (
        obligation_route
        and objective.evaluator
        and (
            uses_egcr(objective.code, payment_id)
            or (
                settings.agent_egcr_enabled
                and vara_enabled
                and objective.residual_question
                and isinstance(payment_id, str)
            )
        )
    ):
        prior_v2 = db.scalar(
            select(AgentTask.id)
            .where(
                AgentTask.role == "COORDINATOR",
                AgentTask.case_id == case_id,
                AgentTask.session_id == session_id,
                AgentTask.adaptive_contract["world_epoch"].as_integer() == ctx.world_epoch,
                AgentTask.adaptive_contract["case_revision"].as_integer() == case.version,
                AgentTask.adaptive_contract["source_revision"].as_string()
                == source_revision(db, case, linked),
                AgentTask.adaptive_contract["version"].as_integer() == 2,
            )
            .limit(1)
        )
        if prior_v2 is None:
            version = 3
    pin = source_pin(db, case, ctx.world_epoch) if case.source_system == "COMMERCE_HTTP" else None
    if case.source_system == "COMMERCE_HTTP" and (
        pin is None
        or (order_id, payment_id) != (pin.order_id, pin.payment_id)
        or not obligation_route
    ):
        raise PermissionError("COMMERCE_PIN_REQUIRED")
    if pin:
        material = objective_input_digest(case, linked)
        case_version = case.version
        link_id = linked.id
        db.commit()
        snapshot, _ = fetch_snapshot(pin, session_id)
        case = db.get(Case, case_id, populate_existing=True)
        current_link = db.get(IncidentCase, link_id, populate_existing=True)
        if (
            case is None
            or current_link is None
            or case.version != case_version
            or source_pin(db, case, ctx.world_epoch) != pin
            or objective_input_digest(case, current_link) != material
        ):
            raise PermissionError("COMMERCE_SOURCE_CHANGED")
        linked = current_link
        version = 4
        revision = snapshot.revision
    else:
        revision = source_revision(db, case, linked, version=version)
    contract = InvestigationContract(
        version=version,
        commerce_source=pin,
        reasoning_strategy="VARA_V1" if version in {3, 4} and vara_enabled else None,
        objective_code=objective.code,
        objective_revision=objective.version,
        case_revision=case.version,
        world_epoch=ctx.world_epoch,
        link_id=linked.id,
        job_id=ctx.job_id,
        dispatch_claim=ctx.claim_token,
        material_identity=objective_input_digest(case, linked),
        source_revision=revision,
    )
    task_id = claim_investigation(db, ctx, case, linked, contract)
    if task_id is None:
        db.commit()
        return ShadowReport(run_id=f"ADAPTIVE-{uuid4().hex}", outcome="PRIOR_TASK_REVIEW_REQUIRED")
    if obligation_route and objective.evaluator is not None and payment_id is not None:
        root = db.get(AgentTask, task_id, with_for_update=True)
        if root is None:
            raise PermissionError("ADAPTIVE_TASK_ROOT_INVALID")
        outcome = _advance_obligations(db, root, {}, objective, case, linked, None)
        db.commit()
        return ShadowReport(run_id=task_id, outcome=outcome)
    if (
        obligation_route
        and objective.evaluator is not None
        and payment_id is None
        and case.source_system == "SIMULATOR"
        and (
            payment_resolution_reason != "NO_LINKED_PAYMENT_FOR_ORDER"
            or not objective.allow_order_only
        )
    ):
        root = db.get(AgentTask, task_id, with_for_update=True)
        if root is None:
            raise PermissionError("ADAPTIVE_TASK_ROOT_INVALID")
        root.state = AgentTaskState.BLOCKED
        root.adaptive_receipt = {
            "stop_reason": "WAITING_EVIDENCE",
            "reason_code": payment_resolution_reason,
            "reasoning_lifecycle": "NOT_ADMITTED",
        }
        case.state = CaseState.WAITING_EVIDENCE
        db.commit()
        return ShadowReport(run_id=task_id, outcome="WAITING_EVIDENCE")
    if (
        not obligation_route
        and get_settings().agent_specialist_b1_enabled
        and objective.task_generator is not None
    ):
        checkpoint_tasks(db, task_id, ctx, objective.task_generator(case, targets))
        db.commit()
        return ShadowReport(run_id=task_id, outcome="COOPERATIVE_TASKS_QUEUED")
    db.commit()
    settings = get_settings()
    queued_reasoning = (
        not obligation_route
        and planner is None
        and settings.gemini_gateway_enabled
        and settings.agent_specialist_b1_enabled
        and settings.model_mode == ModelMode.LLM_API
        and bool(objective.reasoning_tasks)
    )

    def persist_read_plan(graph: ValidatedTaskGraph) -> None:
        with db.begin():
            checkpoint_read_plan(db, task_id, ctx, graph)

    report = AdaptiveShadowCoordinator(planner, agents=agents).run(
        case_id,
        incident_id,
        objective.signal(order_id, payment_id),
        delegate_operations=delegate_operations,
        planner_agent=objective.planner_agent,
        checkpoint=contract,
        on_read_plan=persist_read_plan,
        workflow=objective.workflow,
    )
    with db.begin():
        assert_execution_fencing_in_txn(db, session_id=session_id)
        if queued_reasoning and report.outcome == "WAITING_EVIDENCE" and report.recovery is None:
            checkpoint_tasks(db, task_id, ctx, objective.reasoning_tasks)
            root = db.get(AgentTask, task_id)
            if root is None:
                raise PermissionError("ADAPTIVE_TASK_ROOT_INVALID")
            root.adaptive_receipt = {
                "logical_reads": report.logical_reads,
                "physical_reads": report.physical_reads,
                "stop_reason": "COOPERATIVE_TASKS_QUEUED",
            }
            report.outcome = "COOPERATIVE_TASKS_QUEUED"
            return report
        proposal_id = None
        if report.recovery is not None:
            try:
                with db.begin_nested():
                    case = db.get(Case, case_id)
                    if case is None:
                        raise PermissionError("ADAPTIVE_CASE_UNAVAILABLE")
                    skill = recovery_skills.DEFAULT_RECOVERY_SKILLS.resolve(
                        objective.recovery_skill or "", action_type="ORDER_SYNC", source_mode="MOCK"
                    )
                    if skill is None:
                        raise PermissionError("ADAPTIVE_RECOVERY_SKILL_UNAVAILABLE")
                    proposal_id = _publish_proposal(db, case, report.recovery, skill)
            except PermissionError:
                report.recovery = None
                report.recommendation = None
                report.obligations.clear()
                report.outcome = "WAITING_EVIDENCE"
        receipt: dict[str, object] = {
            "run_id": report.run_id,
            "stop_reason": "WAITING_APPROVAL" if proposal_id else report.outcome,
            "proposal_id": proposal_id,
            "logical_reads": report.logical_reads,
            "physical_reads": report.physical_reads,
            "llm_calls": report.llm_calls,
            "steps": report.trace,
        }
        complete_investigation(
            db,
            task_id,
            ctx,
            receipt,
            [ref for item in report.obligations for ref in item.support_refs],
        )
        for step in report.trace:
            db.add(
                CaseEvent(
                    id=f"EVT-{uuid4().hex}",
                    case_id=case_id,
                    session_id=session_id,
                    type="ADAPTIVE_TOOL_RESULT"
                    if step["stage"] == "read"
                    else "ADAPTIVE_PLAN_STEP",
                    payload_json={"run_id": report.run_id, "world_epoch": ctx.world_epoch, **step},
                )
            )
        db.add(
            CaseEvent(
                id=f"EVT-{uuid4().hex}",
                case_id=case_id,
                session_id=session_id,
                type="ADAPTIVE_INVESTIGATION_FINISHED",
                payload_json={
                    "run_id": report.run_id,
                    "world_epoch": ctx.world_epoch,
                    "stop_reason": "WAITING_APPROVAL" if proposal_id else report.outcome,
                    "proposal_id": proposal_id,
                    "obligations": [asdict(item) for item in report.obligations],
                    "logical_reads": report.logical_reads,
                    "physical_reads": report.physical_reads,
                    "llm_calls": report.llm_calls,
                    "accounted_tokens": report.accounted_tokens,
                    "reference_cost_usd": report.reference_cost_usd,
                    "elapsed_ms": report.elapsed_ms,
                },
            )
        )
    return report


def enqueue_material_continuations(db: Session, session_id: str | None = None) -> int:
    """Bounded watch on existing Supervisor work; unchanged facts do not enqueue reads."""
    from app.models import SupervisorState
    from app.supervisor.service import enqueue_case_investigation_job

    if (
        not get_settings().adaptive_coordinator_enabled
        or get_settings().source_mode is not SourceMode.MOCK
    ):
        return 0
    stmt = select(AgentTask).where(
        AgentTask.role == "COORDINATOR",
        AgentTask.state == AgentTaskState.BLOCKED,
        AgentTask.adaptive_receipt["stop_reason"].as_string() == "WAITING_EVIDENCE",
    )
    if session_id is not None:
        stmt = stmt.where(AgentTask.session_id == session_id)
    queued = 0
    for task in db.scalars(
        stmt.order_by(AgentTask.updated_at, AgentTask.id).limit(8).with_for_update(skip_locked=True)
    ):
        task.updated_at = datetime.now(UTC)
        contract = InvestigationContract.model_validate(task.adaptive_contract)
        case = db.get(Case, task.case_id) if task.case_id else None
        link = db.get(IncidentCase, contract.link_id)
        state = db.get(SupervisorState, task.session_id)
        if (
            contract.commerce_source is not None
            or not contract.source_revision
            or not state
            or not state.autopilot_enabled
            or state.world_epoch != contract.world_epoch
            or not case
            or not link
            or case.session_id != task.session_id
            or link.session_id != task.session_id
            or link.case_id != case.id
            or not enabled_for_case(db, case.id, task.session_id)
            or objective_input_digest(case, link) != contract.material_identity
        ):
            continue
        if _disabled_strategy(contract):
            continue
        revision = source_revision(db, case, link, version=contract.version)
        saved = task.adaptive_receipt or {}
        if revision in {contract.source_revision, saved.get("continued_at_revision")}:
            continue
        job = enqueue_case_investigation_job(db, session_id=task.session_id, case_id=case.id)
        task.adaptive_receipt = {
            **saved,
            "continued_at_revision": revision,
            "continuation_job_id": job.id,
            **(
                {
                    "knowledge": {**saved.get("knowledge", {}), "validity": "STALE"},
                    "action_ready": False,
                }
                if contract.reasoning_strategy
                else {}
            ),
        }
        queued += 1
    return queued


def run_cooperative_task(
    db: Session, task_id: str, case_id: str, *, objectives: ObjectiveRegistry | None = None
) -> tuple[str, str, int]:
    """Execute one fenced task using the existing G1 and B1 admission boundaries."""
    ctx = get_execution_context()
    if ctx is None or not ctx.job_id:
        raise PermissionError("ADAPTIVE_TASK_CLAIM_REQUIRED")
    registry = objectives or DEFAULT_OBJECTIVES

    def load() -> tuple[AgentTask, AgentTask, dict[str, AgentTask], InvestigationContract]:
        assert_execution_fencing_in_txn(db, session_id=ctx.session_id)
        row = db.get(AgentTask, task_id)
        if row is None or row.session_id != ctx.session_id or row.case_id != case_id:
            raise PermissionError("ADAPTIVE_TASK_SCOPE_INVALID")
        root = db.get(
            AgentTask,
            (row.adaptive_contract or {}).get("root_id"),
            with_for_update=True,
            populate_existing=True,
        )
        if root is None or root.case_id != case_id or root.session_id != ctx.session_id:
            raise PermissionError("ADAPTIVE_TASK_ROOT_INVALID")
        children = child_tasks(db, root)
        child = next((item for item in children.values() if item.id == task_id), None)
        if child is None or (child.adaptive_contract or {}).get("job_id") != ctx.job_id:
            raise PermissionError("ADAPTIVE_TASK_CLAIM_INVALID")
        contract = InvestigationContract.model_validate(root.adaptive_contract)
        return root, child, children, contract

    def current(root: AgentTask, contract: InvestigationContract) -> bool:
        case = db.get(Case, case_id, populate_existing=True)
        link = db.get(IncidentCase, contract.link_id, populate_existing=True)
        return bool(
            root.state == AgentTaskState.IN_PROGRESS
            and case is not None
            and link is not None
            and link.case_id == case_id
            and link.incident_id == root.incident_id
            and link.session_id == ctx.session_id
            and contract.world_epoch == ctx.world_epoch
            and case.version == contract.case_revision
            and objective_input_digest(case, link) == contract.material_identity
            and (
                commerce_enabled()
                and source_pin(db, case, contract.world_epoch) == contract.commerce_source
                if contract.commerce_source
                else case.source_system == "SIMULATOR"
                and case.source_binding_id is None
                and source_revision(db, case, link, version=contract.version)
                == contract.source_revision
            )
        )

    def settle(
        root: AgentTask,
        child: AgentTask,
        siblings: dict[str, AgentTask],
        contract: InvestigationContract,
        result: str,
        refs: list[str],
        read_run_id: str | None = None,
        *,
        conflict: bool = False,
        payment_verified: bool = False,
        model_calls: int = 0,
        physical_reads: int = 0,
        observations: list[dict[str, object]] | None = None,
        access: ShadowAccess | None = None,
        egcr_delta: dict[str, Any] | None = None,
        read_denied: bool = False,
    ) -> None:
        read_succeeded = result in {
            "OBSERVED",
            "REFUND_OBSERVED_EMPTY",
            "REFUND_OBSERVED_PRESENT",
            "REASONED",
            "EGCR_ACCEPTED",
        }
        child.state = AgentTaskState.COMPLETED if read_succeeded else AgentTaskState.BLOCKED
        child.adaptive_receipt = {
            "stop_reason": result,
            "run_id": read_run_id,
            "conflict": conflict,
            "payment_verified": payment_verified,
            "model_calls": model_calls,
            "physical_reads": physical_reads,
            "observations": observations or [],
        }
        if contract.version in {3, 4}:
            child.adaptive_receipt["egcr_delta"] = egcr_delta
        if contract.reasoning_strategy:
            child.adaptive_receipt["read_denied"] = read_denied
        child.evidence_refs = refs
        db.add(
            CaseEvent(
                id=f"EVT-{uuid4().hex}",
                case_id=case_id,
                session_id=ctx.session_id,
                type="ADAPTIVE_TOOL_RESULT",
                payload_json={
                    "run_id": root.id,
                    "world_epoch": ctx.world_epoch,
                    "stage": "reason" if model_calls else "read",
                    "role": child.role,
                    "tool": child.allowed_tools[0],
                    "status": result,
                    "physical": physical_reads > 0,
                    "physical_reads": physical_reads,
                    "task_id": child.id,
                },
            )
        )
        if root.state != AgentTaskState.IN_PROGRESS:
            return
        if contract.version >= 2:
            case = db.get(Case, case_id)
            link = db.get(IncidentCase, contract.link_id)
            objective = registry.lookup(contract.objective_code, contract.objective_revision)
            disabled = _disabled_strategy(contract)
            if (
                disabled
                or objective is None
                or case is None
                or link is None
                or not current(root, contract)
            ):
                root.state = AgentTaskState.BLOCKED
                previous = root.adaptive_receipt or {}
                root.adaptive_receipt = {
                    **previous,
                    "stop_reason": disabled or "SUPERSEDED",
                    "action_ready": False,
                    **(
                        {"knowledge": {**previous.get("knowledge", {}), "validity": "STALE"}}
                        if contract.version in {3, 4}
                        else {}
                    ),
                    "obligations": [
                        {**item, "state": "STALE"} for item in previous.get("obligations", [])
                    ],
                }
                if contract.reasoning_strategy:
                    _retain_vara_resources(db, root, siblings)
                return
            _advance_obligations(db, root, siblings, objective, case, link, access)
            return
        queue_ready_children(db, root, siblings)
        if not all(
            node.state in {AgentTaskState.COMPLETED, AgentTaskState.BLOCKED}
            for node in siblings.values()
        ):
            return
        objective = registry.lookup(contract.objective_code, contract.objective_revision)
        final = "WAITING_EVIDENCE"
        if objective is not None and objective.evaluate_tasks is not None:
            final = objective.evaluate_tasks(
                {
                    name: str((item.adaptive_receipt or {}).get("stop_reason"))
                    for name, item in siblings.items()
                }
            )
        elif objective is not None and objective.reasoning_tasks:
            final = "REVIEW_REQUIRED"
        if final not in {"NO_ACTION", "WAITING_EVIDENCE", "REVIEW_REQUIRED"}:
            raise ValueError("ADAPTIVE_EVALUATOR_DISPOSITION")
        if any(
            (item.adaptive_receipt or {}).get("stop_reason") != "NOT_APPLICABLE"
            and not has_current_child_receipt(db, item, ctx.world_epoch)
            for item in siblings.values()
        ):
            final = "WAITING_EVIDENCE"
        root.state = AgentTaskState.COMPLETED if final == "NO_ACTION" else AgentTaskState.BLOCKED
        calls = sum(
            int((item.adaptive_receipt or {}).get("model_calls", 0)) for item in siblings.values()
        )
        child_reads = sum(
            int((item.adaptive_receipt or {}).get("physical_reads", 0))
            for item in siblings.values()
        )
        initial = root.adaptive_receipt or {}
        physical = int(initial.get("physical_reads", 0)) + child_reads
        logical = int(initial.get("logical_reads", 0)) + child_reads
        root.adaptive_receipt = {
            "stop_reason": final,
            "model_calls": calls,
            "physical_reads": physical,
            "logical_reads": logical,
            "children": {name: item.id for name, item in siblings.items()},
        }
        root.evidence_refs = [ref for sibling in siblings.values() for ref in sibling.evidence_refs]
        db.add(
            CaseEvent(
                id=f"EVT-{uuid4().hex}",
                case_id=case_id,
                session_id=ctx.session_id,
                type="ADAPTIVE_INVESTIGATION_FINISHED",
                payload_json={
                    "run_id": root.id,
                    "world_epoch": ctx.world_epoch,
                    "stop_reason": final,
                    "proposal_id": None,
                    "llm_calls": calls,
                    "physical_reads": physical,
                    "logical_reads": logical,
                    "children": len(siblings),
                },
            )
        )

    with db.begin():
        root, child, siblings, contract = load()
        record = child.adaptive_contract or {}
        if child.state in {AgentTaskState.COMPLETED, AgentTaskState.BLOCKED}:
            return task_id, "ALREADY_SETTLED", 0
        objective = registry.lookup(contract.objective_code, contract.objective_revision)
        disabled = _disabled_strategy(contract)
        if disabled:
            settle(root, child, siblings, contract, disabled, [])
            return task_id, disabled, 0
        if (
            objective is None
            or not get_settings().adaptive_coordinator_enabled
            or (contract.version == 1 and not get_settings().agent_specialist_b1_enabled)
            or get_settings().source_mode is not SourceMode.MOCK
            or not current(root, contract)
        ):
            settle(root, child, siblings, contract, "SUPERSEDED", [])
            return task_id, "SUPERSEDED", 0
        spec = CooperativeRead.model_validate_json(json.dumps(record["node"]))
        checkpoint = child.handoff_json
        prior_run_id = checkpoint.get("model_run_id")
        if child.state == AgentTaskState.IN_PROGRESS:
            if contract.version in {3, 4}:
                # EGCR commits accepted deltas with the frontier. An unsettled
                # in-progress task has no durable result to replay.
                calls = recorded_generations(db, ctx.session_id, prior_run_id)
                settle(root, child, siblings, contract, "DISPATCH_UNKNOWN", [], model_calls=calls)
                return task_id, "DISPATCH_UNKNOWN", calls
            settled_model = (
                isinstance(prior_run_id, str)
                and db.scalar(
                    select(GeminiAttempt.id)
                    .where(
                        GeminiAttempt.budget_session_id == ctx.session_id,
                        GeminiAttempt.budget_epoch == ctx.world_epoch,
                        GeminiAttempt.budget_subject == root.incident_id,
                        GeminiAttempt.budget_task_id == prior_run_id,
                        GeminiAttempt.job_id == ctx.job_id,
                        GeminiAttempt.kind == "GENERATE",
                        GeminiAttempt.status == "SUCCESS",
                    )
                    .limit(1)
                )
                is not None
            )
            started_read = (
                isinstance(prior_run_id, str)
                and db.scalar(
                    select(SharedReadConsumer.id)
                    .where(
                        SharedReadConsumer.run_id == prior_run_id,
                        SharedReadConsumer.case_id == case_id,
                    )
                    .limit(1)
                )
                is not None
            )
            if (
                spec.kind != "REASON"
                or not settled_model
                or started_read
                or record.get("dispatch_claim") == ctx.claim_token
            ):
                settle(root, child, siblings, contract, "DISPATCH_UNKNOWN", [])
                return task_id, "DISPATCH_UNKNOWN", 0
        if not all(
            has_current_child_receipt(db, siblings[name], ctx.world_epoch)
            for name in spec.depends_on
        ):
            settle(root, child, siblings, contract, "DEPENDENCY_UNAVAILABLE", [])
            return task_id, "DEPENDENCY_UNAVAILABLE", 0
        child.state = AgentTaskState.IN_PROGRESS
        child.adaptive_contract = {**record, "dispatch_claim": ctx.claim_token}
        conflict = any(
            (siblings[name].adaptive_receipt or {}).get("conflict") is True
            for name in spec.depends_on
        )
        payment_verified = any(
            (siblings[name].adaptive_receipt or {}).get("payment_verified") is True
            for name in spec.depends_on
        )
        obligation_context: tuple[str, ...] = ()
        if contract.version == 2:
            obligations = (root.adaptive_receipt or {}).get("obligations", [])
            known = {cap.predicate for cap in objective.capabilities}
            obligation_context = tuple(
                f"{item['predicate']}:{item['state']}"
                for item in obligations
                if item.get("predicate") in known
                and item.get("state")
                in {"SATISFIED", "MISSING", "UNAVAILABLE", "CONFLICT", "AMBIGUOUS"}
            )[:8]
            conflict = any(item.get("state") == "CONFLICT" for item in obligations)
            payment_verified = any(
                item.get("predicate") == "payment_consistency" and item.get("state") == "SATISFIED"
                for item in obligations
            )
        incident_id = root.incident_id or ""
        root_id = root.id
        packet: RolePacket | None = None
        egcr_run_id: str | None = None
        if contract.reasoning_strategy and spec.kind == "READ":
            egcr_run_id = f"SHADOW-{uuid4().hex}"
            child.handoff_json = {"read_run_id": egcr_run_id}
        if contract.version in {3, 4} and spec.kind == "REASON":
            try:
                packet, _ = _egcr_packet(db, root, siblings, contract, spec, objective)
                egcr_run_id = f"SHADOW-{uuid4().hex}"
                child.handoff_json = {
                    "model_run_id": egcr_run_id,
                    "snapshot": packet.snapshot,
                    "prompt_version": "1.0.0-egcr",
                    "presented_fact_count": len(packet.facts),
                }
            except PermissionError as error:
                stop = (
                    str(error)
                    if str(error) in {"REASONING_SUPPRESSED", "CONTEXT_PACKET_OVERFLOW"}
                    else "UNAVAILABLE"
                )
                settle(root, child, siblings, contract, stop, [])
                return task_id, stop, 0

    def persist_reason_plan(graph: ValidatedTaskGraph, run_id: str) -> None:
        nodes = []
        for node_id in graph.topological_order:
            node = graph.tasks_by_id[node_id]
            args = {key: "payment" if key == "payment_id" else "order" for key in node.args}
            nodes.append(node.model_copy(update={"args": args}).model_dump(mode="json"))
        with db.begin():
            root, child, _, pinned = load()
            if (
                (child.adaptive_contract or {}).get("dispatch_claim") != ctx.claim_token
                or child.handoff_json
                or not current(root, pinned)
            ):
                raise PermissionError("ADAPTIVE_REASON_CHECKPOINT_FENCED")
            child.handoff_json = {"model_run_id": run_id, "read_tasks": nodes}

    read = ShadowRead(spec.tool)
    role = ShadowRole(spec.role)
    access = None
    model_decision = None
    read_denied = False
    facts: dict[ShadowRead, ToolResult]
    try:
        access = ShadowAccess(
            case_id,
            incident_id,
            DeadlineController(20),
            material_revision=contract.source_revision,
            resume_run_id=egcr_run_id or (prior_run_id if isinstance(prior_run_id, str) else None),
            knowledge_task=(root_id, task_id) if contract.version in {3, 4} else None,
            commerce_source=contract.commerce_source,
            vara_pinned=contract.reasoning_strategy == "VARA_V1",
        )
        if packet is not None:
            model_decision = reason_egcr(access, packet)
            status, facts = "REASONED", {}
        elif spec.kind == "REASON":
            if isinstance(prior_run_id, str):
                choice = AgentStepDecision.model_validate(
                    {
                        "action_kind": AgentStepActionKind.PARALLEL_READ_TOOLS,
                        "read_tasks": checkpoint["read_tasks"],
                    }
                )
                status, facts = _read_reason_plan(access, spec, choice)
            else:
                status, facts = _reason_with_b1(
                    access,
                    spec,
                    role,
                    conflict,
                    payment_verified,
                    on_plan=persist_reason_plan,
                    obligation_context=obligation_context,
                    scoped_registry=contract.version == 2,
                )
        else:
            response = access.read(role, read)
            status, facts = _facts_from_batch(access, response)
    except BudgetExhaustedError as error:
        status, facts = "BUDGET_EXHAUSTED", {}
        read_denied = str(error) == "ADAPTIVE_READ_BUDGET"
    except GatewayError as error:
        status = "WAITING_CAPACITY" if error.status == 429 else "UNAVAILABLE"
        facts = {}
    except (PermissionError, ValueError, TimeoutError) as error:
        status = (
            "EGCR_DELTA_REJECTED"
            if packet is not None and isinstance(error, ValueError)
            else "CONTEXT_PACKET_OVERFLOW"
            if str(error) == "CONTEXT_PACKET_OVERFLOW"
            else "UNAVAILABLE"
        )
        facts = {}
    result = facts.get(read)
    run_id = access.scope.run_id if access is not None else task_id
    if status == "OBSERVED" and read == ShadowRead.REFUNDS and result is not None:
        if contract.commerce_source:
            from app.ai_core.commerce_investigation import CommerceRefundExposure

            exposure = CommerceRefundExposure.model_validate(
                {key: result.data[key] for key in CommerceRefundExposure.model_fields}
            )
            result.data["payment_found"] = True
            result.data["refunds"] = [] if exposure.clear else [True]
        refunds = result.data.get("refunds")
        if result.data.get("payment_found") is True and isinstance(refunds, list):
            status = "REFUND_OBSERVED_PRESENT" if refunds else "REFUND_OBSERVED_EMPTY"
        else:
            status = "UNAVAILABLE"
    read_denied |= (
        result is not None and result.data.get("error_code") == "SHARED_LOGICAL_READ_LIMIT"
    )
    if read_denied:
        status = "BUDGET_EXHAUSTED"
    refs = [fact.shared_attempt_id for fact in facts.values() if fact.shared_attempt_id]
    order = facts.get(ShadowRead.ORDER)
    payment = facts.get(ShadowRead.PAYMENT)
    if payment is not None:
        payment_verified = payment.data.get("authoritative_success") is True
    if (
        contract.version == 1
        and spec.kind == "REASON"
        and role == ShadowRole.LEAD
        and len(spec.tools) > 1
    ):
        if order is None or payment is None:
            status, refs = "WAITING_EVIDENCE", []
    if order is not None and payment is not None:
        conflict = conflict or (
            order.data.get("grand_total") != payment.data.get("amount")
            or order.data.get("currency") != payment.data.get("currency")
        )
    with db.begin():
        root, child, siblings, contract = load()
        model_calls = (
            recorded_generations(db, ctx.session_id, prior_run_id or run_id)
            if spec.kind == "REASON"
            else 0
        )
        physical_reads = (
            db.scalar(
                select(func.count())
                .select_from(SharedReadConsumer)
                .where(
                    SharedReadConsumer.run_id == run_id,
                    SharedReadConsumer.case_id == case_id,
                    SharedReadConsumer.use_kind == "PHYSICAL",
                )
            )
            or 0
        )
        accepted_delta: dict[str, Any] | None = None
        disabled = _disabled_strategy(contract)
        if disabled or not current(root, contract):
            status, refs = disabled or "SUPERSEDED", []
            conflict = payment_verified = False
        elif packet is not None and get_settings().agent_egcr_enabled:
            unknown = db.scalar(
                select(GeminiAttempt.id)
                .where(
                    GeminiAttempt.budget_session_id == ctx.session_id,
                    GeminiAttempt.budget_task_id == run_id,
                    GeminiAttempt.kind == "GENERATE",
                    GeminiAttempt.status == "UNKNOWN",
                )
                .limit(1)
            )
            if unknown:
                status = "DISPATCH_UNKNOWN"
            elif model_decision is not None:
                try:
                    current_packet, current_knowledge = _egcr_packet(
                        db, root, siblings, contract, spec, objective
                    )
                    if (
                        packet.snapshot != current_packet.snapshot
                        or child.handoff_json.get("snapshot") != packet.snapshot
                    ):
                        raise ValueError("EGCR_SNAPSHOT_CHANGED")
                    delta = validate_delta(model_decision, packet, current_knowledge)
                    is_generalized = spec.name.startswith("generalized_reason_r")
                    if (
                        contract.reasoning_strategy
                        and not is_generalized
                        and (len(delta["requests"]) > 1 or delta["hypotheses"] or delta["findings"])
                    ):
                        raise ValueError("VARA_EXPECTED_ONE_DIAGNOSTIC_HANDOFF")
                    if (
                        contract.reasoning_strategy
                        and is_generalized
                        and (len(delta["requests"]) > 1 or delta["findings"])
                    ):
                        raise ValueError("VARA_EXPECTED_ONE_DIAGNOSTIC_HANDOFF")
                    if any(
                        delta.get(key)
                        for key in ("hypotheses", "generalized_hypotheses", "findings", "requests")
                    ):
                        accepted_delta = {
                            **delta,
                            "state_digest": (root.adaptive_receipt or {})
                            .get("knowledge", {})
                            .get("digest"),
                        }
                        status = "EGCR_ACCEPTED"
                    else:
                        status = "NO_PROGRESS"
                except (PermissionError, ValueError):
                    status = "EGCR_DELTA_REJECTED"
        if (child.adaptive_contract or {}).get("dispatch_claim") != ctx.claim_token:
            raise PermissionError("ADAPTIVE_TASK_RESULT_FENCED")
        settle(
            root,
            child,
            siblings,
            contract,
            status,
            refs,
            run_id,
            conflict=conflict,
            payment_verified=payment_verified,
            model_calls=model_calls,
            physical_reads=physical_reads,
            observations=[
                {
                    "ref": fact.shared_attempt_id,
                    "tool": tool.value,
                    **({"data": project_fact(tool, fact, access)} if contract.version == 2 else {}),
                }
                for tool, fact in facts.items()
                if fact.shared_attempt_id and access is not None
            ]
            if contract.version >= 2 and status != "SUPERSEDED"
            else [],
            access=access,
            egcr_delta=accepted_delta,
            read_denied=read_denied,
        )
        if (root.adaptive_receipt or {}).get("stop_reason") == "COMMERCE_RECOVERY_READY":
            run_id, status = root.id, "COMMERCE_RECOVERY_READY"
    return run_id, status, model_calls


def _facts_from_batch(
    access: ShadowAccess,
    response: BatchExecutionResult,
) -> tuple[str, dict[ShadowRead, ToolResult]]:
    facts = {}
    for node in response.task_outcomes:
        read = ShadowRead(node.tool_name)
        result = node.tool_result
        if result is not None and result.data.get("error_code") == "SHARED_LOGICAL_READ_LIMIT":
            raise BudgetExhaustedError("ADAPTIVE_READ_BUDGET")
        if result is not None and access.fact(read, result):
            facts[read] = result
    return ("OBSERVED" if facts else "UNAVAILABLE"), facts


def _reason_with_b1(
    access: ShadowAccess,
    spec: CooperativeRead,
    role: ShadowRole,
    conflict: bool,
    payment_verified: bool,
    *,
    on_plan: Callable[[ValidatedTaskGraph, str], None],
    obligation_context: tuple[str, ...] = (),
    scoped_registry: bool = False,
) -> tuple[str, dict[ShadowRead, ToolResult]]:
    settings = get_settings()
    if not settings.gemini_gateway_enabled or settings.model_mode != ModelMode.LLM_API:
        return "UNAVAILABLE", {}
    adapter = get_model_adapter()
    if not isinstance(adapter, ManagedGeminiAdapter):
        raise PermissionError("ADAPTIVE_MANAGED_GATEWAY_REQUIRED")
    planner = ModelAgentPlannerAdapter(adapter, max_retries_override=0, allow_fallback=False)
    options = tuple(ShadowRead(tool) for tool in spec.tools)
    registry = build_default_agent_registry()
    agent_id = spec.agent_id
    if scoped_registry and agent_id is None:
        # Enable only this simulator quantum in this private registry. Lead uses
        # the Finance read-only definition for planning; global activation is unchanged.
        agent_id = "finance_agent" if role == ShadowRole.LEAD else role.value
        registry.enable(agent_id)
    choice = access.reason(
        role=role,
        offered=options[0],
        alternative=options[1] if len(options) > 1 else None,
        payment_verified=payment_verified,
        conflict=conflict,
        obligation_context=obligation_context,
        planner=planner,
        registry=registry,
        agent_id=agent_id,
        budget=BudgetNode(scope_name="adaptive-task", limits=BudgetLimits(max_llm_requests=1)),
    )
    if not choice.read_tasks:
        selected = next((tool for tool in options if access.accepts(choice, tool)), None)
        if selected is None:
            return "WAITING_EVIDENCE", {}
        field = "payment" if selected in {ShadowRead.PAYMENT, ShadowRead.REFUNDS} else "order"
        choice = AgentStepDecision(
            action_kind=AgentStepActionKind.PARALLEL_READ_TOOLS,
            read_tasks=[
                ReadTaskSpec(task_id="selected", tool_name=selected, args={f"{field}_id": field})
            ],
        )
    return _read_reason_plan(
        access, spec, choice, on_plan=lambda g: on_plan(g, access.scope.run_id)
    )


def _read_reason_plan(
    access: ShadowAccess,
    spec: CooperativeRead,
    choice: AgentStepDecision,
    *,
    on_plan: Callable[[ValidatedTaskGraph], None] | None = None,
) -> tuple[str, dict[ShadowRead, ToolResult]]:
    batch = access.read_model_graph(
        choice,
        offered=frozenset(ShadowRead(tool) for tool in spec.tools),
        on_plan=on_plan,
    )
    status, facts = _facts_from_batch(access, batch)
    return ("REASONED" if status == "OBSERVED" else status), facts


def _disabled_strategy(contract: InvestigationContract) -> str | None:
    if contract.commerce_source and not commerce_enabled():
        return "COMMERCE_ADAPTIVE_DISABLED_HOLD"
    settings = get_settings()
    if contract.version in {3, 4} and not settings.agent_egcr_enabled:
        return "EGCR_DISABLED_HOLD"
    if contract.reasoning_strategy and not settings.agent_reasoning_admission_enabled:
        return "VARA_DISABLED_HOLD"
    return None


def _can_reason(children: dict[str, AgentTask]) -> bool:
    settings = get_settings()
    return (
        settings.gemini_gateway_enabled
        and (settings.agent_specialist_b1_enabled or settings.agent_generalized_reasoning_enabled)
        and settings.model_mode == ModelMode.LLM_API
        and sum(
            int((task.adaptive_receipt or {}).get("model_calls", 0)) for task in children.values()
        )
        < 3
    )


def _assess_knowledge(objective: Objective, knowledge: Knowledge) -> Evaluation:
    if objective.evaluator is None:
        raise PermissionError("ADAPTIVE_OBJECTIVE_UNAVAILABLE")
    assessment = objective.evaluator(knowledge.facts)
    if not knowledge.conflicts:
        return assessment
    return replace(
        assessment,
        obligations=assessment.obligations
        + tuple(
            DecisionObligation(f"observation_{tool}", "CONFLICT", conflict_refs=tuple(refs))
            for tool, refs in sorted(knowledge.conflicts.items())
        ),
        action_ready=False,
        disposition="REVIEW_REQUIRED",
    )


def _retain_vara_resources(db: Session, root: AgentTask, children: dict[str, AgentTask]) -> None:
    counts = resource_counts(db, root, children)
    previous = root.adaptive_receipt or {}
    root.adaptive_receipt = {
        **previous,
        "resources": counts,
        "physical_reads": counts["physical_reads"],
        "logical_reads": counts["logical_charged"],
        "llm_calls": counts["generate_attempts"],
    }


def _egcr_packet(
    db: Session,
    root: AgentTask,
    children: dict[str, AgentTask],
    contract: InvestigationContract,
    spec: CooperativeRead,
    objective: Objective,
) -> tuple[RolePacket, Knowledge]:
    link = db.get(IncidentCase, contract.link_id, populate_existing=True)
    if link is None or not contract.source_revision:
        raise PermissionError("EGCR_SCOPE_UNAVAILABLE")
    targets = link.causal_factors_json
    knowledge = load_knowledge(
        db, root, children, contract, targets.get("order_id"), targets.get("payment_id")
    )
    receipt = root.adaptive_receipt or {}
    state = receipt.get("knowledge", {})
    choices = None
    if contract.reasoning_strategy:
        state = close_knowledge(knowledge, children, state, contract)
        resolution = assess_resolution(
            objective,
            contract,
            _assess_knowledge(objective, knowledge),
            knowledge,
            state,
            children,
            model_available=_can_reason(children),
            read_capacity=can_afford_followup(db, root, contract),
            dispatching=spec.name,
        )
        if (
            resolution.mode != ResolutionMode.REASON
            or not spec.admission_id
            or resolution.nodes[0] != spec
        ):
            raise PermissionError("REASONING_SUPPRESSED")
        choices = resolution.choices
    return compile_packet(
        ShadowRole(spec.role),
        contract.objective_code,
        spec.obligation or spec.name,
        knowledge,
        state,
        receipt.get("obligations", []),
        contract.source_revision,
        frozenset(spec.tools),
        residual_choices=choices,
    ), knowledge


def _advance_obligations(
    db: Session,
    root: AgentTask,
    children: dict[str, AgentTask],
    objective: Objective,
    case: Case,
    link: IncidentCase,
    access: ShadowAccess | None,
) -> str:
    """Evaluate and append under the existing root lock. All I/O lives in existing worker jobs."""
    contract = InvestigationContract.model_validate(root.adaptive_contract)
    owner = db.get(Incident, link.incident_id, populate_existing=True)
    if (
        owner is None
        or owner.routing_owner != "ADAPTIVE"
        or owner.routing_epoch != contract.world_epoch
        or objective.evaluator is None
    ):
        raise PermissionError("ADAPTIVE_OWNERSHIP_UNAVAILABLE")
    previous = root.adaptive_receipt or {}
    knowledge = None
    state: dict[str, Any] = {}
    refund_req_amount: int | None = None
    refund_req_id: str | None = None
    expected_merchant_id = str(link.causal_factors_json.get("merchant_id") or "MERCHANT_MOCK_01")
    if objective.code == "REFUND_REVIEW":
        refund_req_amount, refund_req_id = _extract_refund_request(case, link.causal_factors_json)
    if contract.version in {3, 4}:
        targets = link.causal_factors_json
        knowledge = load_knowledge(
            db, root, children, contract, targets.get("order_id"), targets.get("payment_id")
        )
        facts = dict(knowledge.facts)
        state = (
            close_knowledge(knowledge, children, previous.get("knowledge", {}), contract)
            if contract.reasoning_strategy
            else update_state(knowledge, children, previous.get("knowledge", {}))
        )
        if objective.code == "REFUND_REVIEW":
            from app.ai_core.adaptive_obligations import evaluate_payment
            from app.models.simulator import SimRefund

            ref_fact = facts.get(ShadowRead.REFUNDS)
            receipt_stale = False
            if ref_fact is not None and ref_fact.shared_attempt_id:
                pid = ref_fact.data.get("payment_id")
                receipt_count = ref_fact.data.get("refund_count")
                receipt_cov = ref_fact.data.get("coverage")
                if receipt_cov == "INCOMPLETE":
                    receipt_stale = True
                elif isinstance(pid, str) and pid:
                    db_refunds = list(
                        db.scalars(
                            select(SimRefund).where(
                                SimRefund.session_id == root.session_id,
                                SimRefund.payment_id == pid,
                            )
                        ).all()
                    )
                    if isinstance(receipt_count, int) and len(db_refunds) != receipt_count:
                        receipt_stale = True
                    else:
                        raw_refunds = [
                            {
                                "id": str(r.id),
                                "status": str(r.status or "").upper(),
                                "amount": int(r.amount or 0),
                                "requested_amount": int(r.requested_amount or r.amount or 0),
                                "completed_amount": int(r.completed_amount or 0),
                                "request_id": str(r.request_id or ""),
                                "payment_id": str(r.payment_id or ""),
                            }
                            for r in db_refunds
                        ]
                        updated_ref = ref_fact.model_copy(
                            update={"data": {**ref_fact.data, "refunds": raw_refunds}}
                        )
                        updated_ref._shared_attempt_id = ref_fact.shared_attempt_id
                        updated_ref._shared_use = ref_fact.shared_use
                        updated_ref._scope = getattr(ref_fact, "_scope", None)
                        facts[ShadowRead.REFUNDS] = updated_ref
            if receipt_stale:
                assessment = Evaluation(
                    (
                        DecisionObligation(
                            "refund_exposure",
                            "UNAVAILABLE",
                            required_for="ACTION",
                            reason_code="REFUND_RECEIPT_STALE_OR_INCOMPLETE",
                        ),
                    ),
                    "WAITING_EVIDENCE",
                    diagnosis_ready=False,
                    action_ready=False,
                )
            else:
                assessment = evaluate_payment(
                    facts,
                    refund_review=True,
                    requested_amount=refund_req_amount,
                    request_id=refund_req_id,
                    expected_merchant_id=expected_merchant_id,
                )
            if knowledge.conflicts:
                assessment = replace(
                    assessment,
                    obligations=assessment.obligations
                    + tuple(
                        DecisionObligation(
                            f"observation_{tool}", "CONFLICT", conflict_refs=tuple(refs)
                        )
                        for tool, refs in sorted(knowledge.conflicts.items())
                    ),
                    action_ready=False,
                    disposition="REVIEW_REQUIRED",
                )
        else:
            assessment = _assess_knowledge(objective, knowledge)
    else:
        facts = current_observations(
            db, root, children, contract.world_epoch, link.causal_factors_json
        )
        if objective.code == "REFUND_REVIEW":
            from app.ai_core.adaptive_obligations import evaluate_payment

            assessment = evaluate_payment(
                facts,
                refund_review=True,
                requested_amount=refund_req_amount,
                request_id=refund_req_id,
            )
        else:
            assessment = objective.evaluator(facts)
    step = assessment.trace()
    running = any(
        task.state in {AgentTaskState.ASSIGNED, AgentTaskState.IN_PROGRESS}
        for task in children.values()
    )
    settings = get_settings()
    dependencies = {
        name for capability in objective.capabilities for name in capability.task.depends_on
    }
    candidates = select_frontier(
        assessment,
        objective.capabilities,
        set(children),
        completed=frozenset(
            name
            for name, child in children.items()
            if name in dependencies and has_current_child_receipt(db, child, contract.world_epoch)
        ),
        reasoning=settings.gemini_gateway_enabled and settings.agent_specialist_b1_enabled,
        read_slots=max(
            0, min(settings.adaptive_parallel_read_slots, graph_limit(root) - len(children))
        ),
    )
    child_stops = {
        str((task.adaptive_receipt or {}).get("stop_reason")) for task in children.values()
    }
    resolution = None
    if knowledge is not None and contract.reasoning_strategy:
        resolution = assess_resolution(
            objective,
            contract,
            assessment,
            knowledge,
            state,
            children,
            model_available=_can_reason(children),
            read_capacity=not objective.residual_question
            or can_afford_followup(db, root, contract),
        )
        candidates = resolution.nodes
    elif knowledge is not None:
        candidates = egcr_frontier(
            objective.code,
            assessment,
            objective.capabilities,
            children,
            knowledge,
            state,
            reasoning=_can_reason(children),
        )
    proposed = None
    recovery_plan: list[dict[str, Any]] = []
    stop = (
        "REVIEW_REQUIRED"
        if resolution and resolution.mode in {ResolutionMode.REVIEW, ResolutionMode.REUSE}
        else assessment.disposition
    )
    if running:
        stop = "TASKS_PENDING"
    elif "DISPATCH_UNKNOWN" in child_stops:
        stop = "DISPATCH_UNKNOWN"
    elif "BUDGET_EXHAUSTED" in child_stops:
        stop = "BUDGET_EXHAUSTED"
    elif (
        assessment.action_ready
        and (resolution is None or resolution.mode == ResolutionMode.PROPOSE)
        and contract.commerce_source
    ):
        stop = "COMMERCE_RECOVERY_READY"
    elif assessment.action_ready and (
        resolution is None or resolution.mode == ResolutionMode.PROPOSE
    ):
        action_type = "REFUND_EXECUTE" if objective.code == "REFUND_REVIEW" else "ORDER_SYNC"
        skill = recovery_skills.DEFAULT_RECOVERY_SKILLS.resolve(
            objective.recovery_skill or "", action_type=action_type, source_mode="MOCK"
        )
        required_facts = {ShadowRead.ORDER, ShadowRead.PAYMENT, ShadowRead.REFUNDS}
        if skill is not None and access is not None and required_facts <= facts.keys():
            delivery = facts.get(ShadowRead.OPERATIONS)
            try:
                with db.begin_nested():
                    proposed = _publish_proposal(
                        db,
                        case,
                        RecoveryReceipt(
                            access,
                            facts[ShadowRead.ORDER],
                            facts[ShadowRead.PAYMENT],
                            facts[ShadowRead.REFUNDS],
                            delivery.data.get("webhook") if delivery else None,
                        ),
                        skill,
                        requested_amount=refund_req_amount,
                        request_id=refund_req_id,
                        merchant_id=expected_merchant_id,
                    )
            except PermissionError:
                stop = "WAITING_EVIDENCE"
            else:
                stop = "WAITING_APPROVAL"
                recovery_plan = _build_recovery_plan(
                    action_type=action_type,
                    proposal_id=proposed,
                    has_missing_delivery=bool(delivery is None or not delivery.data.get("webhook")),
                )
    elif candidates and len(children) + len(candidates) <= graph_limit(root):
        append_tasks(db, root, candidates)
        stop = "TASKS_QUEUED"
    elif "WAITING_CAPACITY" in child_stops:
        stop = "WAITING_CAPACITY"
    elif knowledge is not None and "CONTEXT_PACKET_OVERFLOW" in child_stops:
        stop = "CONTEXT_PACKET_OVERFLOW"
    elif knowledge is not None and child_stops & {"NO_PROGRESS", "EGCR_DELTA_REJECTED"}:
        stop = "REVIEW_REQUIRED" if assessment.disposition == "REVIEW_REQUIRED" else "NO_PROGRESS"
    refs = (
        [item.ref for item in knowledge.observations]
        if knowledge is not None
        else [fact.shared_attempt_id for fact in facts.values() if fact.shared_attempt_id]
    )
    trace = list(previous.get("selection_trace", []))
    trace.append(
        {
            "progress": step["progress"],
            "eligible": [c.name for c in candidates],
            "selected": [c.name for c in candidates] if stop == "TASKS_QUEUED" else [],
            "stop_reason": stop,
            **(
                {
                    "resolution": resolution.trace(),
                    "semantic_input": state["digest"],
                    "knowledge_mode": (
                        ResolutionMode.REUSE.value
                        if previous.get("knowledge", {}).get("digest") == state["digest"]
                        else ResolutionMode.RULE.value
                    ),
                }
                if resolution
                else {}
            ),
        }
    )
    root.evidence_refs = refs
    physical_reads_total = sum(
        int((task.adaptive_receipt or {}).get("physical_reads", 0)) for task in children.values()
    )
    logical_reads_total = sum(
        max(
            int((task.adaptive_receipt or {}).get("logical_reads", 0)),
            int((task.adaptive_receipt or {}).get("physical_reads", 0)),
            len((task.adaptive_receipt or {}).get("observations") or ()),
        )
        for task in children.values()
    )
    root.adaptive_receipt = {
        **step,
        "stop_reason": stop,
        "run_id": root.id,
        "proposal_id": proposed,
        "world_epoch": contract.world_epoch,
        "physical_reads": physical_reads_total,
        "logical_reads": logical_reads_total,
        "shared_reads_reused": max(0, logical_reads_total - physical_reads_total),
        "llm_calls": sum(
            int((task.adaptive_receipt or {}).get("model_calls", 0)) for task in children.values()
        ),
        "selection_trace": trace[-8:],
        **({"recovery_plan": recovery_plan} if recovery_plan else {}),
        **({"knowledge": state} if knowledge is not None else {}),
    }
    if resolution:
        # Prompt 22.0 Phase 9.2: Explicit 8-state Reasoning Lifecycle tracking
        reason_children = [
            (name, c)
            for name, c in children.items()
            if (c.adaptive_contract or {}).get("kind") == "REASON"
            or name.startswith("generalized_reason_r")
        ]
        gen_attempts = sum(
            int((c.adaptive_receipt or {}).get("model_calls", 0)) for _, c in reason_children
        )
        accepted_deltas = [
            (c.adaptive_receipt or {}).get("egcr_delta")
            for _, c in reason_children
            if (c.adaptive_receipt or {}).get("stop_reason") == "EGCR_ACCEPTED"
            and isinstance((c.adaptive_receipt or {}).get("egcr_delta"), dict)
        ]
        rejected_or_failed = [
            (c.adaptive_receipt or {}).get("stop_reason")
            for _, c in reason_children
            if (c.adaptive_receipt or {}).get("stop_reason")
            in {"DISPATCH_UNKNOWN", "EGCR_DELTA_REJECTED", "UNAVAILABLE", "WAITING_CAPACITY"}
        ]
        handoff_reads = [
            (name, c)
            for name, c in children.items()
            if name in {"history_check", "exposure_check"} and c.state == AgentTaskState.COMPLETED
        ]
        executed_handoff_names = {name for name, _ in handoff_reads}

        gen_hyps: list[dict[str, Any]] = []
        for d in accepted_deltas:
            if not isinstance(d, dict):
                continue
            gen_hyps.extend(d.get("generalized_hypotheses") or [])
            for hcode, hrefs in (d.get("hypotheses") or {}).items():
                gen_hyps.append(
                    {
                        "code": hcode,
                        "description": hcode,
                        "supporting_evidence_refs": hrefs,
                        "status": "PROPOSED",
                    }
                )
        if knowledge is not None and gen_hyps:
            gen_hyps = resolve_generalized_hypotheses(gen_hyps, knowledge, executed_handoff_names)

        new_evidence_acquired = sum(
            int((c.adaptive_receipt or {}).get("physical_reads", 0)) for _, c in handoff_reads
        )
        hyp_status_counts: dict[str, int] = {
            "PROPOSED": 0,
            "TESTING": 0,
            "SUPPORTED": 0,
            "CONTRADICTED": 0,
            "INCONCLUSIVE": 0,
        }
        for gh in gen_hyps:
            st_key = str(gh.get("status") or "PROPOSED").upper()
            hyp_status_counts[st_key] = hyp_status_counts.get(st_key, 0) + 1
        hypotheses_resolved = hyp_status_counts["SUPPORTED"] + hyp_status_counts["CONTRADICTED"]

        if (
            accepted_deltas
            and handoff_reads
            and (new_evidence_acquired > 0 or hypotheses_resolved > 0)
        ):
            lifecycle = "REASONING_EFFECT_VERIFIED"
        elif accepted_deltas:
            lifecycle = "RESPONSE_CONSUMED"
        elif rejected_or_failed and gen_attempts > 0:
            lifecycle = "PROVIDER_FAILED"
        elif gen_attempts > 0:
            lifecycle = "DISPATCHED"
        elif resolution.mode == ResolutionMode.REASON or reason_children:
            lifecycle = "ADMITTED"
        else:
            lifecycle = "NOT_ADMITTED"

        reasoning_metrics = {
            "reasoning_admitted": bool(resolution.mode == ResolutionMode.REASON or reason_children),
            "provider_dispatched": gen_attempts,
            "response_received": len(accepted_deltas)
            + sum(1 for r in rejected_or_failed if r == "EGCR_DELTA_REJECTED"),
            "response_validated": len(accepted_deltas),
            "response_consumed": len(accepted_deltas),
            "diagnostic_tool_executed": len(handoff_reads),
            "new_evidence_acquired": new_evidence_acquired,
            "hypotheses_generated": len(gen_hyps),
            "hypotheses_tested": hyp_status_counts["SUPPORTED"]
            + hyp_status_counts["CONTRADICTED"]
            + hyp_status_counts["INCONCLUSIVE"],
            "hypotheses_supported": hyp_status_counts["SUPPORTED"],
            "hypotheses_contradicted": hyp_status_counts["CONTRADICTED"],
            "hypotheses_inconclusive": hyp_status_counts["INCONCLUSIVE"],
            "hypothesis_resolved": hypotheses_resolved,
            "hypotheses_by_status": hyp_status_counts,
        }

        stop, evidence_gap_reason, missing_facts = _resolve_evidence_gap_disposition(
            stop=stop,
            generalized_enabled=settings.agent_generalized_reasoning_enabled,
            has_accepted_deltas=bool(accepted_deltas),
            gen_hyps=gen_hyps,
            hyp_status_counts=hyp_status_counts,
        )
        if evidence_gap_reason:
            case.state = CaseState.WAITING_EVIDENCE

        root.adaptive_receipt = {
            **root.adaptive_receipt,
            "stop_reason": stop,
            "strategy": contract.reasoning_strategy,
            "resolution": resolution.trace(),
            "reasoning_lifecycle": lifecycle,
            "reasoning_metrics": reasoning_metrics,
            "replanning_rounds": len(reason_children),
            "hypotheses_generated": len(gen_hyps),
            "hypotheses_resolved": hypotheses_resolved,
            "generalized_hypotheses": gen_hyps,
            "handoff_reads_completed": [name for name, _ in handoff_reads],
            "reasoning_suppressed_tasks": sum(
                (task.adaptive_receipt or {}).get("stop_reason") == "REASONING_SUPPRESSED"
                for task in children.values()
            ),
            **(
                {
                    "evidence_gap_reason": evidence_gap_reason,
                    "missing_facts": missing_facts,
                }
                if evidence_gap_reason
                else {}
            ),
        }
        _retain_vara_resources(db, root, children)
    if stop not in {"TASKS_PENDING", "TASKS_QUEUED"}:
        root.state = AgentTaskState.COMPLETED if stop == "NO_ACTION" else AgentTaskState.BLOCKED
        db.add(
            CaseEvent(
                id=f"EVT-{uuid4().hex}",
                case_id=case.id,
                session_id=case.session_id,
                type="ADAPTIVE_INVESTIGATION_FINISHED",
                payload_json=root.adaptive_receipt,
            )
        )
    return stop
