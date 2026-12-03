"""Scoped merchant projections and the existing non-financial work transition."""

from datetime import UTC, datetime
from hashlib import sha256
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import get_db
from app.models import (
    ActionProposal,
    AnomalyObservation,
    Case,
    CaseEvent,
    CommerceSourceBinding,
    DemoSession,
    Evidence,
    MerchantWorkItem,
    MerchantWorkspace,
    MerchantWorkspaceAudit,
    RecoveryCommand,
    SupervisorState,
)
from app.monitoring.caro_workspace import list_work, transition, work_scope
from app.product_operations.wire import Delegation, sign, valid

router = APIRouter(prefix="/internal/merchant-operations", tags=["merchant-delegation"])
Db = Annotated[Session, Depends(get_db)]
PAGE_SIZE = 20
INVESTIGATION_STEPS = (
    "INVESTIGATION_STARTED",
    "TOOL_READ_COMPLETED",
    "TOOL_READ_BATCH_COMPLETED",
    "AI_PLAN_GENERATED",
    "ADAPTIVE_TOOL_RESULT",
    "ADAPTIVE_INVESTIGATION_FINISHED",
    "AUTONOMOUS_RECOVERY_PLANNED",
    "COMMERCE_RECOVERY_POLICY_DENIED",
    "INVESTIGATION_COMPLETED",
    "INVESTIGATION_INTERRUPTED",
)


def source_state(binding: CommerceSourceBinding) -> str:
    if binding.connectivity_status != "CONNECTED" or binding.last_successful_scan_at is None:
        return "UNAVAILABLE"
    age = (datetime.now(UTC) - binding.last_successful_scan_at).total_seconds()
    return "STALE" if age > 300 else "CURRENT"


def _scope(
    db: Session, body: Delegation, lock: bool
) -> tuple[MerchantWorkspace, CommerceSourceBinding, DemoSession]:
    stmt = select(MerchantWorkspace).where(
        MerchantWorkspace.merchant_id == body.merchant,
        MerchantWorkspace.commerce_session_id == body.commerce_session,
    )
    workspace = db.scalar(stmt.with_for_update() if lock else stmt)
    if workspace is None or workspace.status != "ACTIVE":
        raise HTTPException(404, "WORKSPACE_UNAVAILABLE")
    binding = db.get(CommerceSourceBinding, workspace.binding_id, with_for_update=lock)
    if binding is None:
        raise HTTPException(409, "WORKSPACE_RECONNECT_REQUIRED")
    partition = db.get(DemoSession, binding.session_id, with_for_update=lock)
    state = db.get(SupervisorState, binding.session_id)
    if (
        partition is None
        or not partition.managed_workspace
        or not partition.is_active
        or not binding.is_enabled
        or binding.world_reset_required
        or state is None
        or binding.world_epoch != state.world_epoch
        or binding.commerce_world_epoch != body.commerce_epoch
        or binding.merchant_id != body.merchant
        or binding.commerce_session_id != body.commerce_session
        or (body.revision is not None and workspace.revision != body.revision)
    ):
        raise HTTPException(409, "WORKSPACE_RECONNECT_REQUIRED")
    return workspace, binding, partition


def _confirm_actor(body: Delegation, secret: str) -> None:
    # Commerce checks the current actor on its own DB. The UI transaction has already closed.
    # The bounded read runs while FinResolve holds its workspace grant lock.
    try:
        with httpx.Client(timeout=2, follow_redirects=False, trust_env=False) as http:
            response = http.post(
                "http://commerce-api:8100/api/v1/internal/merchant-actor",
                json=body.model_dump(),
                headers={"X-UOI-Signature": sign(secret, body, "actor-check")},
            )
    except httpx.HTTPError as exc:
        raise HTTPException(503, "ACTOR_STATUS_UNAVAILABLE") from exc
    if response.status_code != 204:
        raise HTTPException(403, "ACTOR_NOT_CURRENT")


