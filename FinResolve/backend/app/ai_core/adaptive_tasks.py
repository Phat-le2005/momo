"""Versioned checkpoints on AgentTask. SupervisorJob remains the lease owner."""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.ai_core.commerce_investigation import CommercePin
from app.ai_core.shared_reads import digest
from app.ai_core.task_graph import ValidatedTaskGraph
from app.ai_core.telemetry import RuntimeExecutionContext, assert_execution_fencing_in_txn
from app.models import (
    AgentTask,
    Case,
    IncidentCase,
    SharedReadAttempt,
    SharedReadConsumer,
    SimOrder,
    SimPayment,
    SimPaymentEvent,
    SimRefund,
)
from app.models.enums import AgentTaskState


class InvestigationContract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    version: int = Field(default=1, ge=1, le=4)
    reasoning_strategy: Literal["VARA_V1"] | None = None
    objective_code: str = Field(min_length=1, max_length=64)
    objective_revision: int = Field(ge=1)
    case_revision: int = Field(ge=1)
    world_epoch: int = Field(ge=1)
    link_id: str = Field(min_length=1, max_length=64)
    job_id: str = Field(min_length=1, max_length=64)
    material_identity: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    commerce_source: CommercePin | None = None
    dispatch_claim: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def strategy_scope(self) -> InvestigationContract:
        if self.reasoning_strategy is not None and self.version not in {3, 4}:
            raise ValueError("REASONING_STRATEGY_REQUIRES_EGCR")
        if (self.version == 4) != (self.commerce_source is not None):
            raise ValueError("INVESTIGATION_SOURCE_CONTRACT_MISMATCH")
        if self.commerce_source and (
            self.reasoning_strategy != "VARA_V1" or not self.source_revision
        ):
            raise ValueError("COMMERCE_REQUIRES_PINNED_ADMISSION")
        return self


def read_subject(session: str, epoch: int, incident: str | None, source: CommercePin | None) -> str:
    identity = ("g2-read-v1", session, epoch, incident)
    return digest((*identity, source.partition()) if source else identity)


def objective_input_digest(case: Case, link: IncidentCase) -> str:
    targets = link.causal_factors_json
    return digest(
        (
            case.type,
            link.id,
            link.incident_id,
            targets.get("order_id"),
            targets.get("payment_id"),
            targets.get("error_code") == "ERR_DROPPED_WEBHOOK_SYNC",
        )
    )


def source_revision(db: Session, case: Case, link: IncidentCase, *, version: int = 2) -> str:
    """Fingerprint trusted simulator state for wakeup only. Never supplies facts or tool results."""
    targets = link.causal_factors_json
    order_id, payment_id = targets.get("order_id"), targets.get("payment_id")
    order = db.execute(
        select(
            SimOrder.version,
            SimOrder.status,
            SimOrder.payment_status,
            SimOrder.grand_total,
            SimOrder.currency,
        ).where(
            SimOrder.session_id == case.session_id,
            SimOrder.id == order_id,
            SimOrder.source_mode == "MOCK",
        )
    ).one_or_none()
    payment = db.execute(
        select(
            SimPayment.status, SimPayment.amount, SimPayment.currency, SimPayment.verified_at
        ).where(
            SimPayment.session_id == case.session_id,
            SimPayment.id == payment_id,
            SimPayment.order_id == order_id,
            SimPayment.source_mode == "MOCK",
            SimPayment.provider == "LOCAL_MOCK",
        )
    ).one_or_none()
    candidates = (
        db.execute(
            select(SimPayment.id, SimPayment.status)
            .where(SimPayment.session_id == case.session_id, SimPayment.order_id == order_id)
            .order_by(SimPayment.id)
            .limit(2)
        ).all()
        if payment_id is None
        else []
    )
    refund_scope = SimRefund.order_id == order_id
    if payment_id is not None:
        refund_scope = or_(refund_scope, SimRefund.payment_id == payment_id)
    refund_summary = db.execute(
        select(SimRefund.status, func.count(), func.sum(SimRefund.amount))
        .where(
            SimRefund.session_id == case.session_id,
            refund_scope,
        )
        .group_by(SimRefund.status)
        .order_by(SimRefund.status)
    ).all()
    delivery_exists = (
        payment_id is not None
        and db.scalar(
            select(SimPaymentEvent.id)
            .where(
                SimPaymentEvent.session_id == case.session_id,
                SimPaymentEvent.payment_id == payment_id,
                SimPaymentEvent.event_type == "WEBHOOK_RECEIVED",
                SimPaymentEvent.source_mode == "MOCK",
                SimPaymentEvent.provider == "LOCAL_MOCK",
            )
            .limit(1)
        )
        is not None
    )
    material: tuple[object, ...] = ()
    if version == 3:
        timeline = (
            db.execute(
                select(
                    SimPaymentEvent.id,
                    SimPaymentEvent.event_type,
                    SimPaymentEvent.payment_id,
                    SimPaymentEvent.provider,
                    SimPaymentEvent.request_id,
                    SimPaymentEvent.created_at,
                    SimPaymentEvent.source_mode,
                )
                .where(
                    SimPaymentEvent.session_id == case.session_id,
                    SimPaymentEvent.payment_id == payment_id,
                )
                .order_by(SimPaymentEvent.id)
                .limit(13)
            ).all()
            if payment_id is not None
            else []
        )
        payment_fence = db.execute(
            select(SimPayment.result_code, SimPayment.provider_ref).where(
                SimPayment.session_id == case.session_id, SimPayment.id == payment_id
            )
        ).one_or_none()
        material = (
            "egcr-v1",
            [(*row[:5], row.created_at.isoformat(), row.source_mode) for row in timeline],
            tuple(payment_fence) if payment_fence else None,
        )
    return digest(
        (
            tuple(order) if order else None,
            (*payment[:3], payment.verified_at.isoformat() if payment.verified_at else None)
            if payment
            else None,
            [tuple(row) for row in candidates],
            [(row[0], row[1], int(row[2] or 0)) for row in refund_summary],
            delivery_exists,
            *material,
        )
    )


