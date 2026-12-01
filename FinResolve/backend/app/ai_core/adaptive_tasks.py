"""Versioned checkpoints on AgentTask. SupervisorJob remains the lease owner."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.ai_core.shared_reads import digest
from app.ai_core.task_graph import ValidatedTaskGraph
from app.ai_core.telemetry import RuntimeExecutionContext, assert_execution_fencing_in_txn
from app.models import AgentTask, Case, IncidentCase
from app.models.enums import AgentTaskState


class InvestigationContract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    version: int = Field(default=1, ge=1, le=1)
    objective_code: str = Field(min_length=1, max_length=64)
    objective_revision: int = Field(ge=1)
    case_revision: int = Field(ge=1)
    world_epoch: int = Field(ge=1)
    link_id: str = Field(min_length=1, max_length=64)
    job_id: str = Field(min_length=1, max_length=64)
    material_identity: str = Field(pattern=r"^[a-f0-9]{64}$")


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
            case.version,
            contract.objective_code,
            contract.objective_revision,
            contract.material_identity,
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
    task.state = AgentTaskState.COMPLETED.value