def _incident(
    db: Session,
    binding: CommerceSourceBinding,
    identifier: str | None,
    order: str | None,
    current: bool,
) -> Any:
    predicates = [
        AnomalyObservation.source_binding_id == binding.id,
        AnomalyObservation.session_id == binding.session_id,
        AnomalyObservation.world_epoch == binding.world_epoch,
        AnomalyObservation.merchant_id == binding.merchant_id,
    ]
    scoped = select(AnomalyObservation).where(*predicates)
    if order:
        rows = db.scalars(
            scoped.where(AnomalyObservation.affected_order_id == order)
            .order_by(AnomalyObservation.last_observed_at.desc(), AnomalyObservation.id)
            .limit(PAGE_SIZE)
        ).all()
        return [_incident_summary(row, current) for row in rows]
    if not identifier:
        return [
            _incident_summary(row, current)
            for row in db.scalars(
                scoped.order_by(
                    AnomalyObservation.last_observed_at.desc(), AnomalyObservation.id
                ).limit(PAGE_SIZE)
            )
        ]
    row = db.scalar(scoped.where(AnomalyObservation.id == identifier))
    if row is None:
        raise HTTPException(404, "INCIDENT_NOT_FOUND")
    case = db.scalar(
        select(Case).where(
            Case.id == row.linked_case_id,
            Case.session_id == binding.session_id,
            Case.source_binding_id == binding.id,
        )
    )
    result = _incident_summary(row, current)
    result["case"] = None
    result["trace_completeness"] = "PARTIAL"
    if case is not None:
        result["case"] = {"id": case.id, "state": case.state}
        events = db.execute(
            select(CaseEvent.type, CaseEvent.created_at)
            .where(
                CaseEvent.case_id == case.id,
                CaseEvent.session_id == binding.session_id,
                CaseEvent.type.in_(INVESTIGATION_STEPS),
            )
            .order_by(CaseEvent.created_at.desc(), CaseEvent.id.desc())
            .limit(PAGE_SIZE)
        ).all()
        result["investigation_steps"] = [
            {"kind": kind, "occurred_at": at} for kind, at in reversed(events)
        ]
        props = db.scalars(
            select(ActionProposal)
            .where(
                ActionProposal.case_id == case.id, ActionProposal.session_id == binding.session_id
            )
            .order_by(ActionProposal.created_at.desc())
            .limit(PAGE_SIZE)
        )
        result["proposals"] = [
            {"id": p.id, "action": p.action_type, "state": p.status, "created_at": p.created_at}
            for p in props
        ]
        evidences = db.scalars(
            select(Evidence)
            .where(Evidence.case_id == case.id, Evidence.session_id == binding.session_id)
            .order_by(Evidence.observed_at.desc())
            .limit(PAGE_SIZE)
        )
        result["evidence"] = [
            {"id": ev.id, "kind": ev.kind, "observed_at": ev.observed_at} for ev in evidences
        ]
    commands = db.scalars(
        select(RecoveryCommand)
        .where(
            RecoveryCommand.anomaly_id == row.id,
            RecoveryCommand.session_id == binding.session_id,
            RecoveryCommand.source_binding_id == binding.id,
            RecoveryCommand.world_epoch == binding.world_epoch,
        )
        .order_by(RecoveryCommand.created_at.desc())
        .limit(PAGE_SIZE)
    )
    result["recovery"] = [
        {"id": c.id, "state": c.state, "observed_at": c.updated_at} for c in commands
    ]
    return result


def _incident_summary(row: AnomalyObservation, current: bool) -> dict[str, Any]:
    return {
        "id": row.id,
        "kind": row.anomaly_type,
        "state": row.lifecycle_state,
        "order": row.affected_order_id,
        "first_seen": row.first_observed_at,
        "observed_at": row.last_observed_at,
        "verification": row.verification_verdict if current else None,
        "last_verification": row.verification_verdict,
    }


