"""Supervisor integration for the authorized LOCAL_MOCK order-sync recovery skill."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai_core.adaptive_coordinator import (
    AdaptiveShadowCoordinator,
    RecoveryReceipt,
    ShadowReport,
)
from app.ai_core.adaptive_objectives import DEFAULT_OBJECTIVES, ObjectiveRegistry
from app.ai_core.adaptive_tasks import (
    CooperativeRead,
    InvestigationContract,
    checkpoint_read_plan,
    checkpoint_tasks,
    child_tasks,
    claim_investigation,
    complete_investigation,
    has_current_child_receipt,
    objective_input_digest,
    queue_ready_children,
    source_revision,
)
from app.ai_core.agents.budget import DeadlineController
from app.ai_core.agents.registry import AgentRegistry
from app.ai_core.agents.runtime import AgentPlannerAdapter, ModelAgentPlannerAdapter
from app.ai_core.model_adapter import get_model_adapter
from app.ai_core.runtime import BoundedAgentRuntime
from app.ai_core.shadow_safety import ShadowAccess, ShadowRead, ShadowRole
from app.ai_core.task_graph import ValidatedTaskGraph
from app.ai_core.telemetry import assert_execution_fencing_in_txn, get_execution_context
from app.cases.state_machine import transition_case
from app.core.config import ModelMode, SourceMode, get_settings
from app.models import ActionProposal, AgentTask, Case, CaseEvent, IncidentCase
from app.models.enums import AgentTaskState, CaseState
from app.monitoring.recovery_planner import StructuredRecoveryPlan
from app.policy import recovery_skills
from app.policy.contracts import RecoverySkillBinding
from app.policy.engine import PolicyEngine
from app.policy.recovery_skills import RecoverySkill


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
        or case.source_system != "SIMULATOR"
        or case.source_binding_id is not None
        or case.state not in {"NEW", "WAITING_EVIDENCE"}
    ):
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
        )
    )


def _publish_proposal(
    db: Session, case: Case, receipt: RecoveryReceipt, skill: RecoverySkill
) -> str:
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
        action_name=skill.action_type,
        args=skill.proposal_arguments(
            order_id=scope.order_id,
            payment_id=scope.payment_id or "",
            amount=receipt.payment.data.get("amount"),
            order_version=receipt.order.data.get("version"),
        ),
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
    objective = (objectives or DEFAULT_OBJECTIVES).resolve(case, targets)
    if (
        objective is None
        or not isinstance(order_id, str)
        or (payment_id is not None and not isinstance(payment_id, str))
    ):
        raise PermissionError("ADAPTIVE_OBJECTIVE_UNAVAILABLE")
    contract = InvestigationContract(
        objective_code=objective.code,
        objective_revision=objective.version,
        case_revision=case.version,
        world_epoch=ctx.world_epoch,
        link_id=linked.id,
        job_id=ctx.job_id,
        dispatch_claim=ctx.claim_token,
        material_identity=objective_input_digest(case, linked),
        source_revision=source_revision(db, case, linked),
    )
    task_id = claim_investigation(db, ctx, case, linked, contract)
    if task_id is None:
        db.commit()
        return ShadowReport(run_id=f"ADAPTIVE-{uuid4().hex}", outcome="PRIOR_TASK_REVIEW_REQUIRED")
    if get_settings().agent_specialist_b1_enabled and objective.task_generator is not None:
        checkpoint_tasks(db, task_id, ctx, objective.task_generator(case, targets))
        db.commit()
        return ShadowReport(run_id=task_id, outcome="COOPERATIVE_TASKS_QUEUED")
    db.commit()
    if planner is None and get_settings().model_mode == ModelMode.LLM_API:
        planner = ModelAgentPlannerAdapter(
            get_model_adapter(), max_retries_override=0, allow_fallback=False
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
            not contract.source_revision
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
        revision = source_revision(db, case, link)
        saved = task.adaptive_receipt or {}
        if revision in {contract.source_revision, saved.get("continued_at_revision")}:
            continue
        job = enqueue_case_investigation_job(db, session_id=task.session_id, case_id=case.id)
        task.adaptive_receipt = {
            **saved,
            "continued_at_revision": revision,
            "continuation_job_id": job.id,
        }
        queued += 1
    return queued


def run_cooperative_task(
    db: Session, task_id: str, case_id: str, *, objectives: ObjectiveRegistry | None = None
) -> tuple[str, str]:
    """Run one queued read quantum. Child jobs share the existing incident read admission."""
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
            case is not None
            and link is not None
            and link.case_id == case_id
            and link.incident_id == root.incident_id
            and link.session_id == ctx.session_id
            and contract.world_epoch == ctx.world_epoch
            and case.version == contract.case_revision
            and case.source_system == "SIMULATOR"
            and case.source_binding_id is None
            and objective_input_digest(case, link) == contract.material_identity
            and source_revision(db, case, link) == contract.source_revision
        )

    def settle(
        root: AgentTask,
        child: AgentTask,
        siblings: dict[str, AgentTask],
        contract: InvestigationContract,
        result: str,
        refs: list[str],
        read_run_id: str | None = None,
    ) -> None:
        read_succeeded = result in {"OBSERVED", "REFUND_OBSERVED_EMPTY", "REFUND_OBSERVED_PRESENT"}
        child.state = AgentTaskState.COMPLETED if read_succeeded else AgentTaskState.BLOCKED
        child.adaptive_receipt = {"stop_reason": result, "run_id": read_run_id}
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
                    "stage": "read",
                    "role": child.role,
                    "tool": child.allowed_tools[0],
                    "status": result,
                    "physical": bool(refs),
                    "task_id": child.id,
                },
            )
        )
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
        if final not in {"NO_ACTION", "WAITING_EVIDENCE", "REVIEW_REQUIRED"}:
            raise ValueError("ADAPTIVE_EVALUATOR_DISPOSITION")
        if any(
            not has_current_child_receipt(db, item, ctx.world_epoch) for item in siblings.values()
        ):
            final = "WAITING_EVIDENCE"
        root.state = AgentTaskState.COMPLETED if final == "NO_ACTION" else AgentTaskState.BLOCKED
        root.adaptive_receipt = {
            "stop_reason": final,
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
                    "llm_calls": 0,
                    "children": len(siblings),
                },
            )
        )

    with db.begin():
        root, child, siblings, contract = load()
        record = child.adaptive_contract or {}
        if child.state in {AgentTaskState.COMPLETED, AgentTaskState.BLOCKED}:
            return task_id, "ALREADY_SETTLED"
        objective = registry.lookup(contract.objective_code, contract.objective_revision)
        if (
            objective is None
            or not get_settings().adaptive_coordinator_enabled
            or not get_settings().agent_specialist_b1_enabled
            or get_settings().source_mode is not SourceMode.MOCK
            or not current(root, contract)
        ):
            settle(root, child, siblings, contract, "SUPERSEDED", [])
            return task_id, "SUPERSEDED"
        if child.state == AgentTaskState.IN_PROGRESS:
            settle(root, child, siblings, contract, "DISPATCH_UNKNOWN", [])
            return task_id, "DISPATCH_UNKNOWN"
        spec = CooperativeRead.model_validate_json(json.dumps(record["node"]))
        if not all(
            has_current_child_receipt(db, siblings[name], ctx.world_epoch)
            for name in spec.depends_on
        ):
            settle(root, child, siblings, contract, "DEPENDENCY_UNAVAILABLE", [])
            return task_id, "DEPENDENCY_UNAVAILABLE"
        child.state = AgentTaskState.IN_PROGRESS
        child.adaptive_contract = {**record, "dispatch_claim": ctx.claim_token}
        incident_id = root.incident_id or ""

    access = ShadowAccess(case_id, incident_id, DeadlineController(20))
    read = ShadowRead(spec.tool)
    response = access.read(ShadowRole(spec.role), read)
    result = next((node.tool_result for node in response.task_outcomes), None)
    status = "OBSERVED" if access.fact(read, result) else "UNAVAILABLE"
    if status == "OBSERVED" and read == ShadowRead.REFUNDS and result is not None:
        refunds = result.data.get("refunds")
        if result.data.get("payment_found") is True and isinstance(refunds, list):
            status = "REFUND_OBSERVED_PRESENT" if refunds else "REFUND_OBSERVED_EMPTY"
        else:
            status = "UNAVAILABLE"
    if result is not None and result.data.get("error_code") == "SHARED_LOGICAL_READ_LIMIT":
        status = "BUDGET_EXHAUSTED"
    refs = (
        [result.shared_attempt_id]
        if status in {"OBSERVED", "REFUND_OBSERVED_PRESENT", "REFUND_OBSERVED_EMPTY"}
        and result
        and result.shared_attempt_id
        else []
    )
    with db.begin():
        root, child, siblings, contract = load()
        if not current(root, contract):
            status, refs = "SUPERSEDED", []
        if (child.adaptive_contract or {}).get("dispatch_claim") != ctx.claim_token:
            raise PermissionError("ADAPTIVE_TASK_RESULT_FENCED")
        settle(root, child, siblings, contract, status, refs, access.scope.run_id)
    return access.scope.run_id, status