def claim_investigation(
    db: Session,
    ctx: RuntimeExecutionContext,
    case: Case,
    link: IncidentCase,
    contract: InvestigationContract,
) -> str | None:
    assert_execution_fencing_in_txn(db, session_id=case.session_id)
    key = digest(
        (
            case.session_id,
            ctx.world_epoch,
            case.id,
            case.version
            if contract.commerce_source is None
            else contract.commerce_source.occurrence,
            contract.objective_code,
            contract.objective_revision,
            contract.material_identity,
            contract.source_revision,
            *(() if contract.version == 1 else (contract.version,)),
        )
    )
    task_id = "ADP-" + key[:56]
    result = db.scalar(
        insert(AgentTask)
        .values(
            id=task_id,
            session_id=case.session_id,
            case_id=case.id,
            incident_id=link.incident_id,
            role="COORDINATOR",
            objective=contract.objective_code,
            state=AgentTaskState.IN_PROGRESS.value,
            allowed_tools=[],
            evidence_refs=[],
            handoff_json={},
            adaptive_contract=contract.model_dump(mode="json"),
        )
        .on_conflict_do_nothing(index_elements=[AgentTask.id])
        .returning(AgentTask.id)
    )
    if result is None:
        prior = db.get(AgentTask, task_id, with_for_update=True)
        if (
            prior is not None
            and prior.state == AgentTaskState.IN_PROGRESS.value
            and prior.adaptive_contract is not None
            and not prior.handoff_json.get("children")
            and prior.adaptive_contract.get("job_id") == ctx.job_id
            and prior.adaptive_contract.get("dispatch_claim") != ctx.claim_token
        ):
            prior.state = AgentTaskState.BLOCKED.value
            prior.adaptive_receipt = {"stop_reason": "DISPATCH_UNKNOWN"}
    # No implicit replay after a crash with an uncertain dispatch. Existing
    # attempts remain charged and the prior task remains available for review.
    return result


def _lock_investigation(db: Session, task_id: str, ctx: RuntimeExecutionContext) -> AgentTask:
    assert_execution_fencing_in_txn(db, session_id=ctx.session_id)
    task = db.get(AgentTask, task_id, with_for_update=True, populate_existing=True)
    if (
        task is None
        or task.session_id != ctx.session_id
        or task.state != AgentTaskState.IN_PROGRESS.value
        or task.adaptive_contract is None
        or task.adaptive_contract.get("job_id") != ctx.job_id
        or task.adaptive_contract.get("world_epoch") != ctx.world_epoch
    ):
        raise PermissionError("ADAPTIVE_TASK_RECEIPT_FENCED")
    return task


