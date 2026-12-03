"""Scoped read projections. Only the disposable discovery-order cursor is materialized."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.cases.verification import covers_case_version, order_readback_still_matches
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.models.actions import ActionExecution, ActionProposal, Approval, Verification
from app.models.agent_console import AgentConsoleEventIndex
from app.models.cases import Case, CaseEvent, Evidence
from app.models.monitoring import AnomalyObservation
from app.models.open_world import RecoveryCommand
from app.models.session import DemoSession
from app.models.supervisor import SupervisorActivity, SupervisorJob, SupervisorState
from app.schemas.agent_console import AgentRunDetail, AgentRunSummary, StepNode, TraceEventEnvelope

_SECRET_KEY = re.compile(
    r"secret|token|password|authorization|cookie|credential|api.?key|write.?key|private.?key|signature|digest",
    re.I,
)
_ASSIGNMENT = re.compile(
    r"(?i)((?:password|api[_-]?key|secret|token|authorization)\s*[:=]\s*)[^\s,;]+"
)
_BEARER = re.compile(r"(?i)Bearer\s+[^\s,;]+|\b(?:dsk_|dmk_|sk-)[A-Za-z0-9_.-]{8,}")
_METRICS = {"token_usage", "prompt_tokens", "completion_tokens", "total_tokens", "tokens_used"}


def sanitize(value: Any) -> Any:
    """Scrub keys and actual configured credentials, including free-form errors."""
    secrets: set[str] = set()
    settings = get_settings()
    for name in type(settings).model_fields:
        if _SECRET_KEY.search(name):
            v = getattr(settings, name)
            if hasattr(v, "get_secret_value"):
                v = v.get_secret_value()
            if isinstance(v, str) and len(v) >= 8:
                secrets.add(v)
    secrets.update(v for k, v in os.environ.items() if _SECRET_KEY.search(k) and len(v) >= 8)

    def scrub(item: Any) -> Any:
        if isinstance(item, dict):
            return {
                str(k): "[REDACTED]"
                if _SECRET_KEY.search(str(k)) and str(k) not in _METRICS
                else scrub(v)
                for k, v in item.items()
            }
        if isinstance(item, (list, tuple)):
            return [scrub(v) for v in item]
        if isinstance(item, str):
            for secret in sorted(secrets, key=len, reverse=True):
                item = item.replace(secret, "[REDACTED]")
            return _BEARER.sub("[REDACTED]", _ASSIGNMENT.sub(r"\1[REDACTED]", item))
        return item

    return scrub(value)


def epoch_for(db: Session, sid: str) -> int:
    state = db.get(SupervisorState, sid)
    return state.world_epoch if state else 1


def event_stage(kind: str) -> str:
    k = kind.upper()
    if k == "NO_ACTION_CONFIRMED":
        return "verification"
    if "VERIF" in k:
        return "verification"
    if any(s in k for s in ("POLICY", "APPROV", "UNSAFE", "BLOCKED")):
        return "policy"
    if any(s in k for s in ("COMMAND", "EXECUT", "ACTION_FAILED")):
        return "execution"
    if "PROPOS" in k:
        return "proposal"
    if "TOOL" in k:
        return "read_tools"
    if any(s in k for s in ("PLAN", "LLM", "INVESTIGATION", "CLAIMED", "BUDGET")):
        return "plan"
    return "trigger"


@dataclass
class SourceEvent:
    key: str
    kind: str
    at: datetime
    title: str
    detail: str | None
    payload: dict[str, Any]


@dataclass
class Run:
    id: str
    case: Case | None = None
    job: SupervisorJob | None = None
    events: list[SourceEvent] = field(default_factory=list)
    proposals: list[ActionProposal] = field(default_factory=list)
    approvals: list[Approval] = field(default_factory=list)
    executions: list[ActionExecution] = field(default_factory=list)
    verifications: list[Verification] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    commands: list[RecoveryCommand] = field(default_factory=list)
    anomaly: AnomalyObservation | None = None
    case_events: list[CaseEvent] = field(default_factory=list)
    superseded_verification: bool = False
    source_current: bool = True


def load_runs(db: Session, session: DemoSession) -> tuple[int, dict[str, Run]]:
    """Batch sources; exact IDs bind runs. Ambiguous legacy records stay unbound."""
    sid, epoch = session.id, epoch_for(db, session.id)
    jobs = list(
        db.scalars(
            select(SupervisorJob).where(
                SupervisorJob.session_id == sid, SupervisorJob.world_epoch == epoch
            )
        )
    )
    acts = list(
        db.scalars(
            select(SupervisorActivity).where(
                SupervisorActivity.session_id == sid, SupervisorActivity.world_epoch == epoch
            )
        )
    )
    cases = {c.id: c for c in db.scalars(select(Case).where(Case.session_id == sid))}
    ces = list(db.scalars(select(CaseEvent).where(CaseEvent.session_id == sid)))
    props = list(db.scalars(select(ActionProposal).where(ActionProposal.session_id == sid)))
    anomalies = list(
        db.scalars(
            select(AnomalyObservation).where(
                AnomalyObservation.session_id == sid, AnomalyObservation.world_epoch == epoch
            )
        )
    )
    commands = list(
        db.scalars(
            select(RecoveryCommand).where(
                RecoveryCommand.session_id == sid, RecoveryCommand.world_epoch == epoch
            )
        )
    )
    runs: dict[str, Run] = {}
    job_runs: dict[str, set[str]] = {}
    anchored = {a.run_id for a in acts if a.run_id}
    anchored.update(str(j.result_json["run_id"]) for j in jobs if j.result_json.get("run_id"))

    def get(rid: str, cid: str | None = None) -> Run:
        run = runs.setdefault(rid, Run(id=rid))
        if cid in cases:
            run.case = cases[cid]
        return run

    for job in jobs:
        ids = {a.run_id for a in acts if a.job_id == job.id and a.run_id}
        ids.update(
            str(e.payload_json["run_id"])
            for e in ces
            if e.payload_json.get("job_id") == job.id
            and e.payload_json.get("world_epoch") == epoch
            and e.payload_json.get("run_id")
        )
        if job.result_json.get("run_id"):
            ids.add(str(job.result_json["run_id"]))
        if not ids:
            ids = {f"JOB-{job.id}"}
        job_runs[job.id] = ids
        for rid in ids:
            get(rid, job.target_case_id).job = job
    for a in acts:
        if a.run_id:
            get(a.run_id, a.case_id)
    for ce in ces:
        event_run, e_epoch = ce.payload_json.get("run_id"), ce.payload_json.get("world_epoch")
        if event_run and (
            str(event_run) in anchored or e_epoch == epoch or (epoch == 1 and e_epoch is None)
        ):
            get(str(event_run), ce.case_id)
    for a in acts:
        ids = {a.run_id} if a.run_id else job_runs.get(a.job_id or "", set())
        if len(ids) == 1:
            get(next(iter(ids)), a.case_id).events.append(
                SourceEvent(
                    f"ACT:{a.id}",
                    a.kind,
                    a.created_at,
                    a.title_vi,
                    a.detail_vi,
                    a.metadata_json or {},
                )
            )
    for p in props:
        if p.investigation_run_id in runs:
            runs[p.investigation_run_id].proposals.append(p)
        # A worker execution run is bound by its durable job payload, not by
        # temporal proximity to the investigation. Keep both run IDs.
        for run in runs.values():
            if (
                run.job
                and run.job.job_type == "EXECUTE_APPROVED_ACTION"
                and run.job.payload_json.get("proposal_id") == p.id
                and run.case
                and run.case.id == p.case_id
                and p not in run.proposals
            ):
                run.proposals.append(p)
    # Unbound legacy proposals cannot be attached to a guessed run, but their
    # newer executions must still invalidate an older Case-level proof.
    prop_ids = {p.id for p in props}
    executions = (
        list(db.scalars(select(ActionExecution).where(ActionExecution.proposal_id.in_(prop_ids))))
        if prop_ids
        else []
    )
    approvals = (
        list(db.scalars(select(Approval).where(Approval.proposal_id.in_(prop_ids))))
        if prop_ids
        else []
    )
    versions = (
        list(db.scalars(select(Verification).where(Verification.case_id.in_(cases))))
        if cases
        else []
    )
    evidence = list(db.scalars(select(Evidence).where(Evidence.session_id == sid)))
    for run in runs.values():
        run.case_events = [e for e in ces if run.case and e.case_id == run.case.id]
        pids = {p.id for p in run.proposals}
        run.executions = sorted(
            (e for e in executions if e.proposal_id in pids), key=lambda e: e.created_at
        )
        run.approvals = sorted(
            (a for a in approvals if a.proposal_id in pids), key=lambda a: a.created_at
        )
        xids = {e.id for e in run.executions}
        run.verifications = sorted(
            (v for v in versions if v.action_execution_id in xids), key=lambda v: v.checked_at
        )
        for ce in ces:
            payload = ce.payload_json or {}
            linked = (
                payload.get("proposal_id") in pids
                or payload.get("action_execution_id") in xids
                or payload.get("execution_id") in xids
            )
            if (
                (payload.get("run_id") == run.id or (not payload.get("run_id") and linked))
                and run.case
                and ce.case_id == run.case.id
            ):
                run.events.append(
                    SourceEvent(
                        f"CASE:{ce.id}",
                        ce.type,
                        ce.created_at,
                        f"Hồ sơ: {ce.type}",
                        payload.get("decision_summary")
                        or payload.get("reason")
                        or payload.get("stop_reason"),
                        payload,
                    )
                )
        refs = {str(e.payload["evidence_id"]) for e in run.events if e.payload.get("evidence_id")}
        refs.update(ref for p in run.proposals for ref in p.evidence_refs if isinstance(ref, str))
        run.evidence = [
            e for e in evidence if e.id in refs and run.case and e.case_id == run.case.id
        ]
        matches = [a for a in anomalies if run.job and a.linked_job_id == run.job.id]
        run.anomaly = max(matches, key=lambda a: a.last_observed_at) if matches else None
        cmd_ids = {str(e.payload["command_id"]) for e in run.events if e.payload.get("command_id")}
        run.commands = [c for c in commands if c.id in cmd_ids]
        run.events.sort(key=lambda e: (e.at, e.key))
        if run.case and run.case.state == "NO_ACTION":
            proof = next(
                (e.payload for e in reversed(run.events) if e.kind == "NO_ACTION_CONFIRMED"), {}
            )
            run.source_current = bool(proof) and order_readback_still_matches(
                db,
                sid,
                proof,
                {
                    "observed_order_version": proof.get("order_version"),
                    "observed_order_status": "PAID",
                    "observed_order_payment_status": "PAID",
                },
            )
        if run.verifications and run.case:
            latest = run.verifications[-1]
            execution = next(
                (e for e in run.executions if e.id == latest.action_execution_id), None
            )
            proposal = next(
                (p for p in run.proposals if execution and p.id == execution.proposal_id), None
            )
            if proposal and proposal.action_type == "ORDER_SYNC":
                run.source_current = order_readback_still_matches(
                    db,
                    sid,
                    proposal.params_json,
                    latest.postconditions_json,
                )
            run.superseded_verification = any(
                v.case_id == run.case.id and v.checked_at > latest.checked_at for v in versions
            ) or any(
                e.created_at > latest.checked_at
                and any(p.id == e.proposal_id and p.case_id == run.case.id for p in props)
                for e in executions
            )
    linked_commands = {c.id for r in runs.values() for c in r.commands}
    for command in commands:
        if command.id not in linked_commands:
            r = get(f"CMD-{command.id}", command.case_id)
            r.commands = [command]
            r.anomaly = next((a for a in anomalies if a.id == command.anomaly_id), None)
    return epoch, runs


def status_for(run: Run) -> tuple[str, str]:
    if run.job and run.job.status in {"QUEUED", "RUNNING", "CANCELLING"}:
        return (
            ("QUEUED", "Đang chờ worker")
            if run.job.status == "QUEUED"
            else ("RUNNING", "Đang xử lý")
        )
    if run.commands:
        c = max(run.commands, key=lambda x: x.updated_at)
        if c.state == "VERIFIED" and c.verification_json.get("recovered") is True:
            return "VERIFIED", "Lệnh phục hồi đã được kiểm chứng"
        if c.state in {"UNKNOWN_OUTCOME", "MANUAL_REVIEW"}:
            return "UNKNOWN", "Kết quả lệnh cần đối soát"
        if c.state in {"REJECTED", "FAILED"}:
            return (
                ("BLOCKED", "Policy đã chặn lệnh")
                if c.state == "REJECTED"
                else ("FAILED", "Thực thi thất bại")
            )
        if c.state in {"EXECUTING", "VERIFYING"}:
            return "RUNNING", "Đang thực thi / kiểm chứng"
    if run.verifications:
        v = run.verifications[-1]
        if not run.source_current:
            return "UNKNOWN", "Nguồn đã thay đổi sau kiểm chứng; cần điều tra lại"
        if run.superseded_verification:
            return "UNKNOWN", "Có thực thi hoặc kiểm chứng mới hơn trong hồ sơ"
        if run.executions and (
            v.action_execution_id != run.executions[-1].id or run.executions[-1].state != "EXECUTED"
        ):
            return "UNKNOWN", "Lần thực thi mới nhất chưa được kiểm chứng"
        if run.case and covers_case_version(v, run.case, run.case_events):
            return "VERIFIED", "Hậu điều kiện đã được kiểm chứng"
        if v.verdict in {"FAILED", "STILL_INCONSISTENT"}:
            return "STILL_INCONSISTENT", "Hậu điều kiện chưa đạt"
        return "UNKNOWN", "Kiểm chứng chưa xác định hoặc khác phiên bản hiện tại"
    if any(p.status == "PROPOSED" for p in run.proposals):
        return "WAITING_APPROVAL", "Đề xuất đang chờ phê duyệt"
    if any(p.status == "REJECTED" for p in run.proposals):
        return "BLOCKED", "Đề xuất đã bị từ chối"
    if (
        run.case
        and run.case.state == "NO_ACTION"
        and run.source_current
        and any(
            e.kind == "NO_ACTION_CONFIRMED" and e.payload.get("case_version") == run.case.version
            for e in run.events
        )
    ):
        return "NO_ACTION", "Đơn đã đúng; không cần hành động"
    terminal = next(
        (
            e
            for e in reversed(run.events)
            if e.kind
            in {"INVESTIGATION_COMPLETED", "INVESTIGATION_FAILED", "INVESTIGATION_ABORTED"}
        ),
        None,
    )
    if terminal and (
        (terminal.payload.get("final_state") or terminal.payload.get("case_state"))
        == "WAITING_EVIDENCE"
        or "EVIDENCE" in str(terminal.payload.get("stop_reason", ""))
    ):
        return "WAITING_EVIDENCE", "Chờ bổ sung bằng chứng"
    if run.job and run.job.status in {"FAILED", "CANCELLED", "SUPERSEDED"}:
        return run.job.status, {
            "FAILED": "Tác vụ lỗi",
            "CANCELLED": "Đã hủy",
            "SUPERSEDED": "Tác vụ đã bị thay thế",
        }[run.job.status]
    return "UNKNOWN", "Chưa có kiểm chứng đạt hậu điều kiện"


def _trace_completeness_for(run: Run) -> str:
    terminal_kinds = {
        "INVESTIGATION_COMPLETED",
        "INVESTIGATION_FAILED",
        "INVESTIGATION_ABORTED",
        "ADAPTIVE_INVESTIGATION_FINISHED",
        "VERIFICATION_RECORDED",
        "EXECUTION_RECORDED",
    }
    has_terminal_event = any(e.kind in terminal_kinds for e in run.events)
    has_completed_job = bool(run.job and run.job.completed_at is not None)
    if (has_terminal_event and len(run.events) > 0) or has_completed_job or bool(run.verifications):
        return "COMPLETE"
    return "PARTIAL"


def summary_for(run: Run) -> AgentRunSummary:
    status, label = status_for(run)
    start = next((e.at for e in run.events if e.kind == "INVESTIGATION_STARTED"), None)
    finish = next(
        (
            e.at
            for e in reversed(run.events)
            if e.kind
            in {"INVESTIGATION_COMPLETED", "INVESTIGATION_FAILED", "INVESTIGATION_ABORTED"}
        ),
        None,
    )
    job = run.job
    if job:
        start, finish = start or job.started_at, finish or job.completed_at
    created = min(
        [e.at for e in run.events]
        + ([job.created_at] if job else [])
        + [c.created_at for c in run.commands]
    )
    metas = [e.payload for e in run.events if e.payload.get("model_mode")]
    meta = metas[-1] if metas else ((job.result_json or {}) if job else {})
    tool_count = sum(e.kind == "TOOL_READ_COMPLETED" for e in run.events)
    if not tool_count:
        tool_count = sum(e.kind == "TOOL_INVOKED" for e in run.events)
    return AgentRunSummary(
        run_id=run.id,
        canonical_type="AUTONOMOUS_RECOVERY"
        if run.commands and not run.events
        else ("SUPERVISOR_JOB" if job else "CASE_INVESTIGATION"),
        job_id=job.id if job else None,
        case_id=run.case.id if run.case else None,
        order_id=run.anomaly.affected_order_id
        if run.anomaly
        else next(
            (p.params_json.get("order_id") for p in run.proposals),
            next(
                (e.payload.get("order_id") for e in run.events if e.payload.get("order_id")), None
            ),
        ),
        payment_id=run.anomaly.affected_payment_id if run.anomaly else None,
        anomaly_id=run.anomaly.id if run.anomaly else None,
        challenge_id=job.challenge_id if job else None,
        status=status,
        status_label_vi=label,
        created_at=created,
        started_at=start,
        completed_at=finish,
        duration_ms=max(0, int((finish - start).total_seconds() * 1000))
        if finish and start
        else None,
        trigger_summary_vi=run.case.goal
        if run.case
        else (f"Tác vụ {job.job_type}" if job else "Lệnh phục hồi"),
        decision_summary_vi=next((e.detail for e in reversed(run.events) if e.detail), None)
        or (job.error_message if job else None),
        model_mode="NOT_APPLICABLE"
        if job and job.job_type == "EXECUTE_APPROVED_ACTION"
        else str(meta.get("model_mode") or "UNKNOWN"),
        is_fallback=meta.get("is_fallback"),
        tools_called_count=tool_count,
        evidence_count=len(run.evidence),
        verification_verdict=run.verifications[-1].verdict if run.verifications else None,
        trace_completeness=_trace_completeness_for(run),
        events_count=len(run.events),
    )


def find_run(runs: dict[str, Run], rid: str) -> Run:
    if rid in runs:
        return runs[rid]
    candidates = [
        r
        for r in runs.values()
        if r.job and rid in {r.job.id, f"JOB-{r.job.id}", f"RUN-{r.job.id}"}
    ]
    if len(candidates) == 1:
        return candidates[0]
    raise AppError(
        ErrorCode.NOT_FOUND,
        "Không tìm thấy lượt chạy trong phiên và epoch hiện tại.",
        status_code=404,
    )


def lock_trace(db: Session, sid: str) -> None:
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:scope, 0))"),
            {"scope": f"agent-console:{sid}"},
        )


def index_events(db: Session, sid: str, epoch: int, events: list[SourceEvent]) -> dict[str, int]:
    rows = list(
        db.scalars(
            select(AgentConsoleEventIndex).where(
                AgentConsoleEventIndex.session_id == sid,
                AgentConsoleEventIndex.world_epoch == epoch,
            )
        )
    )
    found = {r.event_key: r.id for r in rows}
    for event in events:
        if event.key not in found:
            row = AgentConsoleEventIndex(session_id=sid, world_epoch=epoch, event_key=event.key)
            db.add(row)
            db.flush()
            found[event.key] = row.id
    return found


def envelopes(
    run: Run, sid: str, epoch: int, indexes: dict[str, int], merchant: str | None
) -> list[TraceEventEnvelope]:
    result = []
    for event in run.events:
        p = sanitize(event.payload)
        evidence = next((e for e in run.evidence if e.id == p.get("evidence_id")), None)
        observed = sanitize(evidence.payload_json) if evidence else None
        arguments = p.get("args") or p.get("arguments")
        actor, component = {
            "trigger": ("SUPERVISOR", "supervisor"),
            "plan": ("PLANNER", "ai_core"),
            "read_tools": ("TOOL_EXECUTOR", "connectors"),
            "proposal": ("PLANNER", "ai_core"),
            "policy": ("POLICY_GATEWAY", "policy"),
            "execution": ("ACTION_EXECUTOR", "execution"),
            "verification": ("VERIFIER", "verifier"),
        }[event_stage(event.kind)]
        if event.kind.startswith("ADAPTIVE_") and p.get("role") in {
            "lead",
            "finance_agent",
            "operations_agent",
            "risk_agent",
        }:
            actor = p["role"].upper()
        status = str(p.get("status") or p.get("verdict") or "INFO")
        if "FAILED" in event.kind or "TIMEOUT" in event.kind:
            status = "FAILED" if "FAILED" in event.kind else "UNKNOWN"
        elif event.kind.endswith("STARTED") or event.kind.endswith("INVOKED"):
            status = "RUNNING"
        result.append(
            TraceEventEnvelope(
                event_id=event.key,
                seq=indexes[event.key],
                session_id=sid,
                world_epoch=epoch,
                merchant_scope=merchant,
                trace_id=run.id,
                run_id=run.id,
                job_id=run.job.id if run.job else None,
                case_id=run.case.id if run.case else None,
                timestamp=event.at,
                occurred_at=event.at,
                recorded_at=event.at,
                actor_role=actor,
                component=component,
                kind=event.kind,
                status=status,
                title_vi=sanitize(event.title),
                decision_summary=sanitize(event.detail),
                tool_name=p.get("tool_name")
                or (p.get("tool") if event.kind == "ADAPTIVE_TOOL_RESULT" else None),
                sanitized_arguments=arguments if isinstance(arguments, dict) else None,
                sanitized_result=p.get("result") if isinstance(p.get("result"), dict) else observed,
                evidence_refs=[p["evidence_id"]] if p.get("evidence_id") else [],
                proposal_id=p.get("proposal_id"),
                command_id=p.get("command_id"),
                verification_id=p.get("verification_id"),
                error_summary=str(p.get("error") or p.get("error_message"))
                if p.get("error") or p.get("error_message")
                else None,
                model_mode=p.get("model_mode"),
                provider=p.get("provider"),
                model_name=p.get("model_name"),
                token_usage=p.get("token_usage")
                if isinstance(p.get("token_usage"), dict)
                else None,
                metadata=p,
            )
        )
    return sorted(result, key=lambda e: e.seq)


def flow_for(run: Run, events: list[TraceEventEnvelope]) -> list[StepNode]:
    titles = {
        "trigger": "Tín hiệu / Ngoại lệ",
        "plan": "Tiếp nhận & Lập kế hoạch",
        "read_tools": "Đọc dữ liệu & Bằng chứng",
        "proposal": "Đề xuất hành động",
        "policy": "Chính sách & Phê duyệt",
        "execution": "Thực thi lệnh ghi",
        "verification": "Kiểm chứng hậu điều kiện",
    }
    groups = {stage: [e for e in events if event_stage(e.kind) == stage] for stage in titles}
    statuses = {k: "PASSED" if v else "TRACE_MISSING" for k, v in groups.items()}
    if groups["read_tools"]:
        latest = groups["read_tools"][-1]
        if latest.status in {"TIMEOUT", "UNKNOWN"}:
            statuses["read_tools"] = "UNKNOWN"
        elif latest.status in {"FAILED", "ERROR"}:
            statuses["read_tools"] = "FAILED"
        elif latest.kind == "TOOL_INVOKED":
            statuses["read_tools"] = "RUNNING"
    if groups["plan"] and groups["plan"][-1].kind == "INVESTIGATION_STARTED":
        statuses["plan"] = "RUNNING"
    # An audit message alone cannot replace the authoritative read-back record.
    statuses["verification"] = "UNKNOWN" if groups["verification"] else "TRACE_MISSING"
    if run.proposals:
        statuses["proposal"] = "PASSED"
        statuses["policy"] = (
            "WAITING_APPROVAL"
            if any(p.status == "PROPOSED" for p in run.proposals)
            else ("BLOCKED" if any(p.status == "REJECTED" for p in run.proposals) else "PASSED")
        )
    if run.executions or run.commands:
        states = [e.state for e in run.executions] + [c.state for c in run.commands]
        statuses["execution"] = (
            "UNKNOWN"
            if any(s in {"UNKNOWN", "UNKNOWN_OUTCOME", "MANUAL_REVIEW"} for s in states)
            else (
                "FAILED"
                if "FAILED" in states
                else "PASSED"
                if any(s in {"EXECUTED", "VERIFIED"} for s in states)
                else "RUNNING"
            )
        )
        if states[-1] == "REJECTED":
            statuses["execution"] = "BLOCKED"
    if run.verifications or any(c.verification_json for c in run.commands):
        statuses["verification"] = status_for(run)[0]
        if statuses["verification"] not in {"VERIFIED", "STILL_INCONSISTENT", "UNKNOWN"}:
            statuses["verification"] = "UNKNOWN"
    if status_for(run)[0] == "NO_ACTION":
        statuses["execution"] = "NOT_NEEDED"
        statuses["verification"] = "NO_ACTION"
    labels = {
        "PASSED": "Đã ghi nhận",
        "TRACE_MISSING": "Chưa có trace",
        "NOT_REACHED": "Chưa thực hiện",
        "WAITING_APPROVAL": "Chờ duyệt",
        "BLOCKED": "Bị chặn",
        "RUNNING": "Đang xử lý",
        "UNKNOWN": "Chưa xác định",
        "FAILED": "Thất bại",
        "VERIFIED": "Đã kiểm chứng",
        "STILL_INCONSISTENT": "Còn bất nhất",
        "NOT_NEEDED": "Không cần thực hiện",
        "NO_ACTION": "Đã đọc lại: không cần hành động",
    }
    if (
        statuses["policy"] in {"WAITING_APPROVAL", "BLOCKED"}
        and not run.executions
        and not run.commands
    ):
        statuses["execution"] = statuses["verification"] = "NOT_REACHED"
    return [
        StepNode(
            id=f"step_{stage}",
            step_index=i,
            title_vi=title,
            description_vi="Tiến độ từ bản ghi đã lưu; không suy diễn bước còn thiếu.",
            status=statuses[stage],
            status_label_vi=labels[statuses[stage]],
            is_current_halt=statuses[stage]
            in {"WAITING_APPROVAL", "BLOCKED", "FAILED", "UNKNOWN", "STILL_INCONSISTENT"},
            event_ids=[e.event_id for e in groups[stage]],
            summary_vi=(groups[stage][-1].decision_summary or groups[stage][-1].title_vi)
            if groups[stage]
            else labels[statuses[stage]],
        )
        for i, (stage, title) in enumerate(titles.items(), 1)
    ]


def detail_for(run: Run, events: list[TraceEventEnvelope]) -> AgentRunDetail:
    def values(rows: list[Any], names: tuple[str, ...]) -> list[dict[str, Any]]:
        return [{name: getattr(row, name) for name in names} for row in rows]

    def rename(rows: list[dict[str, Any]], old: str, new: str) -> list[dict[str, Any]]:
        for row in rows:
            row[new] = row.pop(old)
        return rows

    proposals = rename(
        values(
            run.proposals,
            (
                "id",
                "action_type",
                "risk_level",
                "status",
                "evidence_refs",
                "params_json",
                "created_at",
            ),
        ),
        "params_json",
        "params",
    )
    approvals = values(
        run.approvals,
        (
            "id",
            "proposal_id",
            "approver_role",
            "decision",
            "policy_version",
            "created_at",
            "expiry",
        ),
    )
    executions = values(
        run.executions, ("id", "proposal_id", "state", "result_json", "created_at", "updated_at")
    )
    executions += values(
        run.commands,
        (
            "id",
            "command",
            "state",
            "execution_certainty",
            "policy_decision",
            "response_json",
            "verification_json",
            "created_at",
            "updated_at",
        ),
    )
    verifications = rename(
        values(
            run.verifications,
            (
                "id",
                "action_execution_id",
                "case_version",
                "verdict",
                "postconditions_json",
                "checked_at",
            ),
        ),
        "postconditions_json",
        "postconditions",
    )
    evidence = rename(
        values(
            run.evidence,
            ("id", "kind", "source", "source_ref", "confidence", "observed_at", "payload_json"),
        ),
        "payload_json",
        "payload",
    )
    run_summary = summary_for(run)
    technical = {
        "proposals": proposals,
        "approvals": approvals,
        "executions": executions,
        "verifications": verifications,
        "cursor_order": "discovery; occurred_at is source time",
        "trace_note_vi": (
            "Trace đầy đủ: đã ghi nhận đầy đủ chuỗi sự kiện đến điểm kết thúc."
            if run_summary.trace_completeness == "COMPLETE"
            else "Trace một phần: lượt chạy đang thực thi hoặc chưa có sự kiện kết thúc."
        ),
        "job_error": run.job.error_message if run.job else None,
    }
    return AgentRunDetail(
        run_id=run.id,
        summary=run_summary,
        trace_completeness=run_summary.trace_completeness,
        flow_steps=flow_for(run, events),
        events=events[:200],
        total_events_in_run=len(events),
        evidence_items=evidence,
        tool_calls=[
            {
                "step": e.seq,
                "tool_name": e.tool_name,
                "arguments": e.sanitized_arguments or {},
                "result": e.sanitized_result or {},
                "timestamp": e.timestamp.isoformat(),
                "status": e.status,
            }
            for e in events
            if e.tool_name
        ],
        proposal=proposals[-1] if proposals else None,
        approval=approvals[-1] if approvals else None,
        command_execution=executions[-1] if executions else None,
        verification=verifications[-1] if verifications else None,
        proposals=proposals,
        approvals=approvals,
        executions=executions,
        verifications=verifications,
        d08_backlog_state={
            "anomaly_id": run.anomaly.id,
            "lifecycle_state": run.anomaly.lifecycle_state,
            "severity": run.anomaly.severity,
            "rationale": run.anomaly.rationale,
            "verification_verdict": run.anomaly.verification_verdict,
            "note_vi": "Backlog outbox khác số thanh toán chưa đồng bộ.",
        }
        if run.anomaly and run.anomaly.detector_code == "D08"
        else None,
        redacted_technical_json=technical,
    )
