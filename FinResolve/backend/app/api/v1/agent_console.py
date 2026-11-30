"""Agent Console: authorized projections and a durable observation cursor."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent_console import (
    Run,
    detail_for,
    envelopes,
    find_run,
    index_events,
    load_runs,
    lock_trace,
    sanitize,
    summary_for,
)
from app.core.config import get_settings
from app.core.session import get_current_session
from app.db.session import get_db
from app.models.monitoring import AnomalyObservation, CommerceSourceBinding
from app.models.session import DemoSession
from app.models.supervisor import NormalizedEvent, SupervisorState
from app.schemas.agent_console import (
    AgentConsoleEventsPageResponse,
    AgentConsoleOverviewResponse,
    AgentRunDetail,
    AgentRunListResponse,
    TraceEventEnvelope,
)
from app.supervisor.service import get_worker_health

router = APIRouter(prefix="/agent-console", tags=["agent-console"])


def clean[Model: BaseModel](model: Model) -> Model:
    return type(model).model_validate(sanitize(model.model_dump()))


@router.get("/overview", response_model=AgentConsoleOverviewResponse)
def overview(
    current_session: DemoSession = Depends(get_current_session), db: Session = Depends(get_db)
) -> AgentConsoleOverviewResponse:
    from datetime import UTC, datetime

    epoch, runs = load_runs(db, current_session)
    summaries = [summary_for(r) for r in runs.values()]
    state = db.get(SupervisorState, current_session.id)
    binding = db.scalar(
        select(CommerceSourceBinding).where(
            CommerceSourceBinding.session_id == current_session.id,
            CommerceSourceBinding.world_epoch == epoch,
            CommerceSourceBinding.is_enabled.is_(True),
        )
    )
    d08 = db.scalar(
        select(AnomalyObservation.id).where(
            AnomalyObservation.session_id == current_session.id,
            AnomalyObservation.world_epoch == epoch,
            AnomalyObservation.detector_code == "D08",
            AnomalyObservation.lifecycle_state != "RECOVERED",
        )
    )
    pull = (
        db.scalar(
            select(func.count(NormalizedEvent.id)).where(
                NormalizedEvent.session_id == current_session.id,
                NormalizedEvent.world_epoch == epoch,
                NormalizedEvent.verified_source.ilike("%PULL%"),
            )
        )
        or 0
    )
    settings = get_settings()

    def counts(*states: str) -> int:
        return sum(s.status in states for s in summaries)

    return clean(
        AgentConsoleOverviewResponse(
            session_id=current_session.id,
            world_epoch=epoch,
            workspace_role="CONTROLLER" if binding else "READ_ONLY_PREVIEW",
            connectivity_status=binding.connectivity_status if binding else "UNCONFIGURED",
            configured_model_mode=settings.model_mode.value,
            configured_provider=settings.model_provider or None,
            configured_model_name=settings.model_name or None,
            supervisor_status=state.status if state else "UNCONFIGURED",
            supervisor_status_label_vi=state.status if state else "Chưa khởi tạo Supervisor",
            worker_healthy=bool(get_worker_health(db).get("worker_healthy")),
            autopilot_enabled=bool(state and state.autopilot_enabled),
            total_runs_count=len(summaries),
            active_runs_count=counts("RUNNING", "QUEUED"),
            verified_recoveries_count=len(
                {
                    e.id
                    for r in runs.values()
                    if summary_for(r).status == "VERIFIED"
                    for e in r.executions
                }
                | {
                    c.id
                    for r in runs.values()
                    if summary_for(r).status == "VERIFIED"
                    for c in r.commands
                }
            ),
            waiting_approvals_count=counts("WAITING_APPROVAL"),
            blocked_actions_count=counts("BLOCKED"),
            failed_runs_count=counts("FAILED"),
            unverified_unknown_count=counts("UNKNOWN", "STILL_INCONSISTENT"),
            d08_backlog_active=d08 is not None,
            d08_backlog_note_vi="D08 phản ánh backlog outbox ở nguồn; "
            "có thể tồn tại khi unsynced_payments = 0. "
            + (
                "Còn cảnh báo chưa phục hồi."
                if d08
                else "Chưa ghi nhận D08 đang mở trong phạm vi phiên."
            ),
            recovery_breakdown={
                "pull_reconciled_events": pull,
                "commerce_self_synced": None,
                "agent_verified_commands": sum(
                    c.state == "VERIFIED" and bool(c.verification_json)
                    for r in runs.values()
                    for c in r.commands
                ),
                "unverified_or_unknown": counts("UNKNOWN", "STILL_INCONSISTENT"),
            },
            updated_at=datetime.now(UTC),
        )
    )


@router.get("/runs", response_model=AgentRunListResponse)
def list_runs(
    status_filter: str | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> AgentRunListResponse:
    _, runs = load_runs(db, current_session)
    items = [summary_for(r) for r in runs.values()]
    if status_filter and status_filter != "ALL":
        items = [r for r in items if r.status == status_filter.upper()]
    if search:
        q = search.casefold()
        items = [
            r
            for r in items
            if q
            in (
                f"{r.run_id} {r.job_id} {r.case_id} {r.order_id} "
                f"{r.payment_id} {r.trigger_summary_vi}"
            ).casefold()
        ]
    items.sort(key=lambda r: (r.created_at, r.run_id), reverse=True)
    start = (page - 1) * page_size
    return clean(
        AgentRunListResponse(
            runs=items[start : start + page_size],
            total_count=len(items),
            page=page,
            page_size=page_size,
            has_more=start + page_size < len(items),
        )
    )


def trace(db: Session, session: DemoSession, run_id: str) -> tuple[Run, list[TraceEventEnvelope]]:
    lock_trace(db, session.id)
    epoch, runs = load_runs(db, session)
    run = find_run(runs, run_id)
    indexes = index_events(db, session.id, epoch, run.events)
    binding = db.scalar(
        select(CommerceSourceBinding).where(
            CommerceSourceBinding.session_id == session.id,
            CommerceSourceBinding.world_epoch == epoch,
        )
    )
    events = envelopes(run, session.id, epoch, indexes, binding.merchant_id if binding else None)
    db.commit()  # Observation index only; no business changes or job execution.
    return run, events


@router.get("/runs/{run_id}", response_model=AgentRunDetail)
def detail(
    run_id: str,
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> AgentRunDetail:
    run, events = trace(db, current_session, run_id)
    return clean(detail_for(run, events))


@router.get("/runs/{run_id}/events", response_model=AgentConsoleEventsPageResponse)
def events_page(
    run_id: str,
    after_seq: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> AgentConsoleEventsPageResponse:
    _, events = trace(db, current_session, run_id)
    matching = [e for e in events if e.seq > after_seq]
    page = matching[:limit]
    return clean(
        AgentConsoleEventsPageResponse(
            events=page,
            after_seq=after_seq,
            next_cursor=page[-1].seq if page else after_seq,
            has_more=len(matching) > limit,
            total_matching=len(events),
        )
    )