def _acknowledge(
    db: Session, workspace: MerchantWorkspace, binding: CommerceSourceBinding, body: Delegation
) -> dict[str, Any]:
    if body.version is None or body.revision is None or not body.idempotency_key:
        raise HTTPException(422, "WORK_PRECONDITIONS_REQUIRED")
    item = db.scalar(
        select(MerchantWorkItem)
        .where(
            *work_scope(binding),
            MerchantWorkItem.id == body.target,
        )
        .with_for_update()
    )
    if item is None:
        raise HTTPException(404, "WORK_NOT_FOUND")
    aid = sha256(f"{workspace.id}:{body.account}:{body.idempotency_key}".encode()).hexdigest()
    prior = db.get(MerchantWorkspaceAudit, aid)
    if prior:
        if (
            prior.target != item.id
            or prior.previous_version != body.version
            or prior.scope_revision != workspace.revision
        ):
            raise HTTPException(409, "IDEMPOTENCY_CONFLICT")
        return {"state": "ACKNOWLEDGED", "version": prior.new_version, "replayed": True}
    if item.state != "OPEN" or item.version != body.version or source_state(binding) != "CURRENT":
        raise HTTPException(409, "WORK_VERSION_OR_SOURCE_CHANGED")
    transition(db, item, "ACKNOWLEDGED", body.actor_session)
    db.add(
        MerchantWorkspaceAudit(
            id=aid,
            workspace_id=workspace.id,
            operation="ACKNOWLEDGE",
            actor_account=body.account,
            actor_session=body.actor_session,
            actor_operator=body.operator,
            target=item.id,
            scope_revision=workspace.revision,
            previous_version=body.version,
            new_version=item.version,
        )
    )
    db.commit()
    return {"state": item.state, "version": item.version, "replayed": False}


@router.post("")
def merchant_projection(
    body: Delegation,
    db: Db,
    response: Response,
    x_uoi_signature: Annotated[str, Header(max_length=64)] = "",
) -> dict[str, Any]:
    settings = get_settings()
    if not settings.merchant_operations_enabled:
        raise HTTPException(404, "OPERATIONS_DISABLED")
    if not settings.merchant_operations_read_only:
        raise HTTPException(503, "READ_ONLY_PROFILE_REQUIRED")
    secret = settings.merchant_delegation_secret.get_secret_value()
    if not valid(secret, body, x_uoi_signature):
        raise HTTPException(401, "DELEGATION_INVALID")
    write_action = body.operation == "acknowledge"
    workspace, binding, partition = _scope(db, body, write_action)
    if write_action:
        _confirm_actor(body, secret)
    if not valid(secret, body, x_uoi_signature):
        raise HTTPException(401, "DELEGATION_EXPIRED")
    response.headers["Cache-Control"] = "no-store"
    state = source_state(binding)
    envelope = {
        "workspace": workspace.id,
        "scope_revision": workspace.revision,
        "finresolve_epoch": binding.world_epoch,
        "commerce_epoch": binding.commerce_world_epoch,
        "source_status": state,
        "observed_at": binding.last_successful_scan_at,
    }
    if write_action:
        result = _acknowledge(db, workspace, binding, body)
    elif body.operation == "connection":
        result = {
            "status": workspace.status,
            "lease_expires_at": partition.expires_at,
            "case_count": db.scalar(
                select(func.count()).select_from(Case).where(Case.session_id == partition.id)
            ),
            "case_limit": partition.max_cases,
            "connector": binding.connector_id,
            "can_acknowledge": state == "CURRENT",
        }
    elif body.operation in {"summary", "work"}:
        counts = dict(
            db.execute(
                select(MerchantWorkItem.state, func.count())
                .where(
                    *work_scope(binding),
                )
                .group_by(MerchantWorkItem.state)
            )
            .tuples()
            .all()
        )
        safe = {
            "id",
            "kind",
            "state",
            "version",
            "anomaly_id",
            "observed_at",
            "due_at",
            "business_outcome",
        }
        page = list_work(db, binding, PAGE_SIZE if body.operation == "work" else 5, body.offset)
        result = {
            "counts_by_work_state": counts,
            "has_more": page["has_more"],
            "items": [
                {k: item[k] for k in safe}
                | {
                    "can_acknowledge": state == "CURRENT" and item["state"] == "OPEN",
                    "business_outcome": item["business_outcome"] if state == "CURRENT" else None,
                }
                for item in page["items"]
            ],
        }
    elif body.operation == "order":
        if not body.target:
            raise HTTPException(422, "ORDER_REQUIRED")
        result = _incident(db, binding, None, body.target, state == "CURRENT")
    else:
        result = _incident(db, binding, body.target or None, None, state == "CURRENT")
    return {**envelope, "data": result}
