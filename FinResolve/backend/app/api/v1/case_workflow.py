"""One-order MOCK fixture and evidence-grounded six-step Case projection.

No alternate executor: approval, live policy recheck and durable verification
continue through the existing action gateway and worker.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Header
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent_console import (
    Run,
    SourceEvent,
    detail_for,
    envelopes,
    epoch_for,
    index_events,
    load_runs,
    lock_trace,
    sanitize,
    status_for,
)
from app.ai_core.model_adapter import DeterministicDemoAdapter
from app.ai_core.runtime import BoundedAgentRuntime
from app.cases.verification import order_readback_still_matches
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.core.session import get_current_session
from app.db.session import get_db, get_sessionmaker
from app.models.cases import Case, CaseEvent, Evidence
from app.models.session import DemoSession
from app.models.simulator import SimOrder, SimPayment, SimRefund
from app.policy.contracts import get_action_contract

router = APIRouter(prefix="/experience/case-workflow", tags=["case-workflow"])
FIXTURE_VERSION = "one-order-mock/1"
Scenario = Literal[
    "payment_sync", "already_correct", "missing_payment", "duplicate_refund", "provider_timeout"
]


class FixtureRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Scenario = "payment_sync"
    seed: int = Field(default=20261130, ge=0, le=2147483647)
    world_epoch: int = Field(ge=1)


class FixtureResult(BaseModel):
    case_id: str
    order_id: str
    run_id: str
    world_epoch: int
    source_mode: str = "MOCK"
    model_mode: str = "DEMO_RULES"
    fixture_version: str = FIXTURE_VERSION
    seed: int
    idempotent_replay: bool


class WorkflowReport(BaseModel):
    schema_version: str = "finresolve.case-workflow/1.0"
    scope: str = "WHOLE_CASE"
    session_id: str
    world_epoch: int
    case_id: str
    order_id: str | None
    amount: int | None
    source_mode: str
    model_mode: str
    case_state: str
    case_version: int
    outcome: str
    summary_vi: str
    initial: dict[str, Any]
    current: dict[str, Any]
    unknowns: list[str]
    steps: list[dict[str, Any]]
    runs: list[dict[str, Any]]
    evidence: list[dict[str, Any]]
    proposals: list[dict[str, Any]]
    approvals: list[dict[str, Any]]
    executions: list[dict[str, Any]]
    verifications: list[dict[str, Any]]
    events: list[dict[str, Any]]
    total_events: int
    history_complete: bool
    metrics: dict[str, Any]


def _event(db: Session, case: Case, kind: str, payload: dict[str, Any]) -> None:
    db.add(
        CaseEvent(
            id=f"EVT-{uuid.uuid4().hex[:12]}",
            case_id=case.id,
            session_id=case.session_id,
            type=kind,
            payload_json=payload,
        )
    )


def investigate_fixture(case_id: str, sid: str, run_id: str, timeout: bool) -> None:
    from app.incidents.adaptive_routing import case_incident_route

    with get_sessionmaker()() as db:
        try:
            route = case_incident_route(db, case_id, sid, enqueue=True)
            db.commit()
            if not route.legacy:
                return
            BoundedAgentRuntime(
                db, adapter=DeterministicDemoAdapter(), max_steps=8
            ).investigate_case(
                case_id=case_id,
                session_id=sid,
                run_id=run_id,
                simulate_timeout=timeout,
            )
        except Exception as exc:
            db.rollback()
            case = db.get(Case, case_id)
            if case:
                _event(
                    db,
                    case,
                    "INVESTIGATION_FAILED",
                    {
                        "run_id": run_id,
                        "error": sanitize(str(exc)),
                        "job_status": "FAILED",
                    },
                )
                db.commit()


@router.post("", response_model=FixtureResult, status_code=201)
def create_fixture(
    payload: FixtureRequest,
    background_tasks: BackgroundTasks,
    idempotency_key: str = Header(min_length=8, max_length=100, alias="X-Idempotency-Key"),
    session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> FixtureResult:
    if get_settings().source_mode.value != "MOCK":
        raise AppError(ErrorCode.FORBIDDEN, "Chỉ tạo fixture trong nguồn MOCK", status_code=403)
    # Serializes quota + idempotency lookup + fixture creation, including double click.
    db.refresh(session, with_for_update=True)
    epoch = epoch_for(db, session.id)
    if payload.world_epoch != epoch:
        raise AppError(
            ErrorCode.CONFLICT, "Phiên đã đổi epoch; hãy tải lại workspace", status_code=409
        )
    key = f"six-step:{epoch}:{idempotency_key}"
    fingerprint = hashlib.sha256(payload.model_dump_json().encode()).hexdigest()
    existing = db.scalar(
        select(Case).where(Case.session_id == session.id, Case.idempotency_key == key)
    )
    if existing:
        if existing.idempotency_payload_hash != fingerprint:
            raise AppError(ErrorCode.CONFLICT, "Khóa đã dùng với tình huống khác", status_code=409)
        fixture = next(e.payload_json for e in existing.events if e.type == "MOCK_FIXTURE_CREATED")
        return FixtureResult(
            case_id=existing.id,
            idempotent_replay=True,
            **{k: fixture[k] for k in ("order_id", "run_id", "seed", "world_epoch")},
        )
    if session.case_count >= session.max_cases:
        raise AppError(ErrorCode.RATE_LIMITED, "Phiên đã hết số hồ sơ được cấp", status_code=429)
    suffix = uuid.uuid4().hex[:10].upper()
    order_id, payment_id, run_id = f"ORD-{suffix}", f"PAY-{suffix}", f"RUN-{suffix}"
    healthy = payload.scenario == "already_correct"
    refunded = payload.scenario == "duplicate_refund"
    order = SimOrder(
        id=order_id,
        session_id=session.id,
        customer_name="Khách MOCK",
        customer_phone="MOCK",
        amount=250000,
        grand_total=250000,
        subtotal=250000,
        status="REFUNDED" if refunded else "PAID" if healthy else "PENDING",
        payment_status="REFUNDED" if refunded else "PAID" if healthy else "UNPAID",
    )
    db.add(order)
    if payload.scenario != "missing_payment":
        db.add(
            SimPayment(
                id=payment_id,
                session_id=session.id,
                order_id=order_id,
                provider="MOCK",
                provider_ref=f"MOCK_{suffix}",
                amount=250000,
                status="SUCCESS",
                result_code=0,
                verified_at=datetime.now(UTC),
                verification_source="MOCK_AUTHENTICATED_LEDGER",
            )
        )
        db.flush()
    if refunded:
        db.add(
            SimRefund(
                id=f"REF-{suffix}",
                session_id=session.id,
                order_id=order_id,
                payment_id=payment_id,
                amount=250000,
                requested_amount=250000,
                approved_amount=250000,
                completed_amount=250000,
                status="COMPLETED",
                reason="MOCK: đã hoàn trước khi mở hồ sơ",
                request_id=f"fixture-{suffix}",
            )
        )
    text = (
        f"Yêu cầu hoàn tiền lại đơn {order_id}, số tiền 250000 VND."
        if refunded
        else f"Kiểm tra thanh toán 250000 VND cho đơn {order_id}; khách nói đã trả tiền."
    )
    case = Case(
        id=f"CASE-{suffix}",
        session_id=session.id,
        type="REFUND_REQUEST" if refunded else "PAYMENT_DISPUTE",
        goal=text,
        idempotency_key=key,
        idempotency_payload_hash=fingerprint,
    )
    db.add(case)
    db.flush()
    db.add(
        Evidence(
            id=f"EVD-{suffix}",
            case_id=case.id,
            session_id=session.id,
            kind="CLAIM",
            source="CUSTOMER_MESSAGE",
            source_ref="MOCK_INTAKE",
            payload_json={"text": text, "channel": "MOCK_FIXTURE"},
        )
    )
    _event(
        db,
        case,
        "MOCK_FIXTURE_CREATED",
        {
            **payload.model_dump(),
            "fixture_version": FIXTURE_VERSION,
            "run_id": run_id,
            "order_id": order_id,
            "source_mode": "MOCK",
            "model_mode": "DEMO_RULES",
            "fault_injection": "MOCK_READ_TIMEOUT"
            if payload.scenario == "provider_timeout"
            else None,
            "initial_order_status": order.status,
            "initial_payment_status": order.payment_status,
            "initial_order_version": 1,
            "amount": 250000,
            "reason": "Tạo đúng một đơn MOCK và một hồ sơ theo yêu cầu người dùng.",
        },
    )
    session.case_count += 1
    db.commit()
    background_tasks.add_task(
        investigate_fixture, case.id, session.id, run_id, payload.scenario == "provider_timeout"
    )
    return FixtureResult(
        case_id=case.id,
        order_id=order_id,
        run_id=run_id,
        world_epoch=epoch,
        seed=payload.seed,
        idempotent_replay=False,
    )


def project_case(db: Session, session: DemoSession, case_id: str) -> WorkflowReport:
    case = db.scalar(select(Case).where(Case.id == case_id, Case.session_id == session.id))
    if case is None:
        raise AppError(
            ErrorCode.NOT_FOUND, "Hồ sơ không thuộc phiên được cấp quyền", status_code=404
        )
    lock_trace(db, session.id)
    epoch, all_runs = load_runs(db, session)
    fixture = next((e.payload_json for e in case.events if e.type == "MOCK_FIXTURE_CREATED"), {})
    if fixture and fixture.get("world_epoch") != epoch:
        raise AppError(
            ErrorCode.NOT_FOUND, "Hồ sơ thuộc epoch cũ; hãy chạy lại từ workspace", status_code=404
        )
    runs = [r for r in all_runs.values() if r.case and r.case.id == case.id]
    if not runs and not fixture:
        raise AppError(ErrorCode.NOT_FOUND, "Chưa có trace trong epoch hiện tại", status_code=404)
    aggregate = Run(id=f"CASE-{case.id}", case=case, case_events=list(case.events))
    for attr in ("proposals", "approvals", "executions", "verifications", "commands", "evidence"):
        found = {item.id: item for r in runs for item in getattr(r, attr)}
        setattr(aggregate, attr, list(found.values()))
    # Whole-case scope includes records whose legacy run link is unknown. Leave
    # that run_id null rather than hiding them or inventing a run association.
    aggregate.proposals = list(case.action_proposals)
    aggregate.executions = [e for p in aggregate.proposals for e in p.executions]
    aggregate.approvals = [p.approval for p in aggregate.proposals if p.approval]
    aggregate.verifications = list(case.verifications)
    aggregate.proposals.sort(key=lambda p: (p.created_at, p.id))
    aggregate.executions.sort(key=lambda e: (e.created_at, e.id))
    aggregate.verifications.sort(key=lambda v: (v.checked_at, v.id))
    if aggregate.verifications:
        latest_verification = aggregate.verifications[-1]
        latest_execution = next(
            (e for e in aggregate.executions if e.id == latest_verification.action_execution_id),
            None,
        )
        latest_proposal = next(
            (
                p
                for p in aggregate.proposals
                if latest_execution and p.id == latest_execution.proposal_id
            ),
            None,
        )
        if latest_proposal and latest_proposal.action_type == "ORDER_SYNC":
            aggregate.source_current = order_readback_still_matches(
                db,
                session.id,
                latest_proposal.params_json,
                latest_verification.postconditions_json,
            )
    else:
        aggregate.source_current = all(r.source_current for r in runs)
    aggregate.evidence = list(case.evidence)
    source_events = {e.key: e for r in runs for e in r.events}
    for e in case.events:
        source_events.setdefault(
            f"CASE:{e.id}",
            SourceEvent(
                f"CASE:{e.id}",
                e.type,
                e.created_at,
                f"Hồ sơ: {e.type}",
                e.payload_json.get("reason") or e.payload_json.get("decision_summary"),
                e.payload_json,
            ),
        )
    aggregate.events = sorted(source_events.values(), key=lambda e: (e.at, e.key))
    indexes = index_events(db, session.id, epoch, aggregate.events)
    events = envelopes(aggregate, session.id, epoch, indexes, None)
    # Restore the real run ID for each event; case-scope is grouping, never a fabricated run.
    for event in events:
        original = next(
            (r.id for r in runs if any(e.key == event.event_id for e in r.events)), None
        )
        event.run_id = event.metadata.get("run_id") or original
        event.title_vi = {
            "MOCK_FIXTURE_CREATED": "Đã tạo đơn và hồ sơ thử nghiệm MOCK",
            "INVESTIGATION_STARTED": "Agent bắt đầu đọc bằng chứng",
            "AI_PLAN_GENERATED": "Đã chấp nhận kế hoạch hợp lệ theo schema",
            "TOOL_READ_COMPLETED": f"Đã đọc công cụ {event.tool_name or ''}",
            "ACTION_PROPOSED": "Đã lập đề xuất; chưa thực thi",
            "ACTION_APPROVED": "Đã ghi nhận phê duyệt qua gateway",
            "ACTION_EXECUTED": "Đã ghi nhận kết quả thực thi",
            "VERIFICATION_PASSED": "Đọc lại hậu điều kiện đạt",
            "VERIFICATION_FAILED": "Đọc lại hậu điều kiện chưa đạt",
            "NO_ACTION_CONFIRMED": "Đã đọc lại: đơn đã đúng, không cần ghi",
            "INVESTIGATION_COMPLETED": "Lượt điều tra đã kết thúc; xem kết quả hồ sơ",
        }.get(event.kind, event.title_vi)
    detail = detail_for(aggregate, events)
    outcome, label = status_for(aggregate)
    if any(e.kind == "INVESTIGATION_FAILED" for e in events) and case.state in {
        "NEW",
        "INVESTIGATING",
    }:
        outcome, label = "FAILED", "Lượt điều tra gặp lỗi; người vận hành cần kiểm tra nhật ký"
    elif case.state == "UNKNOWN_OUTCOME":
        outcome, label = "UNKNOWN", "Kết quả nguồn chưa xác định; cần đối soát, không thử ghi lại"
    elif case.state == "ESCALATED":
        outcome, label = (
            "BLOCKED",
            "Hồ sơ bị chặn hoặc chuyển review theo policy; chờ người có thẩm quyền",
        )
    elif case.state == "WAITING_EVIDENCE":
        outcome, label = (
            "WAITING_EVIDENCE",
            "Chưa đủ bằng chứng phù hợp; chờ bổ sung mã đối chiếu hoặc nguồn xác thực",
        )
    elif case.state == "FAILED":
        outcome, label = "FAILED", "Xử lý chưa đạt; người vận hành cần kiểm tra bằng chứng"
    elif case.state in {"NEW", "INVESTIGATING", "EXECUTING", "VERIFYING"}:
        outcome, label = "RUNNING", "Đang xử lý hồ sơ; chờ kết quả đọc nguồn và kiểm chứng"
    order_id = fixture.get("order_id") or next(
        (p.params_json.get("order_id") for p in aggregate.proposals), None
    )
    order = (
        db.scalar(
            select(SimOrder).where(SimOrder.id == order_id, SimOrder.session_id == session.id)
        )
        if order_id
        else None
    )
    if outcome == "VERIFIED" and aggregate.verifications and order:
        post = aggregate.verifications[-1].postconditions_json
        if post.get("observed_order_version") is not None and (
            order.version != post["observed_order_version"]
            or order.status != post.get("observed_order_status")
        ):
            outcome, label = "UNKNOWN", "Nguồn đã thay đổi sau kiểm chứng; cần điều tra lại"
    if outcome == "NO_ACTION" and order:
        proof = next(
            (e.payload_json for e in reversed(case.events) if e.type == "NO_ACTION_CONFIRMED"), {}
        )
        if (
            order.version != proof.get("order_version")
            or order.status != "PAID"
            or order.payment_status != "PAID"
        ):
            outcome, label = "UNKNOWN", "Nguồn đã thay đổi sau kết luận không cần hành động"
    unknowns = []
    if outcome in {"UNKNOWN", "WAITING_EVIDENCE", "FAILED"}:
        unknowns = [label]
    no_action = outcome == "NO_ACTION"
    latest_reason = next(
        (
            e.detail
            for e in reversed(aggregate.events)
            if e.kind == "INVESTIGATION_COMPLETED" and e.detail
        ),
        label,
    )
    latest_execution_state = aggregate.executions[-1].state if aggregate.executions else None
    has_reads = any(e.kind == "TOOL_READ_COMPLETED" for e in events)
    has_terminal = any(e.kind == "INVESTIGATION_COMPLETED" for e in events)
    policy_events = [e for e in events if any(k in e.kind for k in ("POLICY", "APPROV", "BLOCKED"))]
    if no_action:
        label = (
            "Đã đọc lại đơn PAID và payment MOCK đã xác thực; "
            "không cần hành động, không chờ phê duyệt."
        )
    elif outcome == "VERIFIED":
        label = (
            "FinResolve đã đồng bộ đơn sang PAID và đọc lại hậu điều kiện đạt; không còn bước chờ."
        )
    elif outcome == "WAITING_APPROVAL":
        label = "Đã xác thực payment MOCK và đề xuất đồng bộ đúng đơn; chờ bạn phê duyệt mô phỏng."
    steps = [
        (
            "Observe",
            "COMPLETE" if events else "NOT_REACHED",
            (
                f"{case.goal} Nguồn {case.source_system}; "
                f"quan sát {case.created_at.isoformat()} (UTC)."
            ),
        ),
        (
            "Protect",
            "BLOCKED"
            if outcome == "BLOCKED"
            else "WAITING_APPROVAL"
            if outcome == "WAITING_APPROVAL"
            else "COMPLETE"
            if policy_events or no_action or outcome == "WAITING_APPROVAL"
            else "NOT_REACHED",
            latest_reason
            if outcome == "BLOCKED"
            else "Không đề xuất lệnh ghi; đã đối chiếu đơn và payment trong đúng phiên."
            if no_action
            else (
                "Policy kiểm tra bằng chứng, scope, version, approval và idempotency; "
                "kiểm tra lại trước write."
            )
            if policy_events or no_action or outcome == "WAITING_APPROVAL"
            else "Chưa có lệnh ghi; chờ đủ bằng chứng để đánh giá policy thực thi.",
        ),
        (
            "Investigate",
            "UNKNOWN"
            if outcome == "UNKNOWN"
            else "WAITING_EVIDENCE"
            if outcome == "WAITING_EVIDENCE"
            else "COMPLETE"
            if has_reads and has_terminal
            else "FAILED"
            if has_terminal
            else "RUNNING",
            (
                f"Đã ghi {sum(e.kind == 'TOOL_READ_COMPLETED' for e in events)} lần đọc công cụ; "
                "xem nguồn và input/output trong nhật ký."
            ),
        ),
        (
            "Recover",
            "NOT_NEEDED"
            if no_action
            else "UNKNOWN"
            if latest_execution_state == "UNKNOWN"
            else "FAILED"
            if latest_execution_state == "FAILED"
            else "COMPLETE"
            if aggregate.executions and aggregate.executions[-1].state == "EXECUTED"
            else "BLOCKED"
            if outcome == "BLOCKED"
            else "WAITING_APPROVAL"
            if outcome == "WAITING_APPROVAL"
            else "NOT_REACHED",
            "Không cần ghi: hậu điều kiện đơn đã đúng được đọc lại."
            if no_action
            else "Lệnh ghi có kết quả chưa rõ; cần đối soát và không thử ghi lại mù quáng."
            if latest_execution_state == "UNKNOWN"
            else "Lệnh ghi thất bại; cần kiểm tra lỗi trước khi đề xuất lại."
            if latest_execution_state == "FAILED"
            else "Thực thi qua Action Gateway sau phê duyệt; worker giữ run riêng."
            if aggregate.executions
            else "Chưa có lệnh ghi được thực thi.",
        ),
        (
            "Verify",
            "COMPLETE"
            if outcome == "VERIFIED" or no_action
            else "FAILED"
            if outcome == "FAILED"
            else "UNKNOWN"
            if outcome == "UNKNOWN"
            else "NOT_REACHED",
            "Đã đọc lại dữ liệu nguồn và đối chiếu phiên bản."
            if outcome == "VERIFIED" or no_action
            else "Chưa có kiểm chứng phù hợp hậu điều kiện hiện tại.",
        ),
        ("Explain", "RUNNING" if outcome == "RUNNING" else "COMPLETE", label),
    ]
    stage_by_kind = {
        "trigger": "Observe",
        "plan": "Investigate",
        "read_tools": "Investigate",
        "proposal": "Recover",
        "policy": "Protect",
        "execution": "Recover",
        "verification": "Verify",
    }
    from app.agent_console import event_stage

    event_dicts = []
    for event in events:
        row = event.model_dump(mode="json")
        row["business_step"] = (
            "Explain"
            if event.kind == "INVESTIGATION_COMPLETED"
            else stage_by_kind[event_stage(event.kind)]
        )
        row["order_id"] = order_id
        if event.kind == "STATE_TRANSITION":
            row["business_step"] = {
                "INVESTIGATING": "Investigate",
                "WAITING_EVIDENCE": "Investigate",
                "WAITING_APPROVAL": "Protect",
                "EXECUTING": "Recover",
                "VERIFYING": "Verify",
                "RESOLVED": "Explain",
                "NO_ACTION": "Explain",
            }.get(str(event.metadata.get("to_state")), "Observe")
        row["source"] = event.metadata.get("source")
        row["source_mode"] = event.metadata.get("source_mode")
        row["execution_id"] = event.metadata.get("execution_id") or event.metadata.get(
            "action_execution_id"
        )
        row["approval_id"] = event.metadata.get("approval_id")
        event_dicts.append(row)
    metas = [e.metadata for e in events if e.metadata.get("model_mode")]
    mode = str(metas[-1].get("model_mode")) if metas else "UNKNOWN"
    model_calls = sum(
        e.kind in {"LLM_CALL_SUCCEEDED", "LLM_CALL_FAILED", "LLM_CALL_TIMEOUT"} for e in events
    )
    report = WorkflowReport(
        session_id=session.id,
        world_epoch=epoch,
        case_id=case.id,
        order_id=order_id,
        amount=order.amount if order else None,
        source_mode="MOCK" if case.source_system == "SIMULATOR" else case.source_system,
        model_mode=mode,
        case_state=case.state,
        case_version=case.version,
        outcome=outcome,
        summary_vi=label,
        initial=fixture,
        current={
            "order_status": order.status,
            "payment_status": order.payment_status,
            "order_version": order.version,
        }
        if order
        else {},
        unknowns=unknowns,
        steps=[
            {"name": name, "status": status, "reason_vi": reason} for name, status, reason in steps
        ],
        runs=[r.model_dump(mode="json") for r in [detail_for(r, []).summary for r in runs]],
        evidence=detail.evidence_items,
        proposals=detail.proposals,
        approvals=detail.approvals,
        executions=detail.executions,
        verifications=detail.verifications,
        events=event_dicts,
        total_events=len(events),
        history_complete=True,
        metrics={
            "provider_calls": model_calls if mode != "DEMO_RULES" else 0,
            "schema_valid_plans": sum(e.kind == "AI_PLAN_GENERATED" for e in events),
            "completed_business_steps": sum(s[1] in {"COMPLETE", "NOT_NEEDED"} for s in steps),
            "trace_order": "backend discovery sequence; timestamp is source time",
        },
    )
    # Public contract summaries contain no capability/digest/secret fields.
    for proposal in report.proposals:
        proposal["contract"] = get_action_contract(proposal["action_type"]).policy_version
    db.commit()  # Cursor index only.
    return WorkflowReport.model_validate(sanitize(report.model_dump(mode="json")))


@router.get("/{case_id}", response_model=WorkflowReport)
def get_workflow(
    case_id: str, session: DemoSession = Depends(get_current_session), db: Session = Depends(get_db)
) -> WorkflowReport:
    return project_case(db, session, case_id)
