"""Supervisor integration for the authorized LOCAL_MOCK order-sync recovery skill."""

from __future__ import annotations

from dataclasses import asdict
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai_core.adaptive_coordinator import (
    AdaptiveShadowCoordinator,
    RecoveryReceipt,
    ShadowReport,
)
from app.ai_core.agents.runtime import AgentPlannerAdapter, ModelAgentPlannerAdapter
from app.ai_core.model_adapter import get_model_adapter
from app.ai_core.runtime import BoundedAgentRuntime
from app.ai_core.telemetry import assert_execution_fencing_in_txn, get_execution_context
from app.cases.state_machine import transition_case
from app.core.config import ModelMode, SourceMode, get_settings
from app.models import ActionProposal, Case, CaseEvent, IncidentCase
from app.models.enums import CaseState
from app.monitoring.detectors import DetectedAnomaly
from app.monitoring.recovery_planner import StructuredRecoveryPlan
from app.policy.contracts import RecoverySkillBinding
from app.policy.engine import PolicyEngine


def enabled_for_case(db: Session, case_id: str, session_id: str) -> bool:
    if (
        not get_settings().adaptive_coordinator_enabled
        or get_settings().source_mode is not SourceMode.MOCK
    ):
        return False
    case = db.get(Case, case_id)
    return (
        case is not None
        and case.session_id == session_id
        and case.source_system == "SIMULATOR"
        and case.source_binding_id is None
    )


def _publish_proposal(db: Session, case: Case, receipt: RecoveryReceipt) -> str:
    scope = receipt.access.scope
    if (
        not scope.incident_id
        or scope.case_id != case.id
        or scope.session_id != case.session_id
        or not receipt.access.pair_matches(
            db,
            receipt.order,
            receipt.payment,
            require_empty_refunds=True,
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
        reason="?i?u tra thanh to?n qua Coordinator",
        extra_payload={"run_id": scope.run_id},
    )
    records = [
        runtime._persist_tool_observation(case, 1, {}, result)[0]
        for result in (receipt.order, receipt.payment, receipt.refunds)
    ]
    proposal_ids: list[str] = []
    runtime._handle_propose_action(
        case=case,
        session_id=scope.session_id,
        run_id=scope.run_id,
        action_name="ORDER_SYNC",
        args={
            "order_id": scope.order_id,
            "payment_id": scope.payment_id,
            "amount": receipt.payment.data.get("amount"),
            "expected_order_version": receipt.order.data.get("version"),
        },
        decision_summary="??i so?t LOCAL_MOCK ?? b?ng ch?ng. Ch? ph? duy?t.",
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
) -> ShadowReport:
    """Run under the existing worker claim without starting a nested runtime loop."""
    ctx = get_execution_context()
    if ctx is None or ctx.session_id != session_id or not enabled_for_case(db, case_id, session_id):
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
    case_state = case.state
    linked = links[0] if len(links) == 1 else None
    incident_id = linked.incident_id if linked else ""
    targets = dict(linked.causal_factors_json) if linked else {}
    order_id = targets.get("order_id")
    payment_id = targets.get("payment_id")
    case_type = case.type
    db.rollback()
    report = ShadowReport(run_id=f"ADAPTIVE-{uuid4().hex}")
    if (
        isinstance(order_id, str)
        and isinstance(payment_id, str)
        and case_state in {"NEW", "WAITING_EVIDENCE"}
        and case_type in {"PAYMENT_DISPUTE", "PAYMENT_SYNC_MISMATCH", "REFUND_REQUEST"}
    ):
        # The persisted Case link supplies identity. This route hint carries no payment authority.
        delivery_gap = targets.get("error_code") == "ERR_DROPPED_WEBHOOK_SYNC"
        refund_goal = case_type == "REFUND_REQUEST"
        signal = DetectedAnomaly(
            "D02" if refund_goal else "D08" if delivery_gap else "D01",
            "REFUND_REVIEW"
            if refund_goal
            else "OPERATIONAL_DEGRADATION"
            if delivery_gap
            else "PAYMENT_SYNC_MISMATCH",
            "scoped-case",
            "CRITICAL" if delivery_gap else "HIGH",
            order_id,
            payment_id,
            {},
            [],
            "",
        )
        if planner is None and get_settings().model_mode == ModelMode.LLM_API:
            planner = ModelAgentPlannerAdapter(
                get_model_adapter(), max_retries_override=0, allow_fallback=False
            )
        report = AdaptiveShadowCoordinator(planner).run(
            case_id, incident_id, signal, delegate_operations=delegate_operations
        )
    else:
        report.trace.append({"stage": "support", "status": "NEEDS_SCOPED_PAYMENT_CASE"})
    with db.begin():
        assert_execution_fencing_in_txn(db, session_id=session_id)
        proposal_id = None
        if report.recovery is not None:
            try:
                with db.begin_nested():
                    case = db.get(Case, case_id)
                    if case is None:
                        raise PermissionError("ADAPTIVE_CASE_UNAVAILABLE")
                    proposal_id = _publish_proposal(db, case, report.recovery)
            except PermissionError:
                report.recovery = None
                report.recommendation = None
                report.obligations.clear()
                report.outcome = "WAITING_EVIDENCE"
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