def checkpoint_read_plan(
    db: Session, task_id: str, ctx: RuntimeExecutionContext, graph: ValidatedTaskGraph
) -> None:
    task = _lock_investigation(db, task_id, ctx)
    if task.handoff_json:
        raise PermissionError("ADAPTIVE_READ_PLAN_ALREADY_CHECKPOINTED")
    task.handoff_json = {
        "kind": "B1_READ_PLAN",
        "version": 1,
        "nodes": [
            {"id": node.task_id, "tool": node.tool_name, "depends_on": node.depends_on}
            for node in (graph.tasks_by_id[node_id] for node_id in graph.topological_order)
        ],
    }


def complete_investigation(
    db: Session,
    task_id: str,
    ctx: RuntimeExecutionContext,
    receipt: dict[str, object],
    evidence_refs: list[str],
) -> None:
    task = _lock_investigation(db, task_id, ctx)
    task.adaptive_receipt = receipt
    task.evidence_refs = evidence_refs
    task.state = (
        AgentTaskState.COMPLETED.value
        if receipt.get("stop_reason") in {"NO_ACTION", "WATCH_ONLY"}
        else AgentTaskState.BLOCKED.value
    )


def record_verified_recovery(
    db: Session,
    session_id: str,
    case_id: str,
    proposal_id: str,
    *,
    verdict: Literal["VERIFIED_RECOVERY", "RECOVERY_REVIEW_REQUIRED"] = "VERIFIED_RECOVERY",
) -> None:
    tasks = db.scalars(
        select(AgentTask)
        .where(
            AgentTask.session_id == session_id,
            AgentTask.case_id == case_id,
            AgentTask.role == "COORDINATOR",
            AgentTask.state == AgentTaskState.BLOCKED,
            AgentTask.adaptive_receipt["proposal_id"].as_string() == proposal_id,
            AgentTask.adaptive_receipt["stop_reason"].as_string() == "WAITING_APPROVAL",
        )
        .with_for_update()
    )
    for task in tasks:
        if verdict == "VERIFIED_RECOVERY":
            task.state = AgentTaskState.COMPLETED
        task.adaptive_receipt = {
            **(task.adaptive_receipt or {}),
            "stop_reason": verdict,
            "action_ready": False,
        }


class CooperativeRead(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    role: str = Field(min_length=1, max_length=32)
    kind: Literal["READ", "REASON"] = "READ"
    tool: str = Field(min_length=1, max_length=64)
    alternative: str | None = None
    capability_version: int = Field(default=1, ge=1)
    admission_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    obligation: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_]{1,48}$")
    agent_id: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{2,63}$")
    depends_on: tuple[str, ...] = ()
    when: Literal["ALWAYS", "CONFLICT", "CONSISTENT"] = "ALWAYS"

    @model_validator(mode="after")
    def validate_reasoning(self) -> CooperativeRead:
        if self.kind == "READ" and (
            self.alternative is not None
            or self.agent_id is not None
            or self.admission_id is not None
        ):
            raise ValueError("READ_TASK_HAS_REASONING_OPTIONS")
        if self.alternative == self.tool or (self.when != "ALWAYS" and not self.depends_on):
            raise ValueError("INVALID_TASK_CONDITION")
        return self

    @property
    def tools(self) -> tuple[str, ...]:
        return (self.tool, self.alternative) if self.alternative else (self.tool,)


def plan_order(
    nodes: tuple[CooperativeRead, ...], *, limit: int = 6
) -> tuple[CooperativeRead, ...]:
    indexed = {node.name: node for node in nodes}
    if not nodes or len(nodes) > limit or len(indexed) != len(nodes):
        raise ValueError("ADAPTIVE_TASK_PLAN_SIZE")
    todo = dict(indexed)
    ordered: list[CooperativeRead] = []
    done: set[str] = set()
    while todo:
        ready = [node for node in todo.values() if set(node.depends_on) <= done]
        if not ready:
            raise ValueError("ADAPTIVE_TASK_DEPENDENCY_INVALID")
        for node in ready:
            ordered.append(node)
            done.add(node.name)
            del todo[node.name]
    return tuple(ordered)


def graph_limit(root: AgentTask) -> int:
    return 8 if (root.adaptive_contract or {}).get("version") in {3, 4} else 6


