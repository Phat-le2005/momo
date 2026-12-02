"""Read-only Incident & Taskforce APIs plus scenario seeding/correlation routes (Prompt 05)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.core.rate_limit import enforce_ai_investigation_rate_limit
from app.core.session import get_current_session
from app.db.session import get_db
from app.incidents.adaptive_routing import incident_route
from app.incidents.capabilities import CapabilityRegistry
from app.incidents.correlator import (
    IncidentCorrelator,
    sanitize_no_oracle_leak,
    seed_incident_taskforce_scenario,
)
from app.incidents.taskforce import TaskforceManager
from app.models.cases import Case
from app.models.incidents import AgentTask, Incident
from app.models.session import DemoSession
from app.schemas.incidents import (
    AgentTaskItemResponse,
    IncidentCaseItemResponse,
    IncidentDetailResponse,
    IncidentListResponse,
    IncidentSummaryResponse,
    RoleCapabilityResponse,
    SeededIncidentScenarioResponse,
    SeedIncidentScenarioRequest,
)

router = APIRouter(prefix="/incidents", tags=["incidents"])


@router.post("/{incident_id}/taskforce", response_model=list[AgentTaskItemResponse])
def run_incident_taskforce(
    incident_id: str,
    response: Response,
    execution_mode: Literal["SEQUENTIAL", "PARALLEL"] | None = None,
    resume_run_id: Annotated[str | None, Query(pattern=r"^RUN-TF-[0-9a-f]{20}$")] = None,
    _rate_limit: None = Depends(enforce_ai_investigation_rate_limit),
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> list[AgentTaskItemResponse]:
    from app.ai_core.telemetry import BudgetExhaustedError
    from app.supervisor.service import session_budget_context

    incident = db.scalar(
        select(Incident).where(
            Incident.id == incident_id,
            Incident.session_id == current_session.id,
        )
    )
    if incident is None:
        raise AppError(ErrorCode.NOT_FOUND, "Incident không tồn tại trong phiên.", status_code=404)
    route = incident_route(db, incident.id, current_session.id, enqueue=resume_run_id is None)
    if not route.legacy:
        db.commit()
        if resume_run_id is not None:
            raise AppError(
                ErrorCode.CONFLICT, "Adaptive routing owns this incident.", status_code=409
            )
        response.headers["X-Incident-Route"] = route.owner
        if route.jobs:
            response.status_code = status.HTTP_202_ACCEPTED
        tasks = db.scalars(
            select(AgentTask)
            .where(
                AgentTask.incident_id == incident.id,
                AgentTask.session_id == current_session.id,
                AgentTask.adaptive_contract.is_not(None),
            )
            .order_by(AgentTask.created_at)
        ).all()
        return [_to_task_response(task) for task in tasks]
    try:
        with session_budget_context(current_session.id, subject=incident.id):
            manager = TaskforceManager(db, current_session.id, execution_mode=execution_mode)
            tasks = manager.assign_and_run_taskforce(
                incident,
                force_rerun=True,
                resume_run_id=resume_run_id,
            )
    except BudgetExhaustedError as exc:
        raise AppError(
            ErrorCode.RATE_LIMITED, "Đã hết ngân sách AI của phiên.", status_code=429
        ) from exc
    return [_to_task_response(task) for task in tasks]


def _build_capabilities_catalog() -> list[RoleCapabilityResponse]:
    return [
        RoleCapabilityResponse(
            role=spec.role,
            title_vi=spec.title_vi,
            responsibility_vi=spec.responsibility_vi,
            allowed_read_tools=sorted(spec.allowed_read_tools),
            can_propose_actions=spec.can_propose_actions,
            can_execute_writes=spec.can_execute_writes,
        )
        for spec in CapabilityRegistry.list_specs()
    ]


def _to_task_response(task: AgentTask) -> AgentTaskItemResponse:
    receipt = task.adaptive_receipt or {}
    knowledge = receipt.get("knowledge")
    summary = None
    if isinstance(knowledge, dict):
        summary = {
            "revision": knowledge.get("revision"),
            "validity": knowledge.get("validity", "CURRENT_AT_SETTLEMENT"),
            "fact_count": len(knowledge.get("facts", [])),
            "hypotheses": {
                code: item["state"] for code, item in knowledge.get("hypotheses", {}).items()
            },
            "finding_codes": sorted(knowledge.get("findings", {})),
            "delivery_outcome": knowledge.get("delivery_outcome"),
            "processing": knowledge.get("processing"),
            "stop_reason": receipt.get("stop_reason"),
            **(
                {
                    "strategy": receipt["strategy"],
                    "action_readiness": receipt.get("resolution", {}).get("action_readiness"),
                    "resolution_mode": receipt.get("resolution", {}).get("mode"),
                    "resolution_reason": receipt.get("resolution", {}).get("reason"),
                }
                if receipt.get("strategy")
                else {}
            ),
        }
    return AgentTaskItemResponse(
        id=task.id,
        incident_id=task.incident_id,
        case_id=task.case_id,
        role=task.role,
        objective=task.objective,
        state=task.state,
        allowed_tools=list(task.allowed_tools or []),
        evidence_refs=list(task.evidence_refs or []),
        handoff_json=sanitize_no_oracle_leak(dict(task.handoff_json or {})),
        diagnostic_summary=summary,
        created_at=task.created_at,
        updated_at=task.updated_at,
    )


def _active_incident_tasks(tasks: list[AgentTask] | None) -> list[AgentTask]:
    """Return latest non-superseded tasks for an Incident (falling back to all if none active)."""
    all_tasks = list(tasks or [])
    active = [t for t in all_tasks if not (t.handoff_json or {}).get("superseded")]
    return active if active else all_tasks


def _to_incident_detail_response(db: Session, incident: Incident) -> IncidentDetailResponse:
    settings = get_settings()
    case_ids = [ic.case_id for ic in (incident.incident_cases or [])]
    cases_by_id: dict[str, Case] = {}
    if case_ids:
        loaded_cases = list(
            db.scalars(
                select(Case).where(
                    Case.session_id == incident.session_id,
                    Case.id.in_(case_ids),
                )
            ).all()
        )
        cases_by_id = {c.id: c for c in loaded_cases}

    linked_items: list[IncidentCaseItemResponse] = []
    for ic in incident.incident_cases or []:
        c_obj = cases_by_id.get(ic.case_id)
        linked_items.append(
            IncidentCaseItemResponse(
                id=ic.id,
                incident_id=ic.incident_id,
                case_id=ic.case_id,
                case_state=c_obj.state if c_obj is not None else "NEW",
                case_version=c_obj.version if c_obj is not None else 1,
                link_reason=ic.link_reason,
                shared_evidence_refs=list(ic.shared_evidence_refs or []),
                causal_factors_json=sanitize_no_oracle_leak(dict(ic.causal_factors_json or {})),
                is_auto_resolved=False,
                created_at=ic.created_at,
            )
        )

    safe_factors = sanitize_no_oracle_leak(dict(incident.shared_factors_json or {}))
    rejected = list(safe_factors.get("rejected_lookalikes") or [])
    llm_validated = bool(safe_factors.get("llm_output_validated", False))
    tf_mode = str(safe_factors.get("taskforce_execution_mode") or "DETERMINISTIC_TASKFORCE_RULES")
    active_tasks = _active_incident_tasks(incident.tasks)
    egcr_roots = [
        task
        for task in active_tasks
        if task.role == "COORDINATOR" and (task.adaptive_contract or {}).get("version") == 3
    ]
    if egcr_roots:
        llm_validated = any(
            (task.adaptive_receipt or {}).get("llm_calls", 0) > 0 for task in egcr_roots
        )
        tf_mode = "EGCR_MANAGED_REASONING" if llm_validated else "EGCR_DETERMINISTIC"

    return IncidentDetailResponse(
        id=incident.id,
        session_id=incident.session_id,
        source_mode="MOCK",
        model_mode="LLM_API" if llm_validated else "DEMO_RULES",
        configured_model_mode=settings.model_mode.value,
        taskforce_execution_mode=tf_mode,
        llm_invoked=llm_validated,
        title=incident.title,
        hypothesis=incident.hypothesis,
        status=incident.status,
        correlation_key=incident.correlation_key,
        correlation_trace=incident.correlation_trace,
        confidence=incident.confidence,
        shared_factors_json=safe_factors,
        evidence_refs=list(incident.evidence_refs or []),
        linked_cases=linked_items,
        assigned_tasks=[_to_task_response(t) for t in active_tasks],
        rejected_lookalikes=rejected,
        created_at=incident.created_at,
        updated_at=incident.updated_at,
    )


@router.get(
    "",
    response_model=IncidentListResponse,
    summary="List session-scoped correlated Incidents and Taskforce role capabilities",
)
def list_incidents(
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> IncidentListResponse:
    settings = get_settings()
    incidents = list(
        db.scalars(
            select(Incident)
            .options(
                selectinload(Incident.incident_cases),
                selectinload(Incident.tasks),
            )
            .where(Incident.session_id == current_session.id)
            .order_by(Incident.created_at.desc())
        ).all()
    )

    items = [
        IncidentSummaryResponse(
            id=inc.id,
            session_id=inc.session_id,
            title=inc.title,
            hypothesis=inc.hypothesis,
            status=inc.status,
            correlation_key=inc.correlation_key,
            correlation_trace=inc.correlation_trace,
            linked_cases_count=len(inc.incident_cases or []),
            assigned_tasks_count=len(_active_incident_tasks(inc.tasks)),
            confidence=inc.confidence,
            shared_factors_json=sanitize_no_oracle_leak(dict(inc.shared_factors_json or {})),
            evidence_refs=list(inc.evidence_refs or []),
            created_at=inc.created_at,
            updated_at=inc.updated_at,
        )
        for inc in incidents
    ]

    return IncidentListResponse(
        session_id=current_session.id,
        source_mode="MOCK",
        model_mode="DEMO_RULES",
        configured_model_mode=settings.model_mode.value,
        taskforce_execution_mode="DETERMINISTIC_TASKFORCE_RULES",
        llm_invoked=False,
        total_count=len(items),
        items=items,
        capabilities_catalog=_build_capabilities_catalog(),
    )


@router.get(
    "/capabilities",
    response_model=list[RoleCapabilityResponse],
    summary="Inspect CapabilityRegistry logical role read-tool permissions",
)
def get_taskforce_capabilities(
    current_session: DemoSession = Depends(get_current_session),
) -> list[RoleCapabilityResponse]:
    _ = current_session
    return _build_capabilities_catalog()


@router.get(
    "/{incident_id}",
    response_model=IncidentDetailResponse,
    summary="Get full Incident details, linked Cases with independent states, and AgentTasks",
)
def get_incident_detail(
    incident_id: str,
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> IncidentDetailResponse:
    incident = db.scalar(
        select(Incident)
        .options(
            selectinload(Incident.incident_cases),
            selectinload(Incident.tasks),
        )
        .where(
            Incident.id == incident_id.strip(),
            Incident.session_id == current_session.id,
        )
    )
    if incident is None:
        raise AppError(
            ErrorCode.NOT_FOUND,
            f"Incident '{incident_id}' not found in current session",
            status_code=404,
        )
    return _to_incident_detail_response(db, incident)


@router.get(
    "/{incident_id}/tasks",
    response_model=list[AgentTaskItemResponse],
    summary="List bounded Taskforce AgentTasks and typed JSON handoffs for an Incident",
)
def list_incident_tasks(
    incident_id: str,
    include_superseded: bool = False,
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> list[AgentTaskItemResponse]:
    incident = db.scalar(
        select(Incident)
        .options(selectinload(Incident.tasks))
        .where(
            Incident.id == incident_id.strip(),
            Incident.session_id == current_session.id,
        )
    )
    if incident is None:
        raise AppError(
            ErrorCode.NOT_FOUND,
            f"Incident '{incident_id}' not found in current session",
            status_code=404,
        )
    tasks = (
        list(incident.tasks or []) if include_superseded else _active_incident_tasks(incident.tasks)
    )
    return [_to_task_response(t) for t in tasks]


@router.post(
    "/correlate",
    response_model=IncidentListResponse,
    status_code=status.HTTP_200_OK,
    summary="Run IncidentCorrelator and TaskforceManager over current session Cases",
)
def correlate_session_incidents(
    execution_mode: Literal["SEQUENTIAL", "PARALLEL"] | None = None,
    _rate_limit: None = Depends(enforce_ai_investigation_rate_limit),
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> IncidentListResponse:
    from app.ai_core.telemetry import BudgetExhaustedError
    from app.supervisor.service import session_budget_context

    try:
        with session_budget_context(current_session.id):
            # Phase 1: Correlate and commit Incidents before Taskforce LLM reasoning
            correlator = IncidentCorrelator(db, current_session.id)
            outcome = correlator.correlate_session_cases()
            db.commit()

            # Phase 2: Run 3-phase zero-lock Taskforce per Incident (each commits its own short txn)
            tf_manager = TaskforceManager(
                db, current_session.id, manage_transactions=True, execution_mode=execution_mode
            )
            for inc in sorted(outcome.incidents, key=lambda item: item.id):
                route = incident_route(db, inc.id, current_session.id)
                db.commit()
                if route.legacy:
                    tf_manager.assign_and_run_taskforce(inc, force_rerun=True)
    except BudgetExhaustedError as exc:
        raise AppError(
            ErrorCode.RATE_LIMITED,
            str(exc),
            status_code=429,
            details={"reason": "SESSION_LLM_BUDGET_EXHAUSTED"},
        ) from exc
    return list_incidents(current_session=current_session, db=db)


@router.post(
    "/scenarios/seed",
    response_model=SeededIncidentScenarioResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Seed 12 correlated Cases + 2 unrelated lookalikes and run Incident Taskforce",
)
def seed_incident_scenario(
    response: Response,
    payload: SeedIncidentScenarioRequest | None = Body(default=None),
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> SeededIncidentScenarioResponse:
    force_new = payload.force_new if payload is not None else False
    seeded = seed_incident_taskforce_scenario(db, current_session.id, force_new=force_new)
    if seeded.get("idempotent_replay"):
        response.status_code = status.HTTP_200_OK
    return SeededIncidentScenarioResponse(
        session_id=current_session.id,
        source_mode="MOCK",
        model_mode="DEMO_RULES",
        configured_model_mode=get_settings().model_mode.value,
        taskforce_execution_mode=seeded.pop(
            "taskforce_execution_mode", "DETERMINISTIC_TASKFORCE_RULES"
        ),
        llm_invoked=False,
        **seeded,
    )
