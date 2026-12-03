"""Unified Demo Experience Session Orchestrator & Read-Only Command Center API (Prompt 15).

Security & Isolation Invariants:
- Zero secrets, API keys, service keys, manager tokens, or chaos admin keys are ever returned.
- Bootstrap creates or restores an isolated guest DemoSession idempotently and provisions the
  server-registered `default_ministore` CommerceSourceBinding internally (never accepts user URLs).
- Overview is strictly read-only, scoped to `(session_id, world_epoch)`, never invokes the LLM,
  and never fabricates metrics when Commerce is unreachable (returns `null` + `DISCONNECTED`).
- Reset fences ONLY the caller's session by incrementing its `world_epoch`.
"""

from __future__ import annotations

import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy import text as sa_text
from sqlalchemy.orm import Session

from app.connectors.commerce import (
    CommerceConnectorError,
    CommerceReadConnector,
    CommerceVnpayCapability,
)
from app.core.config import LOCAL_DEV_ENVIRONMENTS, get_settings
from app.core.rate_limit import enforce_session_creation_rate_limit
from app.core.session import get_current_session
from app.db.session import get_db
from app.incidents import (
    build_business_incident,
    build_executive_summary_vi,
    group_business_incidents,
    label_execution_certainty_vi,
    label_policy_decision_vi,
    label_recovery_command_vi,
    label_recovery_state_vi,
)
from app.knowledge.policy_trace import incident_policy_trace
from app.models.actions import ActionProposal, Verification
from app.models.cases import Case, CaseEvent, Evidence
from app.models.enums import ActionProposalStatus, CaseState, SessionStatus
from app.models.monitoring import AnomalyObservation, CommerceSourceBinding
from app.models.open_world import BehavioralBaseline, BusinessObservation, RecoveryCommand
from app.models.session import DemoSession
from app.models.supervisor import (
    NormalizedEvent,
    SupervisorActivity,
    SupervisorJob,
    SupervisorState,
)
from app.monitoring.service import (
    build_connector_for_binding,
    ensure_commerce_binding,
    run_binding_scan,
)
from app.supervisor.service import ensure_supervisor_state, get_worker_health

router = APIRouter(prefix="/experience", tags=["unified-experience"])

HUMAN_EVENT_LABELS_VI: dict[str, str] = {
    "EVENT_RECEIVED": "Đã nhận thông tin mới từ hệ thống kinh doanh",
    "ANOMALY_CASE_CREATED_BY_MONITOR": "AI Guardian phát hiện bất thường mới",
    "JOB_CLAIMED": "AI Guardian tiếp nhận hồ sơ điều tra",
    "INVESTIGATION_STARTED": "AI bắt đầu kiểm tra sự cố",
    "TOOL_INVOKED": "Đang kiểm tra dữ liệu nghiệp vụ",
    "TOOL_READ_COMPLETED": "Đã đọc dữ liệu xác thực từ hệ thống",
    "PLAN_REVISED": "AI điều chỉnh hướng điều tra",
    "AI_PLAN_GENERATED": "AI hoàn tất phân tích bước điều tra",
    "ACTION_PROPOSED": "Đã tìm được phương án xử lý an toàn",
    "AUTONOMOUS_RECOVERY_PLANNED": "Đã lập kế hoạch phục hồi có kiểm soát",
    "WAITING_APPROVAL": "Cần bạn xác nhận phê duyệt",
    "ACTION_EXECUTED": "Đã thực hiện hành động khắc phục",
    "COMMERCE_RECOVERY_COMMAND_EXECUTED": "Đã gửi lệnh phục hồi có chữ ký bảo mật",
    "AUTONOMOUS_RECOVERY_VERIFIED": "Đã xác minh kết quả phục hồi thành công",
    "VERIFICATION_COMPLETED": "Đã kiểm tra kết quả sau xử lý",
    "MONITOR_RECOVERY_VERIFIED": "Hệ thống đã trở lại trạng thái ổn định",
    "AUTONOMOUS_RECOVERY_ESCALATED": "Chuyển chuyên viên xem xét để đảm bảo an toàn",
    "UNSAFE_PROPOSAL_BLOCKED": "Policy Engine đã chặn hành động chưa đủ bằng chứng",
}


class ExperienceBootstrapRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ttl_minutes: int = Field(default=60, ge=5, le=180)


class ExperienceBootstrapResponse(BaseModel):
    status: str  # READY | DEGRADED | PROVISIONING | FAILED | EXPIRED
    restored: bool
    session: dict[str, Any]
    sandbox: dict[str, Any]
    guardian: dict[str, Any]


_SENSITIVE_TRACE_SUBSTRINGS: tuple[str, ...] = (
    "secret",
    "token",
    "api_key",
    "write_key",
    "service_key",
    "password",
    "authorization",
    "cookie",
    "credential",
)