def child_tasks(db: Session, root: AgentTask) -> dict[str, AgentTask]:
    ids = root.handoff_json.get("children", {})
    if not isinstance(ids, dict) or len(ids) > graph_limit(root):
        raise PermissionError("ADAPTIVE_TASK_GRAPH_INVALID")
    children: dict[str, AgentTask] = {}
    for name, task_id in ids.items():
        child = db.get(AgentTask, task_id, with_for_update=True, populate_existing=True)
        if (
            child is None
            or child.session_id != root.session_id
            or child.case_id != root.case_id
            or child.incident_id != root.incident_id
            or (child.adaptive_contract or {}).get("root_id") != root.id
        ):
            raise PermissionError("ADAPTIVE_TASK_GRAPH_CHILD_INVALID")
        children[name] = child
    return children


def has_current_child_receipt(db: Session, child: AgentTask, epoch: int) -> bool:
    """Reuse canonical physical links only for the authorized task's own Case/run."""
    receipt = child.adaptive_receipt or {}
    run_id = receipt.get("run_id")
    if child.state != AgentTaskState.COMPLETED or not run_id or not child.evidence_refs:
        return False
    if len(child.evidence_refs) != len(set(child.evidence_refs)):
        return False
    root = db.get(AgentTask, (child.adaptive_contract or {}).get("root_id"))
    source = (
        InvestigationContract.model_validate(root.adaptive_contract).commerce_source
        if root and (root.adaptive_contract or {}).get("version") == 4
        else None
    )
    subject = read_subject(child.session_id, epoch, child.incident_id, source)
    return len(
        set(
            db.scalars(
                select(SharedReadAttempt.id)
                .join(SharedReadConsumer, SharedReadConsumer.attempt_id == SharedReadAttempt.id)
                .where(
                    SharedReadAttempt.id.in_(child.evidence_refs),
                    SharedReadAttempt.subject_key == subject,
                    SharedReadAttempt.session_id == child.session_id,
                    SharedReadAttempt.state == "COMPLETE",
                    SharedReadAttempt.result_json["observation_kind"].as_string()
                    == "OBSERVED_FACT",
                    SharedReadAttempt.result_json["tool_name"].as_string().in_(child.allowed_tools),
                    SharedReadConsumer.case_id == child.case_id,
                    SharedReadConsumer.subject_key == subject,
                    SharedReadConsumer.use_kind == "PHYSICAL",
                    SharedReadConsumer.run_id == run_id,
                )
            )
        )
    ) == len(child.evidence_refs)


def queue_ready_children(db: Session, root: AgentTask, children: dict[str, AgentTask]) -> None:
    from app.supervisor.service import enqueue_adaptive_task_job

    for child in children.values():
        record = child.adaptive_contract or {}
        if child.state != AgentTaskState.ASSIGNED.value or record.get("job_id") is not None:
            continue
        node = CooperativeRead.model_validate_json(json.dumps(record["node"]))
        deps = node.depends_on
        if any(children[dep].state == AgentTaskState.BLOCKED.value for dep in deps):
            child.state = AgentTaskState.BLOCKED.value
            child.adaptive_receipt = {"stop_reason": "DEPENDENCY_UNAVAILABLE"}
            continue
        if all(children[dep].state == AgentTaskState.COMPLETED.value for dep in deps):
            if any(
                (children[dep].adaptive_receipt or {}).get("stop_reason") == "NOT_APPLICABLE"
                for dep in deps
            ):
                child.state = AgentTaskState.COMPLETED
                child.adaptive_receipt = {"stop_reason": "NOT_APPLICABLE"}
                continue
            if node.when != "ALWAYS":
                conflict = any(
                    (children[dep].adaptive_receipt or {}).get("conflict") is True for dep in deps
                )
                if conflict != (node.when == "CONFLICT"):
                    child.state = AgentTaskState.COMPLETED
                    child.adaptive_receipt = {"stop_reason": "NOT_APPLICABLE"}
                    continue
            job = enqueue_adaptive_task_job(db, root.session_id, root.case_id or "", child.id)
            child.adaptive_contract = {**record, "job_id": job.id}


def recorded_generations(db: Session, session_id: str, run_id: object) -> int:
    from app.models.gemini import GeminiAttempt

    if not isinstance(run_id, str):
        return 0
    return (
        db.scalar(
            select(func.count())
            .select_from(GeminiAttempt)
            .where(
                GeminiAttempt.budget_session_id == session_id,
                GeminiAttempt.budget_task_id == run_id,
                GeminiAttempt.kind == "GENERATE",
                GeminiAttempt.status.in_(("SUCCESS", "FAILED", "UNKNOWN")),
            )
        )
        or 0
    )


