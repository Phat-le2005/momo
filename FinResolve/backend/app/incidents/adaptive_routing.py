"""Route all Incident entry points under one existing Incident row lock."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.ai_core.adaptive_integration import enabled_for_case
from app.ai_core.adaptive_tasks import source_revision
from app.core.config import SourceMode, get_settings
from app.models import AgentTask, Case, Incident, IncidentCase, SupervisorState


@dataclass(frozen=True)
class IncidentRoute:
    owner: str
    jobs: tuple[str, ...] = ()

    @property
    def legacy(self) -> bool:
        return self.owner == "LEGACY"


def incident_route(
    db: Session,
    incident_id: str,
    session_id: str,
    *,
    enqueue: bool = True,
    protect_legacy: bool = False,
) -> IncidentRoute:
    from app.supervisor.service import enqueue_case_investigation_job

    incident = db.scalar(
        select(Incident)
        .where(Incident.id == incident_id, Incident.session_id == session_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if incident is None:
        return IncidentRoute("HOLD")
    state = db.get(SupervisorState, session_id, populate_existing=True)
    epoch = state.world_epoch if state is not None else 1
    if incident.routing_epoch is not None and incident.routing_epoch != epoch:
        return IncidentRoute("HOLD")
    moved = db.scalar(
        select(AgentTask.id)
        .join(IncidentCase, IncidentCase.case_id == AgentTask.case_id)
        .where(
            IncidentCase.incident_id == incident_id,
            IncidentCase.session_id == session_id,
            AgentTask.session_id == session_id,
            AgentTask.incident_id != incident_id,
            AgentTask.role == "COORDINATOR",
            AgentTask.adaptive_contract["version"].as_integer().in_((2, 3, 4)),
            AgentTask.adaptive_contract["world_epoch"].as_integer() == epoch,
        )
        .limit(1)
    )
    if moved is not None:
        return IncidentRoute("HOLD")
    if incident.routing_owner == "LEGACY":
        return IncidentRoute("LEGACY")
    settings = get_settings()
    enabled = settings.adaptive_coordinator_enabled and settings.source_mode is SourceMode.MOCK
    if incident.routing_owner == "ADAPTIVE" and (
        not settings.agent_egcr_enabled or not settings.agent_reasoning_admission_enabled
    ):
        pinned = select(AgentTask.id).where(
            AgentTask.role == "COORDINATOR",
            AgentTask.incident_id == incident_id,
            AgentTask.session_id == session_id,
            AgentTask.adaptive_contract["version"].as_integer() == 3,
            AgentTask.adaptive_contract["world_epoch"].as_integer() == epoch,
        )
        if settings.agent_egcr_enabled:
            pinned = pinned.where(
                AgentTask.adaptive_contract["reasoning_strategy"].as_string() == "VARA_V1"
            )
        if db.scalar(pinned.limit(1)):
            return IncidentRoute("HOLD")
    if not enabled and incident.routing_owner == "ADAPTIVE":
        return IncidentRoute("HOLD")
    if not enabled and not protect_legacy:
        return IncidentRoute("LEGACY")
    historical = db.scalar(
        select(AgentTask.id)
        .where(
            AgentTask.incident_id == incident_id,
            AgentTask.session_id == session_id,
            AgentTask.adaptive_contract.is_(None),
        )
        .limit(1)
    )
    members = db.execute(
        select(IncidentCase, Case)
        .join(Case, Case.id == IncidentCase.case_id)
        .where(
            IncidentCase.incident_id == incident_id,
            IncidentCase.session_id == session_id,
            Case.session_id == session_id,
        )
        .order_by(Case.id)
    ).all()
    actionable = [
        (link, case)
        for link, case in members
        if case.state not in {"RESOLVED", "CLOSED", "WAITING_APPROVAL"}
    ]
    eligible = bool(actionable) and all(
        enabled_for_case(db, case.id, session_id) for _, case in actionable
    )
    if incident.routing_owner == "ADAPTIVE":
        if not eligible:
            return IncidentRoute("HOLD")
    else:
        incident.routing_owner = (
            "ADAPTIVE" if enabled and eligible and historical is None else "LEGACY"
        )
        incident.routing_epoch = epoch
        db.flush()
    if incident.routing_owner != "ADAPTIVE":
        return IncidentRoute("LEGACY")
    jobs = []
    if enqueue:
        for link, case in actionable:
            if case.source_system == "COMMERCE_HTTP":
                # Monitor owns the evidence-change trigger. Correlation does not refetch remote
                # material under the Incident lock or replay a previously admitted case.
                revision_clause = AgentTask.adaptive_contract["version"].as_integer() == 4
            else:
                revision_clause = and_(
                    AgentTask.adaptive_contract["version"].as_integer() == 2,
                    AgentTask.adaptive_contract["source_revision"].as_string()
                    == source_revision(db, case, link),
                )
                if settings.agent_egcr_enabled:
                    revision_clause = or_(
                        revision_clause,
                        and_(
                            AgentTask.adaptive_contract["version"].as_integer() == 3,
                            AgentTask.adaptive_contract["source_revision"].as_string()
                            == source_revision(db, case, link, version=3),
                        ),
                    )
            prior = db.scalar(
                select(AgentTask.id)
                .where(
                    AgentTask.incident_id == incident_id,
                    AgentTask.case_id == case.id,
                    AgentTask.session_id == session_id,
                    AgentTask.role == "COORDINATOR",
                    AgentTask.adaptive_contract["world_epoch"].as_integer() == epoch,
                    AgentTask.adaptive_contract["case_revision"].as_integer() == case.version,
                    revision_clause,
                )
                .limit(1)
            )
            if prior is None:
                jobs.append(
                    enqueue_case_investigation_job(db, session_id=session_id, case_id=case.id).id
                )
    return IncidentRoute("ADAPTIVE", tuple(jobs))


def case_incident_route(
    db: Session, case_id: str, session_id: str, *, enqueue: bool = False
) -> IncidentRoute:
    from app.ai_core.commerce_investigation import ensure_membership

    state = db.get(SupervisorState, session_id, populate_existing=True)
    epoch = state.world_epoch if state is not None else 1
    ensure_membership(db, case_id, session_id, epoch)
    ids = list(
        db.scalars(
            select(IncidentCase.incident_id)
            .where(
                IncidentCase.case_id == case_id,
                IncidentCase.session_id == session_id,
            )
            .order_by(IncidentCase.incident_id)
            .limit(2)
        )
    )
    # Re-correlation may detach a Case from its original Incident. A committed
    # Adaptive root is still a fence against switching engines within this epoch.
    prior = select(AgentTask.id).where(
        AgentTask.case_id == case_id,
        AgentTask.session_id == session_id,
        AgentTask.role == "COORDINATOR",
        AgentTask.adaptive_contract["version"].as_integer().in_((2, 3, 4)),
        AgentTask.adaptive_contract["world_epoch"].as_integer() == epoch,
    )
    if len(ids) == 1:
        prior = prior.where(AgentTask.incident_id != ids[0])
    if db.scalar(prior.limit(1)) is not None:
        return IncidentRoute("HOLD")
    if not ids:
        return IncidentRoute("LEGACY")
    if len(ids) > 1:
        owned = db.scalar(
            select(Incident.id)
            .join(IncidentCase, IncidentCase.incident_id == Incident.id)
            .where(
                IncidentCase.case_id == case_id,
                IncidentCase.session_id == session_id,
                Incident.session_id == session_id,
                Incident.routing_owner == "ADAPTIVE",
            )
            .limit(1)
        )
        return IncidentRoute("HOLD" if owned is not None else "LEGACY")
    return incident_route(db, ids[0], session_id, enqueue=enqueue, protect_legacy=True)