def _scrub_sensitive_trace(value: Any) -> Any:
    """Recursively redact sensitive keys from technical_trace payloads before sending to browser."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for k, v in value.items():
            kl = str(k).lower()
            if any(sub in kl for sub in _SENSITIVE_TRACE_SUBSTRINGS):
                cleaned[str(k)] = "[REDACTED]"
            else:
                cleaned[str(k)] = _scrub_sensitive_trace(v)
        return cleaned
    if isinstance(value, list):
        return [_scrub_sensitive_trace(item) for item in value]
    return value


def _effective_connectivity_status(binding: CommerceSourceBinding | None) -> str:
    """An initialized binding without a verified scan MUST NOT claim CONNECTED."""
    if binding is None:
        return "UNCONFIGURED"
    if binding.connectivity_status == "CONNECTED" and binding.last_successful_scan_at is None:
        return "UNVERIFIED"
    return binding.connectivity_status


def _sandbox_isolation_mode(commerce_session_id: str) -> str:
    """Honest sandbox ownership label: custom session ID alone does NOT imply dedicated sandbox."""
    settings = get_settings()
    if settings.sandbox_dedicated_mode and commerce_session_id != "CSESS_FINSHOP_DEFAULT_01":
        return "DEDICATED_SANDBOX"
    return "SHARED_DEMO_SANDBOX"


def _find_active_shared_sandbox_owner(
    db: Session,
    *,
    merchant_id: str,
    commerce_session_id: str,
    commerce_world_epoch: int,
    exclude_session_id: str | None = None,
) -> CommerceSourceBinding | None:
    """Return another active non-expired workspace holding control of a shared sandbox."""
    now = datetime.now(UTC)
    stmt = (
        select(CommerceSourceBinding)
        .join(DemoSession, CommerceSourceBinding.session_id == DemoSession.id)
        .where(
            CommerceSourceBinding.merchant_id == merchant_id,
            CommerceSourceBinding.commerce_session_id == commerce_session_id,
            CommerceSourceBinding.commerce_world_epoch == commerce_world_epoch,
            CommerceSourceBinding.is_enabled.is_(True),
            DemoSession.status == SessionStatus.ACTIVE.value,
            DemoSession.expires_at > now,
        )
        .order_by(CommerceSourceBinding.created_at.asc())
    )
    if exclude_session_id:
        stmt = stmt.where(CommerceSourceBinding.session_id != exclude_session_id)
    return db.scalar(stmt.limit(1))


def _count_unresolved_guards_for_scope(
    db: Session,
    *,
    merchant_id: str,
    commerce_session_id: str,
    commerce_world_epoch: int,
) -> int:
    """Count unresolved uncertain RecoveryCommands on the canonical Commerce business scope."""
    return int(
        db.scalar(
            select(func.count(RecoveryCommand.id)).where(
                RecoveryCommand.merchant_id == merchant_id,
                RecoveryCommand.commerce_session_id == commerce_session_id,
                RecoveryCommand.world_epoch == commerce_world_epoch,
                or_(
                    RecoveryCommand.state.in_(["EXECUTING", "UNKNOWN_OUTCOME"]),
                    and_(
                        RecoveryCommand.state == "MANUAL_REVIEW",
                        RecoveryCommand.execution_certainty.in_(
                            ["UNKNOWN", "COMMAND_EXECUTION_UNKNOWN"]
                        ),
                        RecoveryCommand.uncertainty_resolved_at.is_(None),
                    ),
                ),
            )
        )
        or 0
    )


def _is_session_active(sess: DemoSession | None) -> bool:
    if sess is None or sess.status != SessionStatus.ACTIVE.value:
        return False
    exp = sess.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=UTC)
    return exp > datetime.now(UTC)


def _require_active_controller_binding(
    db: Session,
    *,
    current_session: DemoSession,
    sup_state: SupervisorState,
) -> CommerceSourceBinding | None:
    """Fail-closed controller authorization gate for mutating experience endpoints.

    When Commerce sandbox is configured, the caller MUST already hold an active enabled
    CommerceSourceBinding for `(current_session.id, sup_state.world_epoch)` and an active,
    unexpired DemoSession. READ_ONLY_PREVIEW guests can NEVER self-elevate via `/reset`,
    `/scan`, or `/release`.
    """
    if not _is_session_active(current_session):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="SESSION_EXPIRED_OR_INACTIVE",
        )
    settings = get_settings()
    if not settings.commerce_service_base_url.strip():
        return None

    binding = db.scalar(
        select(CommerceSourceBinding).where(
            CommerceSourceBinding.session_id == current_session.id,
            CommerceSourceBinding.world_epoch == sup_state.world_epoch,
            CommerceSourceBinding.is_enabled.is_(True),
        )
    )
    if binding is not None:
        return binding

    other_owner = _find_active_shared_sandbox_owner(
        db,
        merchant_id=settings.commerce_merchant_id,
        commerce_session_id=settings.commerce_session_id,
        commerce_world_epoch=settings.commerce_world_epoch,
        exclude_session_id=current_session.id,
    )
    if other_owner is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="SHARED_SANDBOX_CONTROLLED_BY_ANOTHER_WORKSPACE",
        )
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="CONTROLLER_AUTHORIZATION_REQUIRED",
    )


def _resolve_existing_active_session(
    db: Session,
    session_token: str | None,
) -> DemoSession | None:
    if not session_token or not session_token.strip():
        return None
    sess = db.scalar(select(DemoSession).where(DemoSession.token == session_token.strip()))
    if sess is None or sess.managed_workspace or not _is_session_active(sess):
        return None
    return sess


@router.post(
    "/bootstrap",
    response_model=ExperienceBootstrapResponse,
    status_code=status.HTTP_200_OK,
    summary="Idempotent server-side Unified Experience session & sandbox bootstrap (zero secrets)",
)
def bootstrap_experience(
    payload: ExperienceBootstrapRequest | None = None,
    x_demo_session: str | None = Header(default=None, alias="X-Demo-Session"),
    x_operator_token: str | None = Header(default=None, alias="X-Operator-Token"),
    _rl: None = Depends(enforce_session_creation_rate_limit),
    db: Session = Depends(get_db),
) -> ExperienceBootstrapResponse:
    """Create or restore an isolated experience session and bind the server-registered sandbox.

    Never exposes manager tokens, signing secrets, chaos keys, or LLM keys to the browser.
    """
    settings = get_settings()
    now = datetime.now(UTC)
    req = payload or ExperienceBootstrapRequest()

    sess = _resolve_existing_active_session(db, x_demo_session)
    restored = sess is not None
    if sess is None:
        sess = DemoSession(
            id=f"sess_{uuid.uuid4().hex[:16]}",
            token=f"dsk_{secrets.token_urlsafe(24)}",
            status=SessionStatus.ACTIVE.value,
            max_cases=40,
            case_count=0,
            expires_at=now + timedelta(minutes=req.ttl_minutes),
            created_at=now,
            updated_at=now,
        )
        db.add(sess)
        db.flush()

    sup_state = ensure_supervisor_state(db, sess.id)
    binding: CommerceSourceBinding | None = None
    workspace_role = "CONTROLLER"
    eff_csess = settings.commerce_session_id
    eff_merchant = settings.commerce_merchant_id
    eff_epoch = settings.commerce_world_epoch

    if settings.commerce_service_base_url.strip():
        # Serialize shared sandbox ownership claims via PostgreSQL advisory transaction lock
        owner_lock_key = f"sandbox_owner:{eff_merchant}:{eff_csess}:{eff_epoch}"
        db.execute(sa_text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": owner_lock_key})

        is_shared = _sandbox_isolation_mode(eff_csess) == "SHARED_DEMO_SANDBOX"
        existing_own_binding = (
            db.scalar(
                select(CommerceSourceBinding).where(
                    CommerceSourceBinding.session_id == sess.id,
                    CommerceSourceBinding.world_epoch == sup_state.world_epoch,
                    CommerceSourceBinding.is_enabled.is_(True),
                )
            )
            if restored
            else None
        )
        other_owner = (
            _find_active_shared_sandbox_owner(
                db,
                merchant_id=eff_merchant,
                commerce_session_id=eff_csess,
                commerce_world_epoch=eff_epoch,
                exclude_session_id=sess.id,
            )
            if is_shared
            else None
        )

        # Prompt 14.9 Fix P1: Require server-side operator authorization before claiming
        # shared sandbox control when operator token is configured or in non-local envs.
        expected_op = settings.experience_operator_token.get_secret_value().strip()
        require_op_auth = bool(expected_op) or (
            settings.app_env.strip().lower() not in LOCAL_DEV_ENVIRONMENTS
        )
        op_authorized = True
        if existing_own_binding is None and require_op_auth:
            provided_op = (x_operator_token or "").strip()
            op_authorized = bool(expected_op) and hmac.compare_digest(provided_op, expected_op)

        # Prevent unsafe handoff to a new controller while unresolved uncertain guards exist
        unresolved_scope_guards = (
            _count_unresolved_guards_for_scope(
                db,
                merchant_id=eff_merchant,
                commerce_session_id=eff_csess,
                commerce_world_epoch=eff_epoch,
            )
            if existing_own_binding is None
            else 0
        )

        if other_owner is not None or not op_authorized or unresolved_scope_guards > 0:
            workspace_role = "READ_ONLY_PREVIEW"
            binding = None
        else:
            binding = ensure_commerce_binding(
                db,
                session_id=sess.id,
                connector_id=settings.commerce_connector_id or "default_ministore",
                merchant_id=eff_merchant,
                commerce_session_id=eff_csess,
                commerce_world_epoch=eff_epoch,
                is_enabled=True,
            )

    db.commit()
    worker_health = get_worker_health(db)
    worker_ok = bool(worker_health.get("worker_healthy", False))
    conn_status = (
        "READ_ONLY_PREVIEW"
        if workspace_role == "READ_ONLY_PREVIEW"
        else _effective_connectivity_status(binding)
    )
    overall = "READY" if (worker_ok and conn_status == "CONNECTED") else "DEGRADED"

    # Configurable public browser-visible MiniStore URL (never internal docker hostname)
    storefront_url = settings.commerce_public_storefront_url.strip() or "http://localhost:3100"
    vnpay = CommerceVnpayCapability()
    if workspace_role == "CONTROLLER" and binding:
        try:
            connector = CommerceReadConnector(
                base_url=settings.commerce_service_base_url,
                service_key=settings.commerce_service_key.get_secret_value(),
                merchant_id=binding.merchant_id,
                commerce_session_id=binding.commerce_session_id,
                world_epoch=binding.commerce_world_epoch,
                timeout_seconds=1,
                max_retries=0,
            )
            vnpay = connector.get_vnpay_capability()
        except (CommerceConnectorError, ValueError):
            pass
    if settings.is_production:
        if any(c.configured or c.verified_sources for c in (vnpay.hosted_sandbox or {}).values()):
            environment_name = "FinShop LIVE · Quan sát thanh toán"
        else:
            environment_name = "FinShop LIVE · Vận hành"
    elif any(c.configured or c.verified_sources for c in (vnpay.hosted_sandbox or {}).values()):
        environment_name = "FinShop LIVE Sandbox · Quan sát thanh toán"
    elif vnpay.vnpay_configured or vnpay.vnpay_evidence_sources:
        environment_name = "FinShop LIVE Sandbox · Quan sát VNPAY"
    elif workspace_role == "READ_ONLY_PREVIEW" or vnpay.vnpay_configured is False:
        environment_name = "FinShop LIVE Sandbox (MOCK)"
    else:
        environment_name = "FinShop LIVE Sandbox"

    return ExperienceBootstrapResponse(
        status=overall,
        restored=restored,
        session={
            "session_id": sess.id,
            "token": sess.token,
            "status": sess.status,
            "expires_at": sess.expires_at.isoformat(),
            "world_epoch": sup_state.world_epoch,
            "workspace_role": workspace_role,
        },
        sandbox={
            "environment_name": environment_name,
            "sandbox_isolation_mode": _sandbox_isolation_mode(eff_csess),
            "workspace_role": workspace_role,
            "merchant_id": binding.merchant_id if binding else eff_merchant,
            "commerce_session_id": eff_csess,
            "commerce_world_epoch": binding.commerce_world_epoch if binding else eff_epoch,
            "binding_id": binding.id if binding else None,
            "connectivity_status": conn_status,
            "storefront_url": storefront_url,
            "vnpay_enabled": vnpay.vnpay_configured is True,
            **vnpay.model_dump(),
        },
        guardian={
            "worker_healthy": worker_ok,
            "supervisor_status": sup_state.status,
            "model_mode": settings.model_mode.value,
            "model_provider": settings.model_provider or "DEMO_RULES",
            "model_name": settings.model_name or "deterministic-demo",
            "autopilot_enabled": bool(sup_state.autopilot_enabled),
        },
    )


@router.get(
    "/overview",
    summary="Read-only session-scoped Guardian Command Center overview (real telemetry & events)",
)
def get_experience_overview(
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Aggregate real session-scoped KPIs, business health, anomalies, approvals & timeline."""
    settings = get_settings()
    sid = current_session.id
    sup_state = ensure_supervisor_state(db, sid)
    epoch = sup_state.world_epoch
    worker_health = get_worker_health(db)

    binding = db.scalar(
        select(CommerceSourceBinding)
        .where(
            CommerceSourceBinding.session_id == sid,
            CommerceSourceBinding.world_epoch == epoch,
            CommerceSourceBinding.is_enabled.is_(True),
        )
        .order_by(CommerceSourceBinding.created_at.desc())
        .limit(1)
    )
    is_read_only_preview = binding is None and bool(settings.commerce_service_base_url.strip())
    if is_read_only_preview:
        other_owner_present = (
            _sandbox_isolation_mode(settings.commerce_session_id) == "SHARED_DEMO_SANDBOX"
            and _find_active_shared_sandbox_owner(
                db,
                merchant_id=settings.commerce_merchant_id,
                commerce_session_id=settings.commerce_session_id,
                commerce_world_epoch=settings.commerce_world_epoch,
                exclude_session_id=sid,
            )
            is not None
        )
        preview_msg_vi = (
            "Sandbox dùng chung đang được điều khiển bởi phiên khác (chế độ chỉ xem)."
            if other_owner_present
            else (
                "Phiên hiện tại đang ở chế độ chỉ xem (READ_ONLY_PREVIEW). "
                "Cần xác thực Operator để điều khiển."
            )
        )
        return {
            "session_id": sid,
            "world_epoch": epoch,
            "workspace_role": "READ_ONLY_PREVIEW",
            "sandbox_isolation_mode": _sandbox_isolation_mode(settings.commerce_session_id),
            "unresolved_uncertainty_guards": 0,
            "updated_at": datetime.now(UTC).isoformat(),
            "guardian": {
                "visual_state": "DISCONNECTED",
                "supervisor_status": "READ_ONLY_PREVIEW",
                "worker_healthy": bool(worker_health.get("worker_healthy", False)),
                "connectivity_status": "READ_ONLY_PREVIEW",
                "model_mode": settings.model_mode.value,
                "model_name": settings.model_name or "deterministic-demo",
                "queued_jobs": 0,
                "last_scan_at": None,
            },
            "kpis": {
                "orders_observed": None,
                "payments_observed": None,
                "active_anomalies": 0,
                "verified_recoveries": 0,
                "pending_approvals": 0,
                "total_anomalies_detected": 0,
                "total_cases": 0,
            },
            "business_health": {
                "telemetry_available": False,
                "has_samples": False,
                "window_id": None,
                "rps": None,
                "p95_latency_ms": None,
                "error_rate": None,
                "outbox_lag": None,
                "unsynced_payments": None,
                "baseline_status": "WARMING_UP",
                "baseline_message_vi": preview_msg_vi,
                "baselines": [],
            },
            "anomalies": [],
            "approvals": [],
            "recovery_commands": [],
            "recent_business_events": [],
            "timeline": [],
        }

    anomalies = list(
        db.scalars(
            select(AnomalyObservation)
            .where(
                AnomalyObservation.session_id == sid,
                AnomalyObservation.world_epoch == epoch,
            )
            .order_by(AnomalyObservation.last_observed_at.desc())
            .limit(25)
        ).all()
    )

    active_anoms = [
        a
        for a in anomalies
        if a.lifecycle_state in ("OBSERVED", "INVESTIGATING", "RECOVERY_PENDING")
    ]
    verified_recs = [
        a
        for a in anomalies
        if a.lifecycle_state == "RECOVERED" and a.verification_verdict == "VERIFIED_RECOVERY"
    ]

    # Prompt 14.7 Fix 4: Derive exact active-world Case IDs so approvals, timeline, and KPIs
    # NEVER leak obsolete incidents/proposals from previous world epochs after Reset!
    epoch_case_id_set: set[str] = {a.linked_case_id for a in anomalies if a.linked_case_id}
    job_case_ids = db.scalars(
        select(SupervisorJob.target_case_id).where(
            SupervisorJob.session_id == sid,
            SupervisorJob.world_epoch == epoch,
            SupervisorJob.target_case_id.is_not(None),
        )
    ).all()
    for cid in job_case_ids:
        if cid:
            epoch_case_id_set.add(cid)
    epoch_case_ids = list(epoch_case_id_set)

    pending_props = (
        list(
            db.scalars(
                select(ActionProposal)
                .where(
                    ActionProposal.session_id == sid,
                    ActionProposal.case_id.in_(epoch_case_ids),
                    ActionProposal.status == ActionProposalStatus.PROPOSED.value,
                )
                .order_by(ActionProposal.created_at.desc())
                .limit(20)
            ).all()
        )
        if epoch_case_ids
        else []
    )

    queued_jobs = int(
        db.scalar(
            select(func.count(SupervisorJob.id)).where(
                SupervisorJob.session_id == sid,
                SupervisorJob.world_epoch == epoch,
                SupervisorJob.status.in_(["QUEUED", "RUNNING"]),
            )
        )
        or 0
    )

    # Real baselines for this session — explicitly distinguish historical vs current-world samples
    baselines = list(
        db.scalars(
            select(BehavioralBaseline)
            .where(BehavioralBaseline.session_id == sid)
            .order_by(BehavioralBaseline.last_updated_at.desc())
            .limit(12)
        ).all()
    )
    sup_upd = sup_state.updated_at
    if sup_upd.tzinfo is None:
        sup_upd = sup_upd.replace(tzinfo=UTC)
    current_world_baselines = [
        b
        for b in baselines
        if epoch == 1
        or (
            (
                b.last_updated_at.replace(tzinfo=UTC)
                if b.last_updated_at.tzinfo is None
                else b.last_updated_at
            )
            >= sup_upd
        )
    ]
    baseline_warm = any(b.sample_count >= 5 for b in current_world_baselines)

    cov = dict(binding.last_scan_coverage_json or {}) if binding else {}
    raw_ow = cov.get("open_world")
    ow: dict[str, Any] = raw_ow if isinstance(raw_ow, dict) else {}
    raw_sig = ow.get("signals")
    sig: dict[str, Any] = raw_sig if isinstance(raw_sig, dict) else {}

    # Real business events observed from MiniStore in active world epoch
    norm_events = list(
        db.scalars(
            select(NormalizedEvent)
            .where(
                NormalizedEvent.session_id == sid,
                NormalizedEvent.world_epoch == epoch,
            )
            .order_by(NormalizedEvent.occurred_at.desc())
            .limit(20)
        ).all()
    )

    # Human-readable Guardian timeline scoped strictly to active world epoch
    activities = list(
        db.scalars(
            select(SupervisorActivity)
            .where(
                SupervisorActivity.session_id == sid,
                SupervisorActivity.world_epoch == epoch,
            )
            .order_by(SupervisorActivity.created_at.desc())
            .limit(25)
        ).all()
    )
    case_events = (
        list(
            db.scalars(
                select(CaseEvent)
                .where(
                    CaseEvent.session_id == sid,
                    CaseEvent.case_id.in_(epoch_case_ids),
                )
                .order_by(CaseEvent.created_at.desc())
                .limit(25)
            ).all()
        )
        if epoch_case_ids
        else []
    )

    timeline_items: list[dict[str, Any]] = []
    for act in activities:
        timeline_items.append(
            {
                "id": act.id,
                "kind": act.kind,
                "label_vi": HUMAN_EVENT_LABELS_VI.get(act.kind, act.title_vi or act.kind),
                "detail_vi": act.detail_vi,
                "case_id": act.case_id,
                "job_id": act.job_id,
                "timestamp": act.created_at.isoformat(),
                "technical_trace": _scrub_sensitive_trace(act.metadata_json or {}),
            }
        )
    for cev in case_events:
        if cev.type in HUMAN_EVENT_LABELS_VI:
            timeline_items.append(
                {
                    "id": cev.id,
                    "kind": cev.type,
                    "label_vi": HUMAN_EVENT_LABELS_VI[cev.type],
                    "detail_vi": str(
                        (cev.payload_json or {}).get("decision_summary")
                        or (cev.payload_json or {}).get("detail")
                        or (cev.payload_json or {}).get("reason")
                        or ""
                    )[:240],
                    "case_id": cev.case_id,
                    "job_id": (cev.payload_json or {}).get("supervisor_job_id"),
                    "timestamp": cev.created_at.isoformat(),
                    "technical_trace": _scrub_sensitive_trace(cev.payload_json or {}),
                }
            )
    timeline_items.sort(key=lambda x: str(x["timestamp"]), reverse=True)

    recovery_cmds = list(
        db.scalars(
            select(RecoveryCommand)
            .where(
                RecoveryCommand.session_id == sid,
                RecoveryCommand.world_epoch == epoch,
            )
            .order_by(RecoveryCommand.updated_at.desc())
            .limit(15)
        ).all()
    )
    unresolved_guards = int(
        db.scalar(
            select(func.count(RecoveryCommand.id)).where(
                RecoveryCommand.session_id == sid,
                or_(
                    RecoveryCommand.state.in_(["EXECUTING", "UNKNOWN_OUTCOME"]),
                    and_(
                        RecoveryCommand.state == "MANUAL_REVIEW",
                        RecoveryCommand.execution_certainty.in_(
                            ["UNKNOWN", "COMMAND_EXECUTION_UNKNOWN"]
                        ),
                        RecoveryCommand.uncertainty_resolved_at.is_(None),
                    ),
                ),
            )
        )
        or 0
    )

    # Derive truthful Guardian visual state (NEVER fake "Monitoring" when disconnected!)
    worker_ok = bool(worker_health.get("worker_healthy", False))
    conn_status = _effective_connectivity_status(binding)
    if not worker_ok and conn_status != "CONNECTED":
        guardian_visual_state = "DISCONNECTED"
    elif pending_props:
        guardian_visual_state = "WAITING_APPROVAL"
    elif any(c.state in ("EXECUTING", "VERIFYING") for c in recovery_cmds):
        guardian_visual_state = "RECOVERING"
    elif queued_jobs > 0 or sup_state.status == "INVESTIGATING":
        guardian_visual_state = "INVESTIGATING"
    elif verified_recs and not active_anoms:
        guardian_visual_state = "VERIFIED"
    else:
        guardian_visual_state = "MONITORING"

    total_cases = (
        int(
            db.scalar(
                select(func.count(Case.id)).where(
                    Case.session_id == sid,
                    Case.id.in_(epoch_case_ids),
                )
            )
            or 0
        )
        if epoch_case_ids
        else 0
    )
    waiting_approval_cases = (
        int(
            db.scalar(
                select(func.count(Case.id)).where(
                    Case.session_id == sid,
                    Case.id.in_(epoch_case_ids),
                    Case.state == CaseState.WAITING_APPROVAL.value,
                )
            )
            or 0
        )
        if epoch_case_ids
        else 0
    )

    now_iso = datetime.now(UTC).isoformat()
    llm_budget_exhausted = (
        sup_state.llm_execution_state == "BUDGET_EXHAUSTED"
        or (
            sup_state.llm_budget_tokens > 0
            and sup_state.llm_tokens_used >= sup_state.llm_budget_tokens
        )
        or (
            sup_state.llm_budget_calls > 0
            and sup_state.llm_calls_count >= sup_state.llm_budget_calls
        )
    )
    friendly_budget_notice = (
        "AI đang tạm giới hạn phân tích nâng cao. Hệ thống vẫn tiếp tục theo dõi các giao dịch và "
        "cảnh báo bất thường."
        if (llm_budget_exhausted and worker_ok and conn_status == "CONNECTED")
        else (
            "AI đang tạm giới hạn phân tích nâng cao. Kiểm tra lại kết nối giám sát để tiếp tục."
            if llm_budget_exhausted
            else None
        )
    )

    return {
        "session_id": sid,
        "world_epoch": epoch,
        "workspace_role": "CONTROLLER",
        "caro_available": bool(
            binding
            and not binding.world_reset_required
            and settings.agent_commerce_adaptive_enabled
        ),
        "sandbox_isolation_mode": _sandbox_isolation_mode(
            binding.commerce_session_id if binding else settings.commerce_session_id
        ),
        "unresolved_uncertainty_guards": unresolved_guards,
        "updated_at": now_iso,
        "freshness_meta": {
            "api_responded_at": now_iso,
            "last_successful_scan_at": (
                binding.last_successful_scan_at.isoformat()
                if (binding and binding.last_successful_scan_at)
                else None
            ),
            "telemetry_window_end": ow.get("window_end"),
            "worker_heartbeat_at": worker_health.get("last_heartbeat_at"),
        },
        "llm_budget": {
            "exhausted": llm_budget_exhausted,
            "execution_state": sup_state.llm_execution_state,
            "calls_used": sup_state.llm_calls_count,
            "budget_calls": sup_state.llm_budget_calls,
            "tokens_used": sup_state.llm_tokens_used,
            "budget_tokens": sup_state.llm_budget_tokens,
            "friendly_notice_vi": friendly_budget_notice,
        },
        "guardian": {
            "visual_state": guardian_visual_state,
            "supervisor_status": sup_state.status,
            "worker_healthy": worker_ok,
            "connectivity_status": conn_status,
            "model_mode": settings.model_mode.value,
            "model_name": settings.model_name or "deterministic-demo",
            "queued_jobs": queued_jobs,
            "last_scan_at": (
                binding.last_successful_scan_at.isoformat()
                if (binding and binding.last_successful_scan_at)
                else None
            ),
        },
        "kpis": {
            "orders_observed": cov.get("orders_scanned"),
            "payments_observed": cov.get("payments_scanned"),
            "active_anomalies": len(active_anoms),
            "verified_recoveries": len(verified_recs),
            "pending_approvals": max(len(pending_props), waiting_approval_cases),
            "total_anomalies_detected": len(anomalies),
            "total_cases": total_cases,
        },
        "business_health": {
            "telemetry_available": bool(ow.get("telemetry_available", False)),
            "has_samples": bool(ow.get("has_samples", False)),
            "window_id": ow.get("window_id"),
            "rps": sig.get("rps"),
            "p95_latency_ms": sig.get("p95_latency_ms"),
            "error_rate": sig.get("error_rate"),
            "outbox_lag": sig.get("outbox_lag"),
            "unsynced_payments": sig.get("unsynced_payments"),
            "baseline_status": "ESTABLISHED" if baseline_warm else "WARMING_UP",
            "baseline_message_vi": (
                "Baseline vận hành bình thường đã được thiết lập từ dữ liệu thực."
                if baseline_warm
                else "Guardian đang thiết lập trạng thái hoạt động bình thường."
            ),
            "baselines": [
                {
                    "metric_name": b.metric_name,
                    "sample_count": b.sample_count,
                    "median": b.median,
                    "mad": b.mad,
                    "updated_at": b.last_updated_at.isoformat(),
                }
                for b in baselines
            ],
        },
        "anomalies": [
            {
                "id": a.id,
                "detector_code": a.detector_code,
                "anomaly_type": a.anomaly_type,
                "severity": a.severity,
                "lifecycle_state": a.lifecycle_state,
                "affected_order_id": a.affected_order_id,
                "affected_payment_id": a.affected_payment_id,
                "linked_case_id": a.linked_case_id,
                "rationale": a.rationale,
                "verification_verdict": a.verification_verdict,
                "recovery_source": a.recovery_source,
                "first_observed_at": a.first_observed_at.isoformat(),
                "last_observed_at": a.last_observed_at.isoformat(),
                "evidence_refs": a.evidence_refs_json or [],
            }
            for a in anomalies
        ],
        "approvals": [
            {
                "proposal_id": p.id,
                "case_id": p.case_id,
                "investigation_run_id": p.investigation_run_id,
                "action_type": p.action_type,
                "risk_level": p.risk_level,
                "status": p.status,
                "params": p.params_json or {},
                "created_at": p.created_at.isoformat(),
            }
            for p in pending_props
        ],
        "recovery_commands": [
            {
                "id": c.id,
                "anomaly_id": c.anomaly_id,
                "case_id": c.case_id,
                "command": c.command,
                "state": c.state,
                "execution_certainty": c.execution_certainty,
                "policy_decision": c.policy_decision,
                "merchant_id": c.merchant_id,
                "commerce_session_id": c.commerce_session_id,
                "world_epoch": c.world_epoch,
                "target_order_id": c.target_order_id,
                "target_payment_id": c.target_payment_id,
                "target_event_id": c.target_event_id,
                "updated_at": c.updated_at.isoformat(),
            }
            for c in recovery_cmds
        ],
        "recent_business_events": [
            {
                "event_id": ev.event_id,
                "event_type": ev.event_type,
                "order_id": ev.order_id,
                "payment_id": ev.payment_id,
                "occurred_at": ev.occurred_at.isoformat(),
            }
            for ev in norm_events
        ],
        "timeline": timeline_items[:30],
    }