def retire_adaptive_job(
    db: Session, task_id: str, job_id: str, session_id: str, reason: str
) -> None:
    child = db.get(AgentTask, task_id)
    record = child.adaptive_contract if child is not None else None
    if (
        not record
        or record.get("job_id") != job_id
        or child is None
        or child.session_id != session_id
    ):
        return
    root = db.get(AgentTask, record.get("root_id"), with_for_update=True, populate_existing=True)
    if root is None or root.session_id != session_id or root.state != AgentTaskState.IN_PROGRESS:
        return
    children = child_tasks(db, root)
    if task_id not in {item.id for item in children.values()}:
        return
    for item in children.values():
        if item.state == AgentTaskState.ASSIGNED or item.id == task_id:
            if item.state != AgentTaskState.COMPLETED:
                item.state = AgentTaskState.BLOCKED
                item.adaptive_receipt = {"stop_reason": reason}
                item.evidence_refs = []
    root.state = AgentTaskState.BLOCKED
    previous = root.adaptive_receipt or {}
    root.adaptive_receipt = {**previous, "stop_reason": reason}
    if (root.adaptive_contract or {}).get("version") in {3, 4}:
        run_id = child.handoff_json.get("model_run_id")
        attempts = recorded_generations(db, session_id, run_id)
        child.adaptive_receipt = {**(child.adaptive_receipt or {}), "model_calls": attempts or 0}
        root.adaptive_receipt = {
            **root.adaptive_receipt,
            "llm_calls": sum(
                int((item.adaptive_receipt or {}).get("model_calls", 0))
                for item in children.values()
            ),
            "action_ready": False,
            "knowledge": {**previous.get("knowledge", {}), "validity": "STALE"},
        }
        if (root.adaptive_contract or {}).get("reasoning_strategy"):
            from app.ai_core.reasoning_admission import resource_counts

            resources = resource_counts(db, root, children)
            root.adaptive_receipt = {
                **root.adaptive_receipt,
                "resources": resources,
                "llm_calls": resources["generate_attempts"],
                "physical_reads": resources["physical_reads"],
                "logical_reads": resources["logical_charged"],
            }


def checkpoint_tasks(
    db: Session, task_id: str, ctx: RuntimeExecutionContext, nodes: tuple[CooperativeRead, ...]
) -> None:
    root_task = _lock_investigation(db, task_id, ctx)
    append_tasks(db, root_task, nodes)


def append_tasks(db: Session, root_task: AgentTask, nodes: tuple[CooperativeRead, ...]) -> None:
    from app.ai_core.shadow_safety import ShadowRead, ShadowRole, permits_shadow_read

    if any(
        not permits_shadow_read(ShadowRole(node.role), ShadowRead(tool))
        for node in nodes
        for tool in node.tools
    ):
        raise PermissionError("ADAPTIVE_TASK_GRANT_INVALID")
    db.flush()
    children = child_tasks(db, root_task)
    previous = tuple(
        CooperativeRead.model_validate_json(json.dumps((child.adaptive_contract or {})["node"]))
        for child in children.values()
    )
    planned = plan_order(previous + nodes, limit=graph_limit(root_task))
    for node in planned:
        if node.name in children:
            continue
        key = (root_task.id, node.name)
        node_id = (
            "ADN-"
            + digest((*key, node.capability_version, node.obligation) if node.obligation else key)[
                :56
            ]
        )
        child = AgentTask(
            id=node_id,
            session_id=root_task.session_id,
            case_id=root_task.case_id,
            incident_id=root_task.incident_id,
            role=node.role,
            objective=root_task.objective,
            state=AgentTaskState.ASSIGNED.value,
            allowed_tools=list(node.tools),
            evidence_refs=[],
            handoff_json={},
            adaptive_contract={
                "kind": "COOPERATIVE_TASK",
                "root_id": root_task.id,
                "job_id": None,
                "node": node.model_dump(),
                "dispatch_claim": None,
            },
        )
        db.add(child)
        children[node.name] = child
    root_task.handoff_json = {
        "kind": "COOPERATIVE_READ_GRAPH",
        "children": {name: child.id for name, child in children.items()},
    }
    db.flush()
    queue_ready_children(db, root_task, children)