@router.post(
    "/scan",
    summary="Trigger a safe read-only monitor observation tick for the current experience session",
)
def trigger_experience_scan(
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Run one bounded scan for the caller's own active controller binding."""
    sid = current_session.id
    sup_state = ensure_supervisor_state(db, sid)
    binding = _require_active_controller_binding(
        db, current_session=current_session, sup_state=sup_state
    )
    if binding is None:
        return {"scanned": False, "connectivity_status": "UNCONFIGURED"}

    summary = run_binding_scan(db, binding=binding, auto_create_cases=True)
    return {
        "scanned": True,
        "connectivity_status": summary.connectivity_status,
        "events_pulled": summary.events_pulled,
        "anomalies_detected": summary.anomalies_detected,
        "cases_created": summary.cases_created,
        "recoveries_verified": summary.recoveries_verified,
        "error": summary.error,
    }


@router.post(
    "/reset",
    summary="Reset only the caller's experience session via world_epoch fencing",
)
def reset_experience_session(
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Increment dashboard world_epoch atomically under row lock without touching other sessions.

    Prompt 14.8 + 14.10 Security Invariants:
    - Fail-closed: caller MUST already hold an active enabled controller binding (READ_ONLY_PREVIEW
      guests can NEVER call /reset to self-elevate to CONTROLLER).
    - Acquires SELECT ... FOR UPDATE on SupervisorState so concurrent resets never lose increments.
    - Cancels old PROPOSED and APPROVED (not yet executed) ActionProposals from prior epochs.
    - Cancels stale QUEUED SupervisorJobs from prior epochs.
    - Preserves unresolved uncertain RecoveryCommand mutation guards intact!
    - Never mutates the external Commerce world epoch.
    """
    sid = current_session.id
    settings = get_settings()

    if settings.commerce_service_base_url.strip():
        owner_lock_key = (
            f"sandbox_owner:{settings.commerce_merchant_id}:"
            f"{settings.commerce_session_id}:{settings.commerce_world_epoch}"
        )
        db.execute(sa_text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": owner_lock_key})

    ensure_supervisor_state(db, sid)
    sup_state = db.scalar(
        select(SupervisorState).where(SupervisorState.session_id == sid).with_for_update()
    )
    if sup_state is None:
        sup_state = ensure_supervisor_state(db, sid)

    # Prompt 14.10 P0 Fix: Fail-closed controller verification BEFORE advancing epoch or binding!
    existing_binding = _require_active_controller_binding(
        db, current_session=current_session, sup_state=sup_state
    )
    prev_epoch = sup_state.world_epoch
    now = datetime.now(UTC)

    # Disable previous-epoch binding cleanly before creating the new epoch binding
    if existing_binding is not None:
        existing_binding.is_enabled = False
        existing_binding.updated_at = now

    # Cancel old PROPOSED and APPROVED (undispatched) ActionProposals before advancing epoch
    old_props = list(
        db.scalars(
            select(ActionProposal).where(
                ActionProposal.session_id == sid,
                ActionProposal.status.in_(
                    [
                        ActionProposalStatus.PROPOSED.value,
                        ActionProposalStatus.APPROVED.value,
                    ]
                ),
            )
        ).all()
    )
    expired_proposals = 0
    for prop in old_props:
        prop.status = ActionProposalStatus.CANCELLED.value
        expired_proposals += 1

    # Cancel stale QUEUED SupervisorJobs from previous world epoch
    old_jobs = list(
        db.scalars(
            select(SupervisorJob).where(
                SupervisorJob.session_id == sid,
                SupervisorJob.world_epoch <= prev_epoch,
                SupervisorJob.status == "QUEUED",
            )
        ).all()
    )
    cancelled_jobs = 0
    for j in old_jobs:
        j.status = "CANCELLED"
        j.updated_at = now
        cancelled_jobs += 1

    # Count unresolved uncertain RecoveryCommand guards (NEVER release on dashboard reset!)
    unresolved_guards = _count_unresolved_guards_for_scope(
        db,
        merchant_id=settings.commerce_merchant_id,
        commerce_session_id=settings.commerce_session_id,
        commerce_world_epoch=settings.commerce_world_epoch,
    )

    sup_state.world_epoch += 1
    sup_state.status = "MONITORING"
    sup_state.updated_at = now

    binding_id: str | None = None
    if settings.commerce_service_base_url.strip():
        b = ensure_commerce_binding(
            db,
            session_id=sid,
            connector_id=settings.commerce_connector_id or "default_ministore",
            merchant_id=settings.commerce_merchant_id,
            commerce_session_id=settings.commerce_session_id,
            commerce_world_epoch=settings.commerce_world_epoch,
            is_enabled=True,
        )
        binding_id = b.id

    db.commit()
    return {
        "session_id": sid,
        "world_epoch": sup_state.world_epoch,
        "dashboard_world_epoch": sup_state.world_epoch,
        "commerce_world_epoch": settings.commerce_world_epoch,
        "binding_id": binding_id,
        "expired_proposals_count": expired_proposals,
        "cancelled_jobs_count": cancelled_jobs,
        "unresolved_guard_count": unresolved_guards,
        "status": "RESET_COMPLETE",
    }


@router.post(
    "/release",
    summary="Safely release shared sandbox control if no unresolved uncertain commands exist",
)
def release_experience_ownership(
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Release shared sandbox ownership ONLY for the active controller when zero guards exist."""
    sid = current_session.id
    settings = get_settings()
    sup_state = ensure_supervisor_state(db, sid)
    _require_active_controller_binding(db, current_session=current_session, sup_state=sup_state)
    unresolved = _count_unresolved_guards_for_scope(
        db,
        merchant_id=settings.commerce_merchant_id,
        commerce_session_id=settings.commerce_session_id,
        commerce_world_epoch=settings.commerce_world_epoch,
    )
    if unresolved > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="UNRESOLVED_UNCERTAINTY_GUARD_BLOCKS_RELEASE",
        )
    bindings = list(
        db.scalars(
            select(CommerceSourceBinding).where(
                CommerceSourceBinding.session_id == sid,
                CommerceSourceBinding.is_enabled.is_(True),
            )
        ).all()
    )
    for b in bindings:
        b.is_enabled = False
        b.updated_at = datetime.now(UTC)
    db.commit()
    return {
        "session_id": sid,
        "released_bindings": len(bindings),
        "status": "OWNERSHIP_RELEASED",
    }


_ANALYTICS_WINDOWS_SECONDS: dict[str, int] = {
    "5m": 300,
    "15m": 900,
    "1h": 3600,
    "24h": 86400,
    "7d": 7 * 86400,
}

_ANALYTICS_BUCKET_SECONDS: dict[str, int] = {
    "5m": 15,
    "15m": 30,
    "1h": 120,
    "24h": 1800,
    "7d": 7200,
}


def _extract_bucket_floats(bucket_items: list[dict[str, Any]], key: str) -> list[float]:
    return [float(it[key]) for it in bucket_items if isinstance(it.get(key), int | float)]


@router.get(
    "/analytics/timeseries",
    summary="Read-only session-scoped business telemetry timeseries (full-window bucketing)",
)
def get_experience_analytics_timeseries(
    window: str = "15m",
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return real persisted telemetry datapoints across the full `[window_start, now]` span.

    - Uses time-bucketing across the entire window instead of truncating at 600 newest rows.
    - Respects metric semantics: AVG for rps/error_rate; MAX peak for p95_latency_ms & backlogs
      (never averages p95 percentiles).
    - Emits explicit null gap markers when consecutive observations are separated by > 2 buckets
      so charts break lines honestly instead of drawing misleading bridges.
    """
    if window not in _ANALYTICS_WINDOWS_SECONDS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"UNSUPPORTED_WINDOW: allowed={sorted(_ANALYTICS_WINDOWS_SECONDS.keys())}",
        )
    sid = current_session.id
    sup_state = ensure_supervisor_state(db, sid)
    epoch = sup_state.world_epoch
    now = datetime.now(UTC)
    window_start = now - timedelta(seconds=_ANALYTICS_WINDOWS_SECONDS[window])
    bucket_sec = _ANALYTICS_BUCKET_SECONDS[window]

    binding = db.scalar(
        select(CommerceSourceBinding).where(
            CommerceSourceBinding.session_id == sid,
            CommerceSourceBinding.world_epoch == epoch,
            CommerceSourceBinding.is_enabled.is_(True),
        )
    )

    obs_rows = list(
        db.scalars(
            select(BusinessObservation)
            .where(
                BusinessObservation.session_id == sid,
                BusinessObservation.world_epoch == epoch,
                BusinessObservation.category == "OPERATIONAL",
                BusinessObservation.observed_at >= window_start,
            )
            .order_by(BusinessObservation.observed_at.asc())
        ).all()
    )

    raw_count = len(obs_rows)
    datapoints: list[dict[str, Any]] = []
    gap_count = 0

    if raw_count <= 120:
        # Preserve exact raw timestamps when sample count fits cleanly within 120 points
        seen_ts: set[str] = set()
        for row in obs_rows:
            ts_iso = row.observed_at.isoformat()
            if ts_iso in seen_ts:
                continue
            seen_ts.add(ts_iso)
            attrs = row.attributes_json or {}
            raw_signals = attrs.get("signals")
            signals: dict[str, Any] = raw_signals if isinstance(raw_signals, dict) else attrs
            datapoints.append(
                {
                    "timestamp": ts_iso,
                    "rps": signals.get("rps"),
                    "p95_latency_ms": signals.get("p95_latency_ms"),
                    "error_rate": signals.get("error_rate"),
                    "outbox_lag": signals.get("outbox_lag"),
                    "unsynced_payments": signals.get("unsynced_payments"),
                }
            )
    else:
        # Full-window time bucketing (covers earliest -> latest across entire [window_start, now])
        buckets: dict[int, list[dict[str, Any]]] = {}
        bucket_latest_ts: dict[int, datetime] = {}
        start_ts = window_start.timestamp()
        for row in obs_rows:
            obs_dt = (
                row.observed_at.replace(tzinfo=UTC)
                if row.observed_at.tzinfo is None
                else row.observed_at
            )
            b_idx = int(max(0.0, obs_dt.timestamp() - start_ts) // bucket_sec)
            attrs = row.attributes_json or {}
            raw_signals = attrs.get("signals")
            signals_b: dict[str, Any] = raw_signals if isinstance(raw_signals, dict) else attrs
            buckets.setdefault(b_idx, []).append(signals_b)
            prev_dt = bucket_latest_ts.get(b_idx)
            if prev_dt is None or obs_dt > prev_dt:
                bucket_latest_ts[b_idx] = obs_dt

        sorted_idxs = sorted(buckets.keys())
        prev_idx: int | None = None
        for idx_pos, b_idx in enumerate(sorted_idxs):
            if prev_idx is not None and (b_idx - prev_idx) > 2:
                # Explicit null gap marker so frontend breaks the chart line honestly
                gap_ts = window_start + timedelta(seconds=(prev_idx + 1) * bucket_sec)
                datapoints.append(
                    {
                        "timestamp": gap_ts.isoformat(),
                        "rps": None,
                        "p95_latency_ms": None,
                        "error_rate": None,
                        "outbox_lag": None,
                        "unsynced_payments": None,
                        "is_gap": True,
                    }
                )
                gap_count += 1
            prev_idx = b_idx
            items = buckets[b_idx]
            rps_v = _extract_bucket_floats(items, "rps")
            p95_v = _extract_bucket_floats(items, "p95_latency_ms")
            err_v = _extract_bucket_floats(items, "error_rate")
            out_v = _extract_bucket_floats(items, "outbox_lag")
            uns_v = _extract_bucket_floats(items, "unsynced_payments")
            is_last_bucket = idx_pos == len(sorted_idxs) - 1
            datapoints.append(
                {
                    "timestamp": bucket_latest_ts[b_idx].isoformat(),
                    "rps": (
                        round(rps_v[-1], 3)
                        if is_last_bucket and rps_v
                        else (round(sum(rps_v) / len(rps_v), 3) if rps_v else None)
                    ),
                    "p95_latency_ms": round(max(p95_v), 2) if p95_v else None,
                    "error_rate": round(sum(err_v) / len(err_v), 4) if err_v else None,
                    "outbox_lag": round(max(out_v), 2) if out_v else None,
                    "unsynced_payments": round(max(uns_v), 2) if uns_v else None,
                }
            )

    # Fallback to latest live scan snapshot ONLY if it actually occurred inside [window_start, now]
    used_snapshot_fallback = False
    if (
        not datapoints
        and binding
        and binding.last_scan_coverage_json
        and binding.last_successful_scan_at
    ):
        scan_dt = (
            binding.last_successful_scan_at.replace(tzinfo=UTC)
            if binding.last_successful_scan_at.tzinfo is None
            else binding.last_successful_scan_at
        )
        raw_ow = (binding.last_scan_coverage_json or {}).get("open_world")
        if (
            scan_dt >= window_start
            and isinstance(raw_ow, dict)
            and raw_ow.get("telemetry_available")
        ):
            raw_sig_ow = raw_ow.get("signals")
            sig: dict[str, Any] = raw_sig_ow if isinstance(raw_sig_ow, dict) else {}
            datapoints.append(
                {
                    "timestamp": scan_dt.isoformat(),
                    "rps": sig.get("rps"),
                    "p95_latency_ms": sig.get("p95_latency_ms"),
                    "error_rate": sig.get("error_rate"),
                    "outbox_lag": sig.get("outbox_lag"),
                    "unsynced_payments": sig.get("unsynced_payments"),
                }
            )
            used_snapshot_fallback = True

    anoms = list(
        db.scalars(
            select(AnomalyObservation)
            .where(
                AnomalyObservation.session_id == sid,
                AnomalyObservation.world_epoch == epoch,
                AnomalyObservation.first_observed_at >= window_start,
            )
            .order_by(AnomalyObservation.first_observed_at.asc())
            .limit(50)
        ).all()
    )
    markers = [
        {
            "anomaly_id": a.id,
            "incident_id": a.id,
            "detector_code": a.detector_code,
            "anomaly_type": a.anomaly_type,
            "detected_at": a.first_observed_at.isoformat(),
            "verified_at": a.verified_recovered_at.isoformat() if a.verified_recovered_at else None,
            "lifecycle_state": a.lifecycle_state,
            "severity": a.severity,
        }
        for a in anoms
    ]

    non_gap_points = [dp for dp in datapoints if not dp.get("is_gap")]
    if not non_gap_points:
        completeness = "EMPTY"
    elif used_snapshot_fallback or len(non_gap_points) == 1:
        completeness = "SNAPSHOT_ONLY"
    elif gap_count > 0:
        completeness = "PARTIAL"
    else:
        completeness = "COMPLETE"

    freshness = "UNKNOWN"
    if binding and binding.last_successful_scan_at:
        last_scan = (
            binding.last_successful_scan_at.replace(tzinfo=UTC)
            if binding.last_successful_scan_at.tzinfo is None
            else binding.last_successful_scan_at
        )
        age_sec = max(0.0, (now - last_scan).total_seconds())
        if age_sec <= 60.0:
            freshness = "FRESH"
        elif age_sec <= 300.0:
            freshness = "AGING"
        else:
            freshness = "STALE"

    return {
        "metadata": {
            "source": "BUSINESS_OBSERVATIONS_AND_MONITOR_SCAN",
            "session_id": sid,
            "world_epoch": epoch,
            "window": window,
            "bucket_seconds": bucket_sec,
            "window_start": window_start.isoformat(),
            "window_end": now.isoformat(),
            "observed_at": now.isoformat(),
            "sample_count": len(non_gap_points),
            "raw_sample_count": raw_count,
            "gap_count": gap_count,
            "aggregation_semantics": {
                "rps": "bucket_mean",
                "error_rate": "bucket_mean",
                "p95_latency_ms": "bucket_peak_p95",
                "outbox_lag": "bucket_peak",
                "unsynced_payments": "bucket_peak",
            },
            "completeness": completeness,
            "freshness": freshness,
        },
        "datapoints": datapoints,
        "incident_markers": markers,
    }


@router.get(
    "/analytics/guardian-impact",
    summary="Read-only deterministic Guardian Impact Report scoped to active session/epoch",
)
def get_experience_guardian_impact(
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Deterministic Guardian impact metrics with explicit definitions and sample sizes."""
    sid = current_session.id
    sup_state = ensure_supervisor_state(db, sid)
    epoch = sup_state.world_epoch
    now = datetime.now(UTC)

    anoms = list(
        db.scalars(
            select(AnomalyObservation).where(
                AnomalyObservation.session_id == sid,
                AnomalyObservation.world_epoch == epoch,
            )
        ).all()
    )
    cmds = list(
        db.scalars(
            select(RecoveryCommand).where(
                RecoveryCommand.session_id == sid,
                RecoveryCommand.world_epoch == epoch,
            )
        ).all()
    )

    detected = len(anoms)
    investigating = sum(
        1 for a in anoms if a.lifecycle_state in ("OBSERVED", "INVESTIGATING", "RECOVERY_PENDING")
    )
    verified_recovered = sum(
        1
        for a in anoms
        if a.lifecycle_state == "RECOVERED" and a.verification_verdict == "VERIFIED_RECOVERY"
    )
    escalated = sum(1 for a in anoms if a.lifecycle_state == "ESCALATED")
    uncertain_outcome = sum(
        1
        for c in cmds
        if c.state == "UNKNOWN_OUTCOME"
        or c.execution_certainty in ("UNKNOWN", "COMMAND_EXECUTION_UNKNOWN")
    )
    policy_denied = sum(1 for c in cmds if str(c.policy_decision or "").upper().startswith("DENY"))

    durations_ms: list[float] = []
    for a in anoms:
        if a.verified_recovered_at is not None and a.first_observed_at is not None:
            t0 = (
                a.first_observed_at.replace(tzinfo=UTC)
                if a.first_observed_at.tzinfo is None
                else a.first_observed_at
            )
            t1 = (
                a.verified_recovered_at.replace(tzinfo=UTC)
                if a.verified_recovered_at.tzinfo is None
                else a.verified_recovered_at
            )
            diff_ms = (t1 - t0).total_seconds() * 1000.0
            if diff_ms >= 0:
                durations_ms.append(round(diff_ms, 1))
    durations_ms.sort()

    median_ms: float | None = None
    p95_ms: float | None = None
    if durations_ms:
        mid = len(durations_ms) // 2
        median_ms = (
            durations_ms[mid]
            if len(durations_ms) % 2 == 1
            else round((durations_ms[mid - 1] + durations_ms[mid]) / 2.0, 1)
        )
        p95_idx = min(len(durations_ms) - 1, int(round(0.95 * (len(durations_ms) - 1))))
        p95_ms = durations_ms[p95_idx]

    commerce: dict[str, Any] | None = None
    settings = get_settings()
    if settings.agent_commerce_adaptive_enabled:
        from app.monitoring.caro_workspace import commerce_impact

        binding = db.scalar(
            select(CommerceSourceBinding).where(
                CommerceSourceBinding.session_id == sid,
                CommerceSourceBinding.world_epoch == epoch,
                CommerceSourceBinding.merchant_id == settings.commerce_merchant_id,
                CommerceSourceBinding.commerce_session_id == settings.commerce_session_id,
                CommerceSourceBinding.is_enabled.is_(True),
                CommerceSourceBinding.world_reset_required.is_(False),
            )
        )
        if binding:
            commerce = commerce_impact(db, binding)
    return {
        **({"commerce": commerce} if commerce is not None else {}),
        "metadata": {
            "source": "FINRESOLVE_DETERMINISTIC_AUDIT_TABLES",
            "session_id": sid,
            "world_epoch": epoch,
            "observed_at": now.isoformat(),
            "sample_count": detected,
            "resolution_sample_count": len(durations_ms),
            "statistical_note": (
                "Cỡ mẫu nhỏ; chỉ mang tính quan sát trong phiên hiện tại."
                if len(durations_ms) < 5
                else "Tính từ các sự cố đã xác minh phục hồi trong phiên."
            ),
        },
        "counts": {
            "detected": detected,
            "investigating_or_open": investigating,
            "verified_recovered": verified_recovered,
            "escalated_to_human": escalated,
            "uncertain_outcome": uncertain_outcome,
            "policy_denied_actions": policy_denied,
        },
        "resolution_latency_ms": {
            "median_ms": median_ms,
            "p95_ms": p95_ms,
            "sample_count": len(durations_ms),
        },
    }


_SEVERITY_RANK: dict[str, int] = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}


def _inc_verdict(inc: dict[str, Any]) -> str:
    verif = inc.get("verification")
    return str(verif.get("verdict") or "") if isinstance(verif, dict) else ""


def _inc_bucket(inc: dict[str, Any]) -> str:
    rec = inc.get("recommended_action")
    return str(rec.get("bucket") or "") if isinstance(rec, dict) else ""


def _inc_linked_case(inc: dict[str, Any]) -> str:
    inv = inc.get("investigation")
    return str(inv.get("linked_case_id") or "") if isinstance(inv, dict) else ""


def _incident_priority_key(inc: dict[str, Any]) -> tuple[int, int, int, str]:
    is_closed = 1 if inc.get("lifecycle_state") in ("RECOVERED", "CLOSED") else 0
    needs_human = 0 if _inc_bucket(inc) in ("NEEDS_DECISION", "NEEDS_INFO", "MANUAL_SUPPORT") else 1
    sev_rank = _SEVERITY_RANK.get(str(inc.get("severity") or "").upper(), 2)
    return (is_closed, needs_human, sev_rank, str(inc.get("last_observed_at") or ""))


def _is_llm_budget_exhausted(sup_state: SupervisorState) -> bool:
    return (
        sup_state.llm_execution_state == "BUDGET_EXHAUSTED"
        or (
            sup_state.llm_budget_tokens > 0
            and sup_state.llm_tokens_used >= sup_state.llm_budget_tokens
        )
        or (
            sup_state.llm_budget_calls > 0
            and sup_state.llm_calls_count >= sup_state.llm_budget_calls
        )
    )


def _load_session_incident_projections(
    db: Session,
    *,
    sid: str,
    epoch: int,
    sup_state: SupervisorState | None = None,
) -> tuple[list[dict[str, Any]], str, bool]:
    """Bulk-load and project all incidents for `(session_id, world_epoch)` without N+1 queries."""
    now = datetime.now(UTC)
    binding = db.scalar(
        select(CommerceSourceBinding).where(
            CommerceSourceBinding.session_id == sid,
            CommerceSourceBinding.world_epoch == epoch,
            CommerceSourceBinding.is_enabled.is_(True),
        )
    )
    freshness = "UNKNOWN"
    source_available = False
    if binding is not None:
        source_available = binding.connectivity_status == "CONNECTED"
        if binding.last_successful_scan_at:
            ls_dt = (
                binding.last_successful_scan_at.replace(tzinfo=UTC)
                if binding.last_successful_scan_at.tzinfo is None
                else binding.last_successful_scan_at
            )
            age_s = max(0.0, (now - ls_dt).total_seconds())
            freshness = "FRESH" if age_s <= 60.0 else ("AGING" if age_s <= 300.0 else "STALE")

    anoms = list(
        db.scalars(
            select(AnomalyObservation)
            .where(
                AnomalyObservation.session_id == sid,
                AnomalyObservation.world_epoch == epoch,
            )
            .order_by(AnomalyObservation.last_observed_at.desc())
        ).all()
    )
    if not anoms:
        return [], freshness, source_available

    case_ids = list({a.linked_case_id for a in anoms if a.linked_case_id})
    cases_by_id: dict[str, Case] = {}
    approvals_by_case: dict[str, list[ActionProposal]] = {}
    ev_count_by_case: dict[str, int] = {}
    job_status_by_case: dict[str, str] = {}

    if case_ids:
        for c in db.scalars(
            select(Case).where(Case.session_id == sid, Case.id.in_(case_ids))
        ).all():
            cases_by_id[c.id] = c

        for p in db.scalars(
            select(ActionProposal).where(
                ActionProposal.session_id == sid,
                ActionProposal.case_id.in_(case_ids),
            )
        ).all():
            if p.case_id:
                approvals_by_case.setdefault(p.case_id, []).append(p)

        for ev_row in db.execute(
            select(Evidence.case_id, func.count(Evidence.id))
            .where(Evidence.session_id == sid, Evidence.case_id.in_(case_ids))
            .group_by(Evidence.case_id)
        ).all():
            ev_count_by_case[str(ev_row[0])] = int(ev_row[1])

        for j in db.scalars(
            select(SupervisorJob)
            .where(
                SupervisorJob.session_id == sid,
                SupervisorJob.world_epoch == epoch,
                SupervisorJob.target_case_id.in_(case_ids),
            )
            .order_by(SupervisorJob.updated_at.desc())
        ).all():
            if j.target_case_id and j.target_case_id not in job_status_by_case:
                job_status_by_case[j.target_case_id] = j.status

    rc_rows = list(
        db.scalars(
            select(RecoveryCommand)
            .where(
                RecoveryCommand.session_id == sid,
                RecoveryCommand.world_epoch == epoch,
            )
            .order_by(RecoveryCommand.created_at.desc())
        ).all()
    )
    rc_by_anom: dict[str, list[RecoveryCommand]] = {}
    rc_by_case_only: dict[str, list[RecoveryCommand]] = {}
    for rc in rc_rows:
        if rc.anomaly_id:
            rc_by_anom.setdefault(rc.anomaly_id, []).append(rc)
        elif rc.case_id:
            rc_by_case_only.setdefault(rc.case_id, []).append(rc)

    effective_sup = sup_state or ensure_supervisor_state(db, sid)
    budget_exhausted = _is_llm_budget_exhausted(effective_sup)
    worker_health = get_worker_health(db)
    worker_online = bool(worker_health.get("online", True))

    projections: list[dict[str, Any]] = []
    for a in anoms:
        cid = a.linked_case_id
        cmds = list(rc_by_anom.get(a.id, []))
        if cid and cid in rc_by_case_only:
            cmds.extend(rc_by_case_only[cid])
        projections.append(
            build_business_incident(
                anom=a,
                linked_case=cases_by_id.get(cid) if cid else None,
                recovery_commands=cmds,
                approvals=approvals_by_case.get(cid, []) if cid else [],
                active_job_status=job_status_by_case.get(cid) if cid else None,
                evidence_count=ev_count_by_case.get(cid, 0) if cid else 0,
                source_available=source_available,
                freshness=freshness,
                llm_budget_exhausted=budget_exhausted,
                llm_execution_state=effective_sup.llm_execution_state,
                worker_online=worker_online,
            )
        )
    return projections, freshness, source_available


@router.get(
    "/incidents/summary",
    summary="Executive business incident summary strictly scoped to active session/epoch",
)
def get_experience_incidents_summary(
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return concise executive summary sentence and real category/urgency counts."""
    sid = current_session.id
    sup_state = ensure_supervisor_state(db, sid)
    epoch = sup_state.world_epoch
    budget_exhausted = _is_llm_budget_exhausted(sup_state)
    projections, freshness, source_available = _load_session_incident_projections(
        db, sid=sid, epoch=epoch, sup_state=sup_state
    )

    total = len(projections)
    verified_recovered = sum(
        1
        for inc in projections
        if inc["lifecycle_state"] == "RECOVERED" and _inc_verdict(inc) == "VERIFIED_RECOVERY"
    )
    active = sum(1 for inc in projections if inc["lifecycle_state"] not in ("RECOVERED", "CLOSED"))
    needs_user = sum(
        1
        for inc in projections
        if _inc_bucket(inc) in ("NEEDS_DECISION", "NEEDS_INFO", "MANUAL_SUPPORT")
        and inc["lifecycle_state"] not in ("RECOVERED", "CLOSED")
    )
    ai_handling = sum(1 for inc in projections if _inc_bucket(inc) == "AI_HANDLING")
    queued_count = sum(1 for inc in projections if inc.get("execution_state") == "QUEUED")
    paused_count = sum(
        1
        for inc in projections
        if inc.get("execution_state") in ("BUDGET_EXHAUSTED", "PROVIDER_UNAVAILABLE")
    )
    escalated = sum(1 for inc in projections if inc["lifecycle_state"] == "ESCALATED")

    by_category: dict[str, dict[str, int]] = {}
    for inc in projections:
        cat = str(inc["category"])
        slot = by_category.setdefault(cat, {"total": 0, "active": 0})
        slot["total"] += 1
        if inc["lifecycle_state"] not in ("RECOVERED", "CLOSED"):
            slot["active"] += 1

    binding = db.scalar(
        select(CommerceSourceBinding).where(
            CommerceSourceBinding.session_id == sid,
            CommerceSourceBinding.world_epoch == epoch,
            CommerceSourceBinding.is_enabled.is_(True),
        )
    )
    ow = (binding.last_scan_coverage_json or {}).get("open_world") if binding else None
    telemetry_available = bool(isinstance(ow, dict) and ow.get("telemetry_available"))

    return {
        "session_id": sid,
        "world_epoch": epoch,
        "freshness": freshness,
        "source_available": source_available,
        "telemetry_available": telemetry_available,
        "executive_summary_vi": build_executive_summary_vi(
            active_count=active,
            needs_user_count=needs_user,
            ai_handling_count=ai_handling,
            verified_recovered_count=verified_recovered,
            telemetry_available=telemetry_available or source_available,
            freshness=freshness,
            queued_count=queued_count,
            budget_exhausted=budget_exhausted,
        ),
        "llm_budget_exhausted": budget_exhausted,
        "counts": {
            "total": total,
            "active": active,
            "needs_user": needs_user,
            "ai_handling": ai_handling,
            "queued": queued_count,
            "paused": paused_count,
            "verified_recovered": verified_recovered,
            "escalated": escalated,
            "by_category": by_category,
        },
        "observed_at": datetime.now(UTC).isoformat(),
    }


@router.get(
    "/incidents",
    summary="Server-side paginated, searchable, filterable & grouped Incident Management API",
)
def list_experience_incidents(
    page: int = 1,
    page_size: int = 20,
    search: str | None = None,
    category: str | None = None,
    reason_code: str | None = None,
    status_filter: str | None = None,
    severity: str | None = None,
    grouped: bool = True,
    sort_by: str = "priority",
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return structured Business Incidents with server-side filtering, grouping, and pagination."""
    sid = current_session.id
    sup_state = ensure_supervisor_state(db, sid)
    epoch = sup_state.world_epoch
    safe_page = max(1, page)
    safe_size = max(1, min(100, page_size))

    all_incidents, freshness, source_available = _load_session_incident_projections(
        db, sid=sid, epoch=epoch
    )

    # Global summary counts (before status_filter so quick filter badges stay truthful)
    summary_counts = {
        "all": len(all_incidents),
        "needs_user": sum(
            1
            for i in all_incidents
            if _inc_bucket(i) in ("NEEDS_DECISION", "NEEDS_INFO", "MANUAL_SUPPORT")
            and i["lifecycle_state"] not in ("RECOVERED", "CLOSED")
        ),
        "ai_handling": sum(1 for i in all_incidents if _inc_bucket(i) == "AI_HANDLING"),
        "monitoring": sum(1 for i in all_incidents if i["lifecycle_state"] == "OBSERVED"),
        "recovered": sum(
            1
            for i in all_incidents
            if i["lifecycle_state"] == "RECOVERED" and _inc_verdict(i) == "VERIFIED_RECOVERY"
        ),
        "needs_support": sum(1 for i in all_incidents if i["lifecycle_state"] == "ESCALATED"),
    }

    filtered = all_incidents
    if category and category.upper() != "ALL":
        cat_u = category.strip().upper()
        filtered = [i for i in filtered if str(i["category"]).upper() == cat_u]
    if reason_code:
        rc_u = reason_code.strip().upper()
        filtered = [i for i in filtered if str(i["reason_code"]).upper() == rc_u]
    if severity and severity.upper() != "ALL":
        sev_u = severity.strip().upper()
        filtered = [i for i in filtered if str(i["severity"]).upper() == sev_u]
    if status_filter and status_filter.upper() != "ALL":
        sf = status_filter.strip().upper()
        if sf == "ACTIVE":
            filtered = [i for i in filtered if i["lifecycle_state"] not in ("RECOVERED", "CLOSED")]
        elif sf == "NEEDS_USER":
            filtered = [
                i
                for i in filtered
                if _inc_bucket(i) in ("NEEDS_DECISION", "NEEDS_INFO", "MANUAL_SUPPORT")
                and i["lifecycle_state"] not in ("RECOVERED", "CLOSED")
            ]
        elif sf == "AI_HANDLING":
            filtered = [i for i in filtered if _inc_bucket(i) == "AI_HANDLING"]
        elif sf == "MONITORING":
            filtered = [i for i in filtered if i["lifecycle_state"] == "OBSERVED"]
        elif sf == "RECOVERED":
            filtered = [i for i in filtered if i["lifecycle_state"] == "RECOVERED"]
        elif sf == "NEEDS_SUPPORT":
            filtered = [i for i in filtered if i["lifecycle_state"] == "ESCALATED"]
        else:
            filtered = [i for i in filtered if str(i["lifecycle_state"]).upper() == sf]

    if search and search.strip():
        q = search.strip().lower()
        filtered = [
            i
            for i in filtered
            if q
            in " ".join(
                [
                    str(i.get("title_vi") or ""),
                    str(i.get("summary_vi") or ""),
                    str(i.get("reason_code") or ""),
                    str(i.get("anomaly_type") or ""),
                    str(i.get("affected_order_id") or ""),
                    str(i.get("affected_payment_id") or ""),
                    _inc_linked_case(i),
                    str(i.get("incident_id") or ""),
                ]
            ).lower()
        ]

    # Sort: priority puts active & user-actionable incidents first (never buried by history)
    if sort_by == "oldest":
        filtered.sort(key=lambda i: str(i.get("first_observed_at") or ""))
    elif sort_by == "newest":
        filtered.sort(key=lambda i: str(i.get("last_observed_at") or ""), reverse=True)
    else:
        filtered.sort(key=_incident_priority_key)

    groups_all = group_business_incidents(filtered) if grouped else []
    offset = (safe_page - 1) * safe_size
    paged_items = filtered[offset : offset + safe_size]
    paged_groups = groups_all[offset : offset + safe_size] if grouped else []
    total_target = len(groups_all) if grouped else len(filtered)

    return {
        "session_id": sid,
        "world_epoch": epoch,
        "freshness": freshness,
        "source_available": source_available,
        "page": safe_page,
        "page_size": safe_size,
        "total": len(filtered),
        "total_groups": len(groups_all),
        "has_more": (offset + safe_size) < total_target,
        "summary_counts": summary_counts,
        "items": paged_items,
        "groups": paged_groups,
        "observed_at": datetime.now(UTC).isoformat(),
    }


@router.get(
    "/incidents/{anomaly_id}",
    summary="Read-only scoped incident detail (decoupled from overview list lifecycle)",
)
def get_experience_incident_detail(
    anomaly_id: str,
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return full, session-scoped details for a single anomaly incident.

    Decoupled from `/experience/overview` pagination so opening a historical,
    recovered, or escalated incident never fails with a blank or stale drawer.
    """
    sid = current_session.id
    anom = db.scalar(
        select(AnomalyObservation).where(
            AnomalyObservation.id == anomaly_id,
            AnomalyObservation.session_id == sid,
        )
    )
    if anom is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="INCIDENT_NOT_FOUND",
        )

    linked_case: Case | None = None
    if anom.linked_case_id:
        linked_case = db.scalar(
            select(Case).where(
                Case.id == anom.linked_case_id,
                Case.session_id == sid,
            )
        )

    evidences: list[dict[str, Any]] = []
    approvals: list[dict[str, Any]] = []
    verifications: list[dict[str, Any]] = []
    timeline_items: list[dict[str, Any]] = []
    policy_trace = None

    if linked_case is not None:
        ev_rows = list(
            db.scalars(
                select(Evidence)
                .where(
                    Evidence.case_id == linked_case.id,
                    Evidence.session_id == sid,
                )
                .order_by(Evidence.observed_at.asc())
                .limit(50)
            ).all()
        )
        for ev in ev_rows:
            evidences.append(
                {
                    "id": ev.id,
                    "kind": ev.kind,
                    "source": ev.source,
                    "source_ref": ev.source_ref,
                    "confidence": ev.confidence,
                    "observed_at": ev.observed_at.isoformat(),
                    "payload_json": _scrub_sensitive_trace(ev.payload_json or {}),
                }
            )

        prop_rows = list(
            db.scalars(
                select(ActionProposal)
                .where(
                    ActionProposal.case_id == linked_case.id,
                    ActionProposal.session_id == sid,
                )
                .order_by(ActionProposal.created_at.desc())
                .limit(20)
            ).all()
        )
        for p in prop_rows:
            approvals.append(
                {
                    "proposal_id": p.id,
                    "case_id": p.case_id,
                    "action_type": p.action_type,
                    "risk_level": p.risk_level,
                    "status": p.status,
                    "expected_version": p.expected_version,
                    "params_json": _scrub_sensitive_trace(p.params_json or {}),
                    "evidence_refs": list(p.evidence_refs or []),
                    "created_at": p.created_at.isoformat(),
                }
            )

        verif_rows = list(
            db.scalars(
                select(Verification)
                .where(Verification.case_id == linked_case.id)
                .order_by(Verification.checked_at.desc())
                .limit(10)
            ).all()
        )
        for v in verif_rows:
            verifications.append(
                {
                    "id": v.id,
                    "case_version": v.case_version,
                    "verdict": v.verdict,
                    "postconditions_json": _scrub_sensitive_trace(v.postconditions_json or {}),
                    "checked_at": v.checked_at.isoformat(),
                }
            )

        acts = list(
            db.scalars(
                select(SupervisorActivity)
                .where(
                    SupervisorActivity.session_id == sid,
                    SupervisorActivity.case_id == linked_case.id,
                )
                .order_by(SupervisorActivity.created_at.desc())
                .limit(30)
            ).all()
        )
        for act in acts:
            timeline_items.append(
                {
                    "id": act.id,
                    "kind": act.kind,
                    "label_vi": HUMAN_EVENT_LABELS_VI.get(act.kind, act.title_vi or act.kind),
                    "detail_vi": act.detail_vi,
                    "timestamp": act.created_at.isoformat(),
                    "technical_trace": _scrub_sensitive_trace(act.metadata_json or {}),
                }
            )

        case_evs = list(
            db.scalars(
                select(CaseEvent)
                .where(
                    CaseEvent.session_id == sid,
                    CaseEvent.case_id == linked_case.id,
                )
                .order_by(CaseEvent.created_at.desc())
                .limit(30)
            ).all()
        )
        policy_trace = incident_policy_trace(
            case_evs, session_id=sid, case_id=linked_case.id, epoch=anom.world_epoch
        )
        for cev in case_evs:
            timeline_items.append(
                {
                    "id": cev.id,
                    "kind": cev.type,
                    "label_vi": HUMAN_EVENT_LABELS_VI.get(cev.type, cev.type),
                    "detail_vi": str(
                        (cev.payload_json or {}).get("decision_summary")
                        or (cev.payload_json or {}).get("detail")
                        or (cev.payload_json or {}).get("rationale")
                        or ""
                    ),
                    "timestamp": cev.created_at.isoformat(),
                    "technical_trace": _scrub_sensitive_trace(cev.payload_json or {}),
                }
            )
        timeline_items.sort(key=lambda item: str(item.get("timestamp") or ""), reverse=True)

    # Strictly linked recovery commands (by anomaly_id OR linked_case_id)
    rc_filter = (
        or_(
            RecoveryCommand.anomaly_id == anom.id,
            RecoveryCommand.case_id == linked_case.id,
        )
        if linked_case is not None
        else (RecoveryCommand.anomaly_id == anom.id)
    )
    rc_rows = list(
        db.scalars(
            select(RecoveryCommand)
            .where(
                RecoveryCommand.session_id == sid,
                rc_filter,
            )
            .order_by(RecoveryCommand.created_at.desc())
            .limit(20)
        ).all()
    )

    # Project full structured Business Incident (Prompt 15.4)
    active_job_status: str | None = None
    if linked_case is not None:
        latest_job = db.scalar(
            select(SupervisorJob)
            .where(
                SupervisorJob.session_id == sid,
                SupervisorJob.target_case_id == linked_case.id,
            )
            .order_by(SupervisorJob.updated_at.desc())
        )
        if latest_job is not None:
            active_job_status = latest_job.status

    prop_models = (
        list(
            db.scalars(
                select(ActionProposal)
                .where(
                    ActionProposal.case_id == linked_case.id,
                    ActionProposal.session_id == sid,
                )
                .order_by(ActionProposal.created_at.desc())
                .limit(20)
            ).all()
        )
        if linked_case is not None
        else []
    )

    sup_state_det = ensure_supervisor_state(db, sid)
    worker_health_det = get_worker_health(db)
    incident_projection = build_business_incident(
        anom=anom,
        linked_case=linked_case,
        recovery_commands=rc_rows,
        approvals=prop_models,
        active_job_status=active_job_status,
        evidence_count=len(evidences),
        llm_budget_exhausted=_is_llm_budget_exhausted(sup_state_det),
        llm_execution_state=sup_state_det.llm_execution_state,
        worker_online=bool(worker_health_det.get("online", True)),
    )

    return {
        "incident": incident_projection,
        "anomaly": {
            "id": anom.id,
            "merchant_id": anom.merchant_id,
            "detector_code": anom.detector_code,
            "anomaly_type": anom.anomaly_type,
            "severity": anom.severity,
            "lifecycle_state": anom.lifecycle_state,
            "world_epoch": anom.world_epoch,
            "affected_order_id": anom.affected_order_id,
            "affected_payment_id": anom.affected_payment_id,
            "affected_entities": _scrub_sensitive_trace(anom.affected_entities_json or {}),
            "rationale": anom.rationale,
            "evidence_refs": list(anom.evidence_refs_json or []),
            "linked_case_id": anom.linked_case_id,
            "recovery_source": anom.recovery_source,
            "verification_verdict": anom.verification_verdict,
            "occurrence_count": anom.occurrence_count,
            "first_observed_at": anom.first_observed_at.isoformat(),
            "last_observed_at": anom.last_observed_at.isoformat(),
            "verified_recovered_at": (
                anom.verified_recovered_at.isoformat() if anom.verified_recovered_at else None
            ),
        },
        "case": (
            {
                "id": linked_case.id,
                "type": linked_case.type,
                "goal": linked_case.goal,
                "state": linked_case.state,
                "version": linked_case.version,
                "source_system": linked_case.source_system,
                "created_at": linked_case.created_at.isoformat(),
                "updated_at": linked_case.updated_at.isoformat(),
                "verifications": verifications,
            }
            if linked_case is not None
            else None
        ),
        "evidences": evidences,
        "recovery_commands": [
            {
                "id": rc.id,
                "anomaly_id": rc.anomaly_id,
                "case_id": rc.case_id,
                "command": rc.command,
                "command_vi": label_recovery_command_vi(rc.command),
                "state": rc.state,
                "state_vi": label_recovery_state_vi(rc.state),
                "policy_decision": rc.policy_decision,
                "policy_decision_vi": label_policy_decision_vi(rc.policy_decision),
                "execution_certainty": rc.execution_certainty,
                "execution_certainty_vi": label_execution_certainty_vi(rc.execution_certainty),
                "linkage_confidence": (
                    "DIRECT_ANOMALY_ID" if rc.anomaly_id == anom.id else "CASE_FALLBACK"
                ),
                "http_status": rc.http_status,
                "verification_json": _scrub_sensitive_trace(rc.verification_json or {}),
                "created_at": rc.created_at.isoformat(),
                "updated_at": rc.updated_at.isoformat(),
            }
            for rc in rc_rows
        ],
        "approvals": approvals,
        "timeline": timeline_items[:40],
        "policy_trace": policy_trace,
        "observed_at": datetime.now(UTC).isoformat(),
    }


@router.get(
    "/incidents/{anomaly_id}/timeline",
    summary="Read-only scoped timeline for a single incident",
)
def get_experience_incident_timeline(
    anomaly_id: str,
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    detail = get_experience_incident_detail(anomaly_id, current_session=current_session, db=db)
    return {
        "incident_id": anomaly_id,
        "timeline": detail["timeline"],
        "observed_at": detail["observed_at"],
    }


@router.get(
    "/incidents/{anomaly_id}/evidence",
    summary="Read-only scoped evidence records for a single incident",
)
def get_experience_incident_evidence(
    anomaly_id: str,
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    detail = get_experience_incident_detail(anomaly_id, current_session=current_session, db=db)
    return {
        "incident_id": anomaly_id,
        "observed_facts": detail["incident"]["observed_facts"],
        "evidences": detail["evidences"],
        "observed_at": detail["observed_at"],
    }


def _resolve_business_connector(
    db: Session,
    *,
    sid: str,
    epoch: int,
) -> tuple[CommerceSourceBinding | None, CommerceReadConnector | None]:
    """Resolve server-side CommerceReadConnector for the caller's active session binding."""
    binding = db.scalar(
        select(CommerceSourceBinding).where(
            CommerceSourceBinding.session_id == sid,
            CommerceSourceBinding.world_epoch == epoch,
            CommerceSourceBinding.is_enabled.is_(True),
        )
    )
    if binding is None or not binding.base_url:
        return binding, None
    try:
        return binding, build_connector_for_binding(binding)
    except Exception:  # noqa: BLE001
        return binding, None


def _index_incidents_by_entity(
    projections: list[dict[str, Any]],
) -> tuple[
    dict[str, list[dict[str, Any]]],
    dict[str, list[dict[str, Any]]],
    dict[str, list[dict[str, Any]]],
    dict[str, list[dict[str, Any]]],
]:
    """Index active vs historical incidents per order_id and payment_id (multi-incident safe)."""
    active_by_order: dict[str, list[dict[str, Any]]] = {}
    hist_by_order: dict[str, list[dict[str, Any]]] = {}
    active_by_payment: dict[str, list[dict[str, Any]]] = {}
    hist_by_payment: dict[str, list[dict[str, Any]]] = {}

    for inc in projections:
        is_closed = inc.get("lifecycle_state") in ("RECOVERED", "CLOSED")
        oid = inc.get("affected_order_id")
        pid = inc.get("affected_payment_id")
        if isinstance(oid, str) and oid:
            (hist_by_order if is_closed else active_by_order).setdefault(oid, []).append(inc)
        if isinstance(pid, str) and pid:
            (hist_by_payment if is_closed else active_by_payment).setdefault(pid, []).append(inc)
    return active_by_order, hist_by_order, active_by_payment, hist_by_payment


@router.get(
    "/business/summary",
    summary="Real MiniStore business summary scoped to active session binding",
)
def get_experience_business_summary(
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return accurate, complete order, payment, refund, and inventory aggregates from MiniStore."""
    from app.incidents.payment_status import reconcile_order_payment_status

    sid = current_session.id
    sup_state = ensure_supervisor_state(db, sid)
    epoch = sup_state.world_epoch
    _, conn = _resolve_business_connector(db, sid=sid, epoch=epoch)
    projections, _, _ = _load_session_incident_projections(
        db, sid=sid, epoch=epoch, sup_state=sup_state
    )
    active_by_order, _, _, _ = _index_incidents_by_entity(projections)

    def _unavailable(note_vi: str) -> dict[str, Any]:
        return {
            "source_available": False,
            "completeness": "UNAVAILABLE",
            "world_epoch": epoch,
            "counts": {
                "total_orders": None,
                "orders_by_status": {},
                "confirmed_payments_count": None,
                "confirmed_payments_value_vnd": None,
                "payment_success_rate_pct": None,
                "payment_attempt_success_rate_pct": None,
                "paid_orders_rate_pct": None,
                "pending_orders": None,
                "refunds_count": None,
                "refunds_value_vnd": None,
                "completed_refunds_value_vnd": None,
                "pending_refunds_value_vnd": None,
                "orders_with_active_issues": len(active_by_order),
                "inventory_items": None,
            },
            "note_vi": note_vi,
            "observed_at": datetime.now(UTC).isoformat(),
        }

    if conn is None:
        return _unavailable("Chưa kết nối được nguồn dữ liệu cửa hàng.")

    try:
        orders, obs_at, orders_complete = conn.list_all_orders()
        payments, _, pays_complete = conn.list_all_payments()
        refunds, _, refs_complete = conn.list_all_refunds()
        inventory, _ = conn.get_inventory()
    except CommerceConnectorError:
        return _unavailable("Nguồn dữ liệu cửa hàng tạm thời không phản hồi.")

    is_complete = orders_complete and pays_complete and refs_complete
    succeeded_pays = [p for p in payments if str(p.get("status") or "").upper() == "SUCCEEDED"]
    confirmed_pay_value = sum(int(p.get("amount_vnd") or 0) for p in succeeded_pays)

    orders_by_status: dict[str, int] = {}
    for o in orders:
        st = str(o.get("status") or "UNKNOWN").upper()
        orders_by_status[st] = orders_by_status.get(st, 0) + 1

    pending_orders = sum(
        orders_by_status.get(st, 0) for st in ("PENDING_PAYMENT", "CONFIRMED", "PROCESSING")
    )
    # Financial rule: NEVER add PENDING refunds into completed refunded value!
    completed_refunds_value = sum(
        int(r.get("amount_vnd") or 0)
        for r in refunds
        if str(r.get("status") or "").upper() == "SUCCEEDED"
    )
    pending_refunds_value = sum(
        int(r.get("amount_vnd") or 0)
        for r in refunds
        if str(r.get("status") or "").upper() == "PENDING"
    )
    attempt_success_rate = (
        round((len(succeeded_pays) / len(payments)) * 100.0, 1) if len(payments) > 0 else None
    )

    pays_by_order: dict[str, list[dict[str, Any]]] = {}
    for p in payments:
        oid_p = str(p.get("order_id") or "")
        if oid_p:
            pays_by_order.setdefault(oid_p, []).append(p)
    paid_orders_count = sum(
        1
        for o in orders
        if reconcile_order_payment_status(
            o,
            pays_by_order.get(str(o.get("id") or ""), []),
            payments_complete=pays_complete,
            refunds_complete=refs_complete,
        ).status
        in ("PAID", "PARTIALLY_REFUNDED", "REFUNDED")
    )
    paid_orders_rate = (
        round((paid_orders_count / len(orders)) * 100.0, 1) if len(orders) > 0 else None
    )

    return {
        "source_available": True,
        "completeness": "COMPLETE" if is_complete else "TRUNCATED",
        "world_epoch": epoch,
        "truncated_at_limit": not is_complete,
        "counts": {
            "total_orders": len(orders),
            "orders_by_status": orders_by_status,
            "confirmed_payments_count": len(succeeded_pays),
            "total_payment_attempts": len(payments),
            "confirmed_payments_value_vnd": confirmed_pay_value,
            "payment_success_rate_pct": attempt_success_rate,
            "payment_attempt_success_rate_pct": attempt_success_rate,
            "paid_orders_count": paid_orders_count,
            "paid_orders_rate_pct": paid_orders_rate,
            "pending_orders": pending_orders,
            "refunds_count": len(refunds),
            "refunds_value_vnd": completed_refunds_value,
            "completed_refunds_value_vnd": completed_refunds_value,
            "pending_refunds_value_vnd": pending_refunds_value,
            "orders_with_active_issues": len(active_by_order),
            "inventory_items": len(inventory),
        },
        "note_vi": (
            "Tổng giá trị thanh toán đã xác nhận (chưa trừ hoàn tiền — không phải doanh thu thuần)."
            if is_complete
            else "Dữ liệu hiển thị là tập con trong giới hạn trang truy vấn hiện tại."
        ),
        "observed_at": obs_at.isoformat(),
    }


@router.get(
    "/business/orders",
    summary="Deduplicated MiniStore orders with full pagination & authoritative payment status",
)
def list_experience_business_orders(
    page: int = 1,
    page_size: int = 20,
    search: str | None = None,
    status_filter: str | None = None,
    only_issues: bool = False,
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return 1 unique row per order_id across ALL pages with authoritative payment status."""
    from app.incidents.payment_status import reconcile_order_payment_status

    sid = current_session.id
    sup_state = ensure_supervisor_state(db, sid)
    epoch = sup_state.world_epoch
    safe_page = max(1, page)
    safe_size = max(1, min(100, page_size))
    _, conn = _resolve_business_connector(db, sid=sid, epoch=epoch)
    projections, _, _ = _load_session_incident_projections(
        db, sid=sid, epoch=epoch, sup_state=sup_state
    )
    active_by_order, hist_by_order, _, _ = _index_incidents_by_entity(projections)

    if conn is None:
        return {
            "source_available": False,
            "completeness": "UNAVAILABLE",
            "page": safe_page,
            "page_size": safe_size,
            "total": None,
            "has_more": False,
            "items": [],
            "observed_at": datetime.now(UTC).isoformat(),
        }

    try:
        raw_orders, obs_at, orders_complete = conn.list_all_orders()
        raw_payments, _, pays_complete = conn.list_all_payments()
    except CommerceConnectorError:
        return {
            "source_available": False,
            "completeness": "UNAVAILABLE",
            "page": safe_page,
            "page_size": safe_size,
            "total": None,
            "has_more": False,
            "items": [],
            "observed_at": datetime.now(UTC).isoformat(),
        }

    pays_by_order: dict[str, list[dict[str, Any]]] = {}
    for p in raw_payments:
        oid_p = str(p.get("order_id") or "")
        if oid_p:
            pays_by_order.setdefault(oid_p, []).append(p)

    # Strictly deduplicate by order_id (1 order = 1 row) with authoritative payment reconciliation
    seen_ids: set[str] = set()
    rows: list[dict[str, Any]] = []
    for o in raw_orders:
        oid = str(o.get("id") or "")
        if not oid or oid in seen_ids:
            continue
        seen_ids.add(oid)
        act_incs = active_by_order.get(oid, [])
        hist_incs = hist_by_order.get(oid, [])
        raw_ord_pays = o.get("payments")
        order_pays: list[dict[str, Any]] = pays_by_order.get(oid) or (
            list(raw_ord_pays) if isinstance(raw_ord_pays, list) else []
        )
        pay_rec = reconcile_order_payment_status(
            o,
            order_pays,
            payments_complete=pays_complete,
        )
        raw_total = (
            o.get("total_vnd")
            if o.get("total_vnd") is not None
            else (
                o.get("total_amount_vnd")
                if o.get("total_amount_vnd") is not None
                else o.get("amount_vnd")
            )
        )
        rows.append(
            {
                "order_id": oid,
                "status": str(o.get("status") or ""),
                "payment_status": pay_rec.status,
                "payment_attempts_count": pay_rec.attempts_count,
                "payment_contradiction": pay_rec.has_contradiction,
                "payment_contradiction_reason": pay_rec.contradiction_reason,
                "total_amount_vnd": int(raw_total) if raw_total is not None else None,
                "currency": str(o.get("currency") or "VND"),
                "customer_name": str(o.get("customer_name") or "Khách lẻ"),
                "items_count": len(o.get("items") or [])
                if isinstance(o.get("items"), list)
                else (int(o["item_count"]) if o.get("item_count") is not None else None),
                "reconciliation_status": o.get("reconciliation_status"),
                "created_at": o.get("created_at"),
                "updated_at": o.get("updated_at"),
                "active_incidents": [
                    {
                        "incident_id": i["incident_id"],
                        "title_vi": i["title_vi"],
                        "severity": i["severity"],
                        "execution_state_vi": i.get("execution_state_vi")
                        or i["lifecycle_state_vi"],
                    }
                    for i in act_incs
                ],
                "historical_incidents_count": len(hist_incs),
            }
        )

    if status_filter and status_filter.upper() != "ALL":
        sf = status_filter.strip().upper()
        rows = [r for r in rows if str(r["status"]).upper() == sf]
    if only_issues:
        rows = [
            r
            for r in rows
            if len(r["active_incidents"]) > 0 or bool(r.get("payment_contradiction"))
        ]
    if search and search.strip():
        q = search.strip().lower()
        rows = [
            r
            for r in rows
            if q
            in f"{r['order_id']} {r['customer_name']} {r['status']} {r['payment_status']}".lower()
        ]

    # Stable sort by (created_at desc, order_id desc) so identical timestamps never jitter
    rows.sort(
        key=lambda r: (str(r.get("created_at") or ""), str(r.get("order_id") or "")),
        reverse=True,
    )
    offset = (safe_page - 1) * safe_size
    paged = rows[offset : offset + safe_size]
    is_complete = orders_complete and pays_complete
    return {
        "source_available": True,
        "completeness": "COMPLETE" if is_complete else "TRUNCATED",
        "page": safe_page,
        "page_size": safe_size,
        "total": len(rows),
        "has_more": (offset + safe_size) < len(rows),
        "items": paged,
        "observed_at": obs_at.isoformat(),
    }


@router.get(
    "/business/orders/{order_id}",
    summary="Full scoped order detail with items, payments, refunds, timeline & linked incidents",
)
def get_experience_business_order_detail(
    order_id: str,
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return authoritative order detail, items, payments, refunds, timeline & partial errors."""
    from app.incidents.payment_status import reconcile_order_payment_status

    sid = current_session.id
    sup_state = ensure_supervisor_state(db, sid)
    epoch = sup_state.world_epoch
    _, conn = _resolve_business_connector(db, sid=sid, epoch=epoch)
    if conn is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="COMMERCE_UNCONFIGURED"
        )

    try:
        order_env = conn.get_order(order_id)
    except CommerceConnectorError as exc:
        if exc.status_code == 404:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="ORDER_NOT_FOUND"
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail="COMMERCE_UNAVAILABLE"
        ) from exc

    order_data = (
        order_env.get("data")
        if isinstance(order_env, dict) and isinstance(order_env.get("data"), dict)
        else order_env
    )
    # Redact sensitive customer email if present
    if isinstance(order_data, dict) and "customer_email" in order_data:
        order_data = {k: v for k, v in order_data.items() if k != "customer_email"}

    partial_errors: dict[str, bool] = {"payments": False, "timeline": False, "refunds": False}

    timeline_events: list[dict[str, Any]] = []
    try:
        tl = conn.get_order_timeline(order_id)
        tl_inner = tl.get("data") if isinstance(tl, dict) and "data" in tl else tl
        if isinstance(tl_inner, list):
            timeline_events = [e for e in tl_inner if isinstance(e, dict)]
        elif isinstance(tl_inner, dict):
            raw_tl = tl_inner.get("events") or tl_inner.get("timeline") or []
            if isinstance(raw_tl, list):
                timeline_events = [e for e in raw_tl if isinstance(e, dict)]
    except CommerceConnectorError:
        partial_errors["timeline"] = True

    payments_for_order: list[dict[str, Any]] = []
    payments_complete = True
    try:
        # Source-side order-scoped query: O(1) per order instead of scanning entire store!
        order_pays_raw, _ = conn.list_payments(order_id=order_id, limit=200)
        payments_for_order = [p for p in order_pays_raw if str(p.get("order_id") or "") == order_id]
        payments_complete = len(order_pays_raw) < 200
    except CommerceConnectorError:
        if isinstance(order_data, dict) and isinstance(order_data.get("payments"), list):
            payments_for_order = list(order_data["payments"])
            payments_complete = False
        else:
            partial_errors["payments"] = True
            payments_complete = False

    refunds_for_order: list[dict[str, Any]] = []
    refunds_complete = True
    try:
        order_refs_raw, _ = conn.list_refunds(order_id=order_id, limit=200)
        pay_ids = {
            str(p.get("payment_id") or p.get("id") or "")
            for p in payments_for_order
            if p.get("payment_id") or p.get("id")
        }
        refunds_for_order = [
            r
            for r in order_refs_raw
            if str(r.get("order_id") or "") == order_id or str(r.get("payment_id") or "") in pay_ids
        ]
        refunds_complete = len(order_refs_raw) < 200
    except CommerceConnectorError:
        partial_errors["refunds"] = True
        refunds_complete = False

    pay_rec = reconcile_order_payment_status(
        order_data if isinstance(order_data, dict) else {},
        payments_for_order,
        refunds_for_order,
        payments_complete=payments_complete,
        refunds_complete=refunds_complete,
    )

    projections, _, _ = _load_session_incident_projections(
        db, sid=sid, epoch=epoch, sup_state=sup_state
    )
    active_by_order, hist_by_order, _, _ = _index_incidents_by_entity(projections)

    return {
        "world_epoch": epoch,
        "order": order_data,
        "payments": payments_for_order,
        "refunds": refunds_for_order,
        "payment_reconciliation": {
            "status": pay_rec.status,
            "order_total_vnd": pay_rec.order_total_vnd,
            "total_succeeded_vnd": pay_rec.total_succeeded_vnd,
            "shortfall_vnd": pay_rec.shortfall_vnd,
            "overpaid_vnd": pay_rec.overpaid_vnd,
            "data_completeness": pay_rec.data_completeness,
            "total_refunded_vnd": pay_rec.total_refunded_vnd,
            "pending_refund_vnd": pay_rec.pending_refund_vnd,
            "attempts_count": pay_rec.attempts_count,
            "succeeded_count": pay_rec.succeeded_count,
            "failed_count": pay_rec.failed_count,
            "pending_count": pay_rec.pending_count,
            "unknown_count": pay_rec.unknown_count,
            "has_contradiction": pay_rec.has_contradiction,
            "contradiction_reason": pay_rec.contradiction_reason,
        },
        "timeline": timeline_events,
        "partial_errors": partial_errors,
        "active_incidents": active_by_order.get(order_id, []),
        "historical_incidents": hist_by_order.get(order_id, []),
        "observed_at": datetime.now(UTC).isoformat(),
    }


@router.get(
    "/business/payments",
    summary="Deduplicated real MiniStore payments with full pagination, search, filter & incidents",
)
def list_experience_business_payments(
    page: int = 1,
    page_size: int = 20,
    search: str | None = None,
    status_filter: str | None = None,
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return 1 unique row per payment_id across ALL pages enriched with active incidents."""
    sid = current_session.id
    sup_state = ensure_supervisor_state(db, sid)
    epoch = sup_state.world_epoch
    safe_page = max(1, page)
    safe_size = max(1, min(100, page_size))
    _, conn = _resolve_business_connector(db, sid=sid, epoch=epoch)
    projections, _, _ = _load_session_incident_projections(
        db, sid=sid, epoch=epoch, sup_state=sup_state
    )
    _, _, active_by_payment, hist_by_payment = _index_incidents_by_entity(projections)

    if conn is None:
        return {
            "source_available": False,
            "completeness": "UNAVAILABLE",
            "page": safe_page,
            "page_size": safe_size,
            "total": None,
            "has_more": False,
            "items": [],
            "observed_at": datetime.now(UTC).isoformat(),
        }

    try:
        raw_payments, obs_at, is_complete = conn.list_all_payments()
    except CommerceConnectorError:
        return {
            "source_available": False,
            "completeness": "UNAVAILABLE",
            "page": safe_page,
            "page_size": safe_size,
            "total": None,
            "has_more": False,
            "items": [],
            "observed_at": datetime.now(UTC).isoformat(),
        }

    seen_ids: set[str] = set()
    rows: list[dict[str, Any]] = []
    for p in raw_payments:
        pid = str(p.get("payment_id") or p.get("id") or "")
        if not pid or pid in seen_ids:
            continue
        seen_ids.add(pid)
        act_incs = active_by_payment.get(pid, [])
        rows.append(
            {
                "payment_id": pid,
                "order_id": p.get("order_id"),
                "amount_vnd": int(p["amount_vnd"]) if p.get("amount_vnd") is not None else None,
                "provider": p.get("provider") or "UNKNOWN",
                "status": str(p.get("status") or ""),
                "is_synced_to_order": bool(p.get("is_synced_to_order", False)),
                "reconciliation_required": bool(p.get("reconciliation_required", False)),
                "refunded_amount_vnd": int(p.get("refunded_amount_vnd") or 0),
                "pending_refund_amount_vnd": int(p.get("pending_refund_amount_vnd") or 0),
                "confirmed_at": p.get("confirmed_at") or p.get("created_at"),
                "active_incidents": [
                    {
                        "incident_id": i["incident_id"],
                        "title_vi": i["title_vi"],
                        "severity": i["severity"],
                    }
                    for i in act_incs
                ],
                "historical_incidents_count": len(hist_by_payment.get(pid, [])),
            }
        )

    if status_filter and status_filter.upper() != "ALL":
        sf = status_filter.strip().upper()
        rows = [r for r in rows if str(r["status"]).upper() == sf]
    if search and search.strip():
        q = search.strip().lower()
        rows = [r for r in rows if q in f"{r['payment_id']} {r['order_id']} {r['status']}".lower()]

    rows.sort(
        key=lambda r: (str(r.get("confirmed_at") or ""), str(r.get("payment_id") or "")),
        reverse=True,
    )
    offset = (safe_page - 1) * safe_size
    return {
        "source_available": True,
        "completeness": "COMPLETE" if is_complete else "TRUNCATED",
        "page": safe_page,
        "page_size": safe_size,
        "total": len(rows),
        "has_more": (offset + safe_size) < len(rows),
        "items": rows[offset : offset + safe_size],
        "observed_at": obs_at.isoformat(),
    }


@router.get(
    "/business/refunds",
    summary="Real MiniStore refund records with full pagination & refund-scoped incidents",
)
def list_experience_business_refunds(
    page: int = 1,
    page_size: int = 20,
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return real refund records across ALL pages enriched with refund-scoped active incidents."""
    sid = current_session.id
    sup_state = ensure_supervisor_state(db, sid)
    epoch = sup_state.world_epoch
    safe_page = max(1, page)
    safe_size = max(1, min(100, page_size))
    _, conn = _resolve_business_connector(db, sid=sid, epoch=epoch)
    projections, _, _ = _load_session_incident_projections(
        db, sid=sid, epoch=epoch, sup_state=sup_state
    )
    _, _, active_by_payment, _ = _index_incidents_by_entity(projections)

    if conn is None:
        return {
            "source_available": False,
            "completeness": "UNAVAILABLE",
            "page": safe_page,
            "page_size": safe_size,
            "total": None,
            "has_more": False,
            "items": [],
            "observed_at": datetime.now(UTC).isoformat(),
        }
    try:
        raw_refunds, obs_at, is_complete = conn.list_all_refunds()
    except CommerceConnectorError:
        return {
            "source_available": False,
            "completeness": "UNAVAILABLE",
            "page": safe_page,
            "page_size": safe_size,
            "total": None,
            "has_more": False,
            "items": [],
            "observed_at": datetime.now(UTC).isoformat(),
        }

    items = [
        {
            "refund_id": str(r.get("id") or r.get("refund_id") or ""),
            "payment_id": r.get("payment_id"),
            "order_id": r.get("order_id"),
            "amount_vnd": int(r["amount_vnd"]) if r.get("amount_vnd") is not None else None,
            "status": str(r.get("status") or ""),
            "reason": r.get("reason"),
            "created_at": r.get("created_at"),
            "active_incidents": [
                {"incident_id": i["incident_id"], "title_vi": i["title_vi"]}
                for i in active_by_payment.get(str(r.get("payment_id") or ""), [])
                if i.get("category") == "REFUND"
            ],
        }
        for r in raw_refunds
    ]
    items.sort(
        key=lambda r: (str(r.get("created_at") or ""), str(r.get("refund_id") or "")),
        reverse=True,
    )
    offset = (safe_page - 1) * safe_size
    return {
        "source_available": True,
        "completeness": "COMPLETE" if is_complete else "TRUNCATED",
        "page": safe_page,
        "page_size": safe_size,
        "total": len(items),
        "has_more": (offset + safe_size) < len(items),
        "items": items[offset : offset + safe_size],
        "observed_at": obs_at.isoformat(),
    }


@router.get(
    "/business/inventory",
    summary="Real MiniStore inventory levels (merchant-scoped with discrepancy indicators)",
)
def list_experience_business_inventory(
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return real inventory records from MiniStore; flags discrepancies only when broken."""
    sid = current_session.id
    sup_state = ensure_supervisor_state(db, sid)
    epoch = sup_state.world_epoch
    _, conn = _resolve_business_connector(db, sid=sid, epoch=epoch)
    if conn is None:
        return {
            "source_available": False,
            "completeness": "UNAVAILABLE",
            "total": None,
            "items": [],
            "observed_at": datetime.now(UTC).isoformat(),
        }
    try:
        raw_inv, obs_at = conn.get_inventory()
    except CommerceConnectorError:
        return {
            "source_available": False,
            "completeness": "UNAVAILABLE",
            "total": None,
            "items": [],
            "observed_at": datetime.now(UTC).isoformat(),
        }

    items = []
    for inv in raw_inv:
        on_hand = int(inv.get("on_hand_qty") or 0)
        reserved = int(inv.get("reserved_qty") or 0)
        available = inv.get("available_qty")
        has_discrepancy = on_hand < 0 or reserved < 0 or reserved > on_hand
        items.append(
            {
                "variant_id": str(inv.get("variant_id") or ""),
                "sku": inv.get("sku"),
                "product_name": inv.get("product_name") or inv.get("sku") or inv.get("variant_id"),
                "on_hand_qty": on_hand,
                "reserved_qty": reserved,
                "available_qty": available,
                "has_discrepancy": has_discrepancy,
                "scope": inv.get("scope", "MERCHANT_SHARED"),
            }
        )
    return {
        "source_available": True,
        "completeness": "COMPLETE",
        "total": len(items),
        "items": items,
        "observed_at": obs_at.isoformat(),
    }


# =============================================================================
# PROMPT 16 — FinResolve Challenge Arena (Interactive Freeform Judge Sandbox)
# =============================================================================


class StartSandboxExperimentRequest(BaseModel):
    mode: str = Field(default="CUSTOM", pattern="^(CUSTOM|BLIND)$")
    challenge_family: str | None = Field(default=None, max_length=32)
    business_group_filter: str | None = Field(default=None, max_length=32)
    include_negative_control: bool = True
    seed: int | None = Field(default=None, ge=0, le=2_147_483_647)
    background_orders: int = Field(default=1, ge=0, le=5)
    burst_count: int = Field(default=12, ge=10, le=30)
    traffic_request_count: int = Field(default=40, ge=1, le=200)
    traffic_concurrency: int = Field(default=5, ge=1, le=10)
    traffic_endpoint: str = Field(default="/api/v1/store/products", max_length=128)
    traffic_max_duration_seconds: float = Field(default=10.0, ge=0.5, le=30.0)
    idempotency_key: str | None = Field(default=None, max_length=128)


@router.get(
    "/sandbox/capabilities",
    summary="Truthful Challenge Arena capabilities, limits & preflight status",
)
def get_experience_sandbox_capabilities(
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.judge.controller import get_sandbox_capabilities

    sid = current_session.id
    sup_state = ensure_supervisor_state(db, sid)
    binding = db.scalar(
        select(CommerceSourceBinding).where(
            CommerceSourceBinding.session_id == sid,
            CommerceSourceBinding.world_epoch == sup_state.world_epoch,
            CommerceSourceBinding.is_enabled.is_(True),
        )
    )
    role = "CONTROLLER" if binding is not None else "READ_ONLY_PREVIEW"
    if binding is not None:
        other = _find_active_shared_sandbox_owner(
            db,
            merchant_id=binding.merchant_id,
            commerce_session_id=binding.commerce_session_id,
            commerce_world_epoch=binding.commerce_world_epoch,
            exclude_session_id=sid,
        )
        if other is not None:
            role = "READ_ONLY_PREVIEW"
    return get_sandbox_capabilities(db, session_id=sid, workspace_role=role, binding=binding)


@router.get(
    "/sandbox/runs",
    summary="List sanitized Challenge Arena experiment runs for active session",
)
def list_experience_sandbox_runs(
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.judge.controller import sanitize_run_for_arena
    from app.models.judge import BlindChallengeRun

    rows = list(
        db.scalars(
            select(BlindChallengeRun)
            .where(BlindChallengeRun.session_id == current_session.id)
            .order_by(BlindChallengeRun.created_at.desc())
            .limit(30)
        ).all()
    )
    return {
        "session_id": current_session.id,
        "items": [sanitize_run_for_arena(r) for r in rows],
    }


@router.get(
    "/sandbox/runs/{run_id}",
    summary="Get sanitized Challenge Arena run detail with live timeline & incidents",
)
def get_experience_sandbox_run_detail(
    run_id: str,
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.judge.controller import sanitize_run_for_arena
    from app.judge.orchestrator import build_dual_stream_timeline
    from app.models.judge import BlindChallengeRun

    run = db.scalar(
        select(BlindChallengeRun).where(
            BlindChallengeRun.id == run_id,
            BlindChallengeRun.session_id == current_session.id,
        )
    )
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="EXPERIMENT_NOT_FOUND")
    dual = build_dual_stream_timeline(db, run=run)
    return {
        "run": sanitize_run_for_arena(run),
        "timeline": dual["unified_timeline"],
        "judge_stream": dual["judge_stream"],
        "guardian_stream": dual["guardian_stream"],
        "incidents": dual["incidents"],
        "resource_budget": dual["resource_budget"],
        "observed_at": datetime.now(UTC).isoformat(),
    }


@router.post(
    "/sandbox/runs",
    summary="Start a source-level Challenge Arena experiment (controller-authorized only)",
)
def start_experience_sandbox_run(
    payload: StartSandboxExperimentRequest,
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.judge.controller import (
        build_experiment_timeline,
        sanitize_run_for_arena,
        start_source_level_challenge,
    )

    sup_state = ensure_supervisor_state(db, current_session.id)
    binding = _require_active_controller_binding(
        db, current_session=current_session, sup_state=sup_state
    )
    if binding is None or not binding.base_url:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="COMMERCE_SANDBOX_UNCONFIGURED",
        )
    run = start_source_level_challenge(
        db,
        session_id=current_session.id,
        binding=binding,
        mode=payload.mode,
        challenge_family=payload.challenge_family,
        business_group_filter=payload.business_group_filter,
        include_negative_control=payload.include_negative_control,
        seed=payload.seed,
        background_orders=payload.background_orders,
        burst_count=payload.burst_count,
        traffic_request_count=payload.traffic_request_count,
        traffic_concurrency=payload.traffic_concurrency,
        traffic_endpoint=payload.traffic_endpoint,
        traffic_max_duration_seconds=payload.traffic_max_duration_seconds,
        idempotency_key=payload.idempotency_key,
    )
    timeline, incidents = build_experiment_timeline(db, run=run)
    return {
        "run": sanitize_run_for_arena(run),
        "timeline": timeline,
        "incidents": incidents,
    }


@router.post(
    "/sandbox/runs/{run_id}/stop",
    summary="Emergency stop for an active Challenge Arena experiment",
)
def stop_experience_sandbox_run(
    run_id: str,
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.judge.controller import sanitize_run_for_arena, stop_challenge_run
    from app.models.judge import BlindChallengeRun

    sup_state = ensure_supervisor_state(db, current_session.id)
    binding = _require_active_controller_binding(
        db, current_session=current_session, sup_state=sup_state
    )
    run = db.scalar(
        select(BlindChallengeRun).where(
            BlindChallengeRun.id == run_id,
            BlindChallengeRun.session_id == current_session.id,
        )
    )
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="EXPERIMENT_NOT_FOUND")
    stopped = stop_challenge_run(db, run=run, binding=binding)
    return {"run": sanitize_run_for_arena(stopped)}


@router.post(
    "/sandbox/runs/{run_id}/evaluate",
    summary="Run Independent Oracle evaluation for a Challenge Arena experiment",
)
def evaluate_experience_sandbox_run(
    run_id: str,
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.judge.controller import build_experiment_timeline, sanitize_run_for_arena
    from app.judge.oracle import evaluate_blind_challenge
    from app.models.judge import BlindChallengeRun

    sup_state = ensure_supervisor_state(db, current_session.id)
    binding = _require_active_controller_binding(
        db, current_session=current_session, sup_state=sup_state
    )
    run = db.scalar(
        select(BlindChallengeRun).where(
            BlindChallengeRun.id == run_id,
            BlindChallengeRun.session_id == current_session.id,
        )
    )
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="EXPERIMENT_NOT_FOUND")
    conn = build_connector_for_binding(binding) if (binding and binding.base_url) else None
    evaluation = evaluate_blind_challenge(db, run=run, read_connector=conn)
    timeline, incidents = build_experiment_timeline(db, run=run)
    return {
        "run": sanitize_run_for_arena(run, reveal_answers=True),
        "evaluation": evaluation,
        "timeline": timeline,
        "incidents": incidents,
    }


@router.post(
    "/sandbox/runs/{run_id}/cleanup",
    summary="Scoped cleanup of reversible sandbox outbox effects for a Challenge Arena run",
)
def cleanup_experience_sandbox_run(
    run_id: str,
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.judge.controller import cleanup_challenge_run_scoped, sanitize_run_for_arena
    from app.models.judge import BlindChallengeRun

    sup_state = ensure_supervisor_state(db, current_session.id)
    binding = _require_active_controller_binding(
        db, current_session=current_session, sup_state=sup_state
    )
    if binding is None or not binding.base_url:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="COMMERCE_SANDBOX_UNCONFIGURED",
        )
    run = db.scalar(
        select(BlindChallengeRun).where(
            BlindChallengeRun.id == run_id,
            BlindChallengeRun.session_id == current_session.id,
        )
    )
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="EXPERIMENT_NOT_FOUND")
    cleanup_res = cleanup_challenge_run_scoped(db, run=run, binding=binding)
    return {"run": sanitize_run_for_arena(run), "cleanup": cleanup_res}


class DispatchSandboxActionRequest(BaseModel):
    action_type: str = Field(..., min_length=2, max_length=64)
    params: dict[str, Any] = Field(default_factory=dict)
    run_id: str | None = Field(default=None, max_length=64)
    idempotency_key: str | None = Field(default=None, max_length=128)


class ExecuteSandboxWorkflowRequest(BaseModel):
    steps: list[dict[str, Any]] = Field(default_factory=list)
    mode: str = Field(
        default="WORKFLOW", pattern="^(WORKFLOW|BLIND_LEVEL_1|BLIND_LEVEL_2|BLIND_JUDGE_BUILT)$"
    )
    include_negative_control: bool = True
    seed: int | None = Field(default=None, ge=0, le=2_147_483_647)
    idempotency_key: str | None = Field(default=None, max_length=128)
    async_mode: bool = True


@router.get(
    "/sandbox/targets",
    summary="List valid target entities (orders, payments, stuck events, variants) in scope",
)
def get_experience_sandbox_targets(
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.judge.orchestrator import list_sandbox_targets

    sup_state = ensure_supervisor_state(db, current_session.id)
    binding = db.scalar(
        select(CommerceSourceBinding).where(
            CommerceSourceBinding.session_id == current_session.id,
            CommerceSourceBinding.world_epoch == sup_state.world_epoch,
            CommerceSourceBinding.is_enabled.is_(True),
        )
    )
    if binding is None or not binding.base_url:
        return {"orders": [], "payments": [], "stuck_events": [], "variants": []}
    return list_sandbox_targets(binding)


@router.post(
    "/sandbox/actions",
    summary="Live Control Room: dispatch an atomic sandbox action while Guardian is active",
)
def dispatch_experience_sandbox_action(
    payload: DispatchSandboxActionRequest,
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.judge.controller import sanitize_run_for_arena
    from app.judge.orchestrator import build_dual_stream_timeline, dispatch_live_playground_action

    sup_state = ensure_supervisor_state(db, current_session.id)
    binding = _require_active_controller_binding(
        db, current_session=current_session, sup_state=sup_state
    )
    if binding is None or not binding.base_url:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="COMMERCE_SANDBOX_UNCONFIGURED",
        )
    run, action_rec = dispatch_live_playground_action(
        db,
        session_id=current_session.id,
        binding=binding,
        action_type=payload.action_type,
        params=payload.params,
        run_id=payload.run_id,
        idempotency_key=payload.idempotency_key,
    )
    dual = build_dual_stream_timeline(db, run=run)
    return {
        "run": sanitize_run_for_arena(run),
        "action": {
            "action_id": action_rec.get("action_id"),
            "action_type": action_rec.get("action_type"),
            "title_vi": action_rec.get("title_vi"),
            "target_id": action_rec.get("target_id"),
            "confirmed_effect": action_rec.get("confirmed_effect"),
            "state": action_rec.get("state"),
            "result_summary_vi": action_rec.get("result_summary_vi"),
        },
        "timeline": dual["unified_timeline"],
        "judge_stream": dual["judge_stream"],
        "guardian_stream": dual["guardian_stream"],
        "incidents": dual["incidents"],
        "resource_budget": dual["resource_budget"],
    }


@router.post(
    "/sandbox/workflows",
    summary="Scenario Builder & Multi-Action Blind Challenge server-side workflow execution",
)
def execute_experience_sandbox_workflow(
    payload: ExecuteSandboxWorkflowRequest,
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    import random

    from app.judge.controller import sanitize_run_for_arena
    from app.judge.orchestrator import (
        build_composed_blind_steps,
        build_dual_stream_timeline,
        execute_composed_workflow,
    )

    sup_state = ensure_supervisor_state(db, current_session.id)
    binding = _require_active_controller_binding(
        db, current_session=current_session, sup_state=sup_state
    )
    if binding is None or not binding.base_url:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="COMMERCE_SANDBOX_UNCONFIGURED",
        )
    eff_seed = (
        payload.seed if payload.seed is not None else random.SystemRandom().randint(1, 999_999)
    )
    is_blind = payload.mode in ("BLIND_LEVEL_1", "BLIND_LEVEL_2")
    if payload.mode == "BLIND_LEVEL_1":
        steps = build_composed_blind_steps(
            seed=eff_seed, level=1, include_negative_control=payload.include_negative_control
        )
    elif payload.mode == "BLIND_LEVEL_2":
        steps = build_composed_blind_steps(
            seed=eff_seed, level=2, include_negative_control=payload.include_negative_control
        )
    else:
        steps = payload.steps

    run = execute_composed_workflow(
        db,
        session_id=current_session.id,
        binding=binding,
        steps=steps,
        mode=payload.mode,
        is_blind=is_blind,
        seed=eff_seed,
        idempotency_key=payload.idempotency_key,
        async_mode=payload.async_mode,
    )
    dual = build_dual_stream_timeline(db, run=run)
    return {
        "run": sanitize_run_for_arena(run),
        "timeline": dual["unified_timeline"],
        "judge_stream": dual["judge_stream"],
        "guardian_stream": dual["guardian_stream"],
        "incidents": dual["incidents"],
        "resource_budget": dual["resource_budget"],
    }
