"""Continuous Commerce Monitoring API routes (Prompt 12 + Prompt 12.1 P0/P1 Hardening).

Security & Reliability Invariants:
- P0: Arbitrary user-supplied `base_url` is REMOVED. Bindings select a server-registered
  `connector_id` only and require an authorized `ApproverPrincipal` (`X-Demo-Manager-Token`).
- Ordinary demo sessions cannot bind unauthorized merchants or Commerce sessions.
- Manual scan triggers (`POST /scan-now`) use the exact same PostgreSQL lease claiming &
  world-epoch fencing as the background worker.
"""

from __future__ import annotations

from datetime import UTC, datetime
from random import SystemRandom
from time import sleep
from typing import Any

import httpx
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.connectors.commerce import CommerceConnectorError, resolve_registered_connector_url
from app.core.config import LOCAL_DEV_ENVIRONMENTS, SourceMode, get_settings
from app.core.errors import AppError, ErrorCode
from app.core.session import (
    ApproverPrincipal,
    get_current_approver_principal,
    get_current_session,
)
from app.db.session import get_db
from app.incidents.taxonomy import classify_anomaly
from app.models.monitoring import AnomalyObservation, CommerceSourceBinding
from app.models.session import DemoSession
from app.models.supervisor import NormalizedEvent
from app.monitoring.service import (
    build_connector_for_binding,
    ensure_commerce_binding,
    verify_anomaly_recovery,
)
from app.monitoring.worker import run_monitor_tick
from app.supervisor.service import ensure_supervisor_state

router = APIRouter(prefix="/monitoring", tags=["continuous-monitor"])


class MonitoringBindingRequest(BaseModel):
    """P0 Hardened binding request: rejects extra fields (including arbitrary `base_url`)."""

    model_config = ConfigDict(extra="forbid")

    connector_id: str = Field(default="default_ministore", min_length=2, max_length=64)
    merchant_id: str | None = Field(default=None, max_length=64)
    commerce_session_id: str | None = Field(default=None, max_length=64)
    commerce_world_epoch: int | None = Field(default=None, ge=1)
    is_enabled: bool = True


class MonitoringBindingResponse(BaseModel):
    id: str
    session_id: str
    world_epoch: int
    connector_id: str
    merchant_id: str
    commerce_session_id: str
    commerce_world_epoch: int
    is_enabled: bool
    world_reset_required: bool
    connectivity_status: str
    events_scan_complete: bool
    last_event_cursor: str | None
    last_heartbeat_at: datetime | None
    last_successful_scan_at: datetime | None
    last_error: str | None
    events_observed_count: int
    last_scan_coverage: dict[str, Any] = Field(default_factory=dict)


class LiveTestBlocker(BaseModel):
    code: str
    message_vi: str


class LiveTestAvailability(BaseModel):
    available: bool
    blockers: list[LiveTestBlocker]


class MonitoringStatusResponse(BaseModel):
    monitor_enabled_in_config: bool
    monitor_state: str
    connectivity_status: str
    payment_provider_mode: str
    vnpay_status: str
    last_heartbeat_at: datetime | None
    last_successful_scan_at: datetime | None
    last_error: str | None
    events_observed_count: int
    active_anomalies_count: int
    open_investigations_count: int
    verified_recoveries_count: int
    pending_reconciliation_count: int
    live_test: LiveTestAvailability
    bindings: list[MonitoringBindingResponse]


class AnomalyTimelineStage(BaseModel):
    stage: str
    completed: bool
    timestamp: datetime | None = None
    detail: str | None = None


class AnomalyObservationResponse(BaseModel):
    id: str
    fingerprint: str
    detector_code: str
    anomaly_type: str
    severity: str
    lifecycle_state: str
    merchant_id: str
    affected_order_id: str | None
    affected_payment_id: str | None
    rationale: str
    observation_count: int
    occurrence_count: int
    first_observed_at: datetime
    last_observed_at: datetime
    linked_case_id: str | None
    linked_job_id: str | None
    recovery_source: str | None
    verification_verdict: str | None
    verified_recovered_at: datetime | None
    evidence_refs: list[dict[str, Any]]
    verification: dict[str, Any]
    timeline: list[AnomalyTimelineStage]


def _binding_to_response(b: CommerceSourceBinding) -> MonitoringBindingResponse:
    return MonitoringBindingResponse(
        id=b.id,
        session_id=b.session_id,
        world_epoch=b.world_epoch,
        connector_id=b.connector_id,
        merchant_id=b.merchant_id,
        commerce_session_id=b.commerce_session_id,
        commerce_world_epoch=b.commerce_world_epoch,
        is_enabled=b.is_enabled,
        world_reset_required=b.world_reset_required,
        connectivity_status=b.connectivity_status,
        events_scan_complete=b.events_scan_complete,
        last_event_cursor=b.last_event_cursor,
        last_heartbeat_at=b.last_heartbeat_at,
        last_successful_scan_at=b.last_successful_scan_at,
        last_error=b.last_error,
        events_observed_count=b.events_observed_count,
        last_scan_coverage=dict(b.last_scan_coverage_json or {}),
    )


def _anomaly_to_response(a: AnomalyObservation) -> AnomalyObservationResponse:
    has_case = a.linked_case_id is not None
    is_inv = a.lifecycle_state in ("INVESTIGATING", "RECOVERY_PENDING", "RECOVERED")
    has_ev = bool(a.evidence_refs_json)
    is_verified = (
        a.lifecycle_state == "RECOVERED"
        and a.verified_recovered_at is not None
        and a.verification_verdict == "VERIFIED_RECOVERY"
    )
    has_verif_check = a.verification_verdict is not None
    triage = (a.verification_json or {}).get("triage")
    timeline = [
        AnomalyTimelineStage(
            stage="Observed",
            completed=True,
            timestamp=a.first_observed_at,
            detail=f"Observed {a.observation_count}x (occurrence #{a.occurrence_count})",
        ),
        AnomalyTimelineStage(
            stage="Detected",
            completed=True,
            timestamp=a.first_observed_at,
            detail=f"{a.detector_code} ({a.anomaly_type})",
        ),
        AnomalyTimelineStage(
            stage="Investigating",
            completed=has_case and is_inv,
            timestamp=a.created_at if has_case else None,
            detail=a.linked_case_id,
        ),
        AnomalyTimelineStage(
            stage="Evidence Collected",
            completed=has_ev,
            timestamp=a.last_observed_at if has_ev else None,
            detail=f"{len(a.evidence_refs_json or [])} ref(s)",
        ),
        AnomalyTimelineStage(
            stage="Diagnosis",
            completed=has_case and has_ev and is_inv,
            timestamp=a.updated_at if (has_case and has_ev) else None,
            detail=a.anomaly_type,
        ),
        AnomalyTimelineStage(
            stage="Policy Decision",
            completed=isinstance(triage, dict) and bool(triage.get("route")),
            timestamp=None,
        ),
        AnomalyTimelineStage(
            stage="Action",
            completed=a.recovery_source == "AI_APPROVED_ACTION",
            timestamp=a.verified_recovered_at
            if a.recovery_source == "AI_APPROVED_ACTION"
            else None,
            detail=a.recovery_source or "Read-only / Pending",
        ),
        AnomalyTimelineStage(
            stage="Verification",
            completed=has_verif_check,
            timestamp=a.verified_recovered_at,
            detail=a.verification_verdict or "Pending",
        ),
        AnomalyTimelineStage(
            stage="Recovery",
            completed=is_verified,
            timestamp=a.verified_recovered_at,
            detail=a.recovery_source if is_verified else "Unrecovered",
        ),
    ]
    return AnomalyObservationResponse(
        id=a.id,
        fingerprint=a.fingerprint,
        detector_code=a.detector_code,
        anomaly_type=a.anomaly_type,
        severity=a.severity,
        lifecycle_state=a.lifecycle_state,
        merchant_id=a.merchant_id,
        affected_order_id=a.affected_order_id,
        affected_payment_id=a.affected_payment_id,
        rationale=a.rationale,
        observation_count=a.observation_count,
        occurrence_count=a.occurrence_count,
        first_observed_at=a.first_observed_at,
        last_observed_at=a.last_observed_at,
        linked_case_id=a.linked_case_id,
        linked_job_id=a.linked_job_id,
        recovery_source=a.recovery_source,
        verification_verdict=a.verification_verdict,
        verified_recovered_at=a.verified_recovered_at,
        evidence_refs=list(a.evidence_refs_json or []),
        verification=dict(a.verification_json or {}),
        timeline=timeline,
    )


def monitoring_anomaly_card(row: AnomalyObservation) -> dict[str, Any]:
    classified = classify_anomaly(
        detector_code=row.detector_code,
        anomaly_type=row.anomaly_type,
        affected_order_id=row.affected_order_id,
        affected_payment_id=row.affected_payment_id,
        affected_entities=row.affected_entities_json,
        evidence_refs=row.evidence_refs_json,
    )
    card = _anomaly_to_response(row).model_dump(
        include={
            "id",
            "detector_code",
            "anomaly_type",
            "severity",
            "lifecycle_state",
            "affected_order_id",
            "linked_case_id",
            "verified_recovered_at",
            "timeline",
        }
    )
    card.update(title_vi=classified.title_vi, rationale=classified.summary_vi)
    return card


_LIVE_TEST_ENVIRONMENTS = LOCAL_DEV_ENVIRONMENTS | {"docker"}
_OPEN_STATES = ("OBSERVED", "INVESTIGATING", "RECOVERY_PENDING", "ESCALATED")


def _live_test_availability() -> LiveTestAvailability:
    settings = get_settings()
    if settings.app_env.strip().lower() not in _LIVE_TEST_ENVIRONMENTS:
        return LiveTestAvailability(
            available=False,
            blockers=[
                LiveTestBlocker(
                    code="ENVIRONMENT_READ_ONLY",
                    message_vi=(
                        "Môi trường này chỉ giám sát FinShop. "
                        "Kích sự cố chỉ khả dụng trong sandbox cô lập."
                    ),
                )
            ],
        )

    prerequisites = (
        (
            settings.source_mode == SourceMode.MOCK,
            "SOURCE_MODE_NOT_MOCK",
            "Nguồn FinResolve phải ở chế độ MOCK.",
        ),
        (
            settings.sandbox_dedicated_mode,
            "SANDBOX_NOT_ISOLATED",
            "Sandbox FinShop chưa được xác nhận là môi trường riêng.",
        ),
        (
            settings.continuous_monitor_enabled,
            "MONITOR_DISABLED",
            "Giám sát liên tục chưa được bật.",
        ),
        (
            bool(settings.commerce_service_base_url.strip()),
            "COMMERCE_URL_MISSING",
            "Chưa cấu hình kết nối Commerce.",
        ),
        (
            bool(settings.commerce_service_key.get_secret_value().strip()),
            "COMMERCE_READ_KEY_MISSING",
            "Chưa cấu hình quyền đọc Commerce.",
        ),
        (
            settings.commerce_chaos_enabled,
            "CHAOS_DISABLED",
            "Thử nghiệm sự cố FinShop chưa được bật.",
        ),
        (
            bool(settings.commerce_chaos_admin_key.get_secret_value().strip()),
            "CHAOS_KEY_MISSING",
            "Chưa cấu hình quyền chạy thử nghiệm FinShop.",
        ),
    )
    blockers = [
        LiveTestBlocker(code=code, message_vi=message)
        for ready, code, message in prerequisites
        if not ready
    ]
    if blockers:
        return LiveTestAvailability(available=False, blockers=blockers)

    try:
        base_url = resolve_registered_connector_url(settings.commerce_connector_id)
        chaos_key = settings.commerce_chaos_admin_key.get_secret_value().strip()
        with httpx.Client(timeout=2.0, trust_env=False) as http:
            response = http.get(
                f"{base_url}/api/v1/chaos/live-test-status",
                headers={"X-Chaos-Admin-Key": chaos_key},
            )
        if response.status_code == 200:
            body = response.json()
            if isinstance(body, dict) and body.get("available") is True:
                return LiveTestAvailability(available=True, blockers=[])
        if response.status_code == 401:
            blocker = LiveTestBlocker(
                code="COMMERCE_CHAOS_AUTH_REJECTED", message_vi="FinShop từ chối khóa thử nghiệm."
            )
        else:
            blocker = LiveTestBlocker(
                code="COMMERCE_LIVE_TEST_DISABLED",
                message_vi="FinShop chưa cho phép thử nghiệm trong sandbox MOCK.",
            )
    except (CommerceConnectorError, httpx.HTTPError, ValueError):
        blocker = LiveTestBlocker(
            code="COMMERCE_UNREACHABLE",
            message_vi="Chưa xác nhận được kết nối đến sandbox FinShop.",
        )
    return LiveTestAvailability(available=False, blockers=[blocker])


@router.get("/status", response_model=MonitoringStatusResponse)
def get_monitoring_status(
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> MonitoringStatusResponse:
    settings = get_settings()
    sup_state = ensure_supervisor_state(db, current_session.id)
    world_epoch = sup_state.world_epoch
    bindings = list(
        db.scalars(
            select(CommerceSourceBinding)
            .where(CommerceSourceBinding.session_id == current_session.id)
            .order_by(CommerceSourceBinding.created_at.asc())
        ).all()
    )
    if (
        not bindings
        and settings.app_env.strip().lower() in _LIVE_TEST_ENVIRONMENTS
        and settings.continuous_monitor_enabled
        and settings.commerce_service_base_url.strip()
    ):
        bindings = [ensure_commerce_binding(db, session_id=current_session.id, is_enabled=True)]

    return read_monitoring_status(db, current_session.id, world_epoch, bindings)


def read_monitoring_status(
    db: Session,
    session_id: str,
    world_epoch: int,
    bindings: list[CommerceSourceBinding],
    *,
    managed: bool = False,
) -> MonitoringStatusResponse:
    settings = get_settings()
    primary = next((binding for binding in bindings if binding.world_epoch == world_epoch), None)
    event_scope = [
        NormalizedEvent.session_id == session_id,
        NormalizedEvent.world_epoch == world_epoch,
    ]
    anomaly_scope = [
        AnomalyObservation.session_id == session_id,
        AnomalyObservation.world_epoch == world_epoch,
    ]
    if managed and primary is not None:
        event_scope.append(NormalizedEvent.merchant_id == primary.merchant_id)
        anomaly_scope.append(AnomalyObservation.source_binding_id == primary.id)

    events_count = db.scalar(select(func.count()).select_from(NormalizedEvent).where(*event_scope))
    opened = AnomalyObservation.lifecycle_state.in_(_OPEN_STATES)
    active_anomalies, open_investigations, verified_recoveries, pending_reconciliation = db.execute(
        select(
            func.count().filter(opened),
            func.count().filter(AnomalyObservation.lifecycle_state == "INVESTIGATING"),
            func.count().filter(
                AnomalyObservation.lifecycle_state == "RECOVERED",
                AnomalyObservation.verification_verdict == "VERIFIED_RECOVERY",
            ),
            func.count().filter(
                opened, AnomalyObservation.detector_code.in_(("D01", "D02", "D04", "D07"))
            ),
        )
        .select_from(AnomalyObservation)
        .where(*anomaly_scope)
    ).one()

    conn_status = primary.connectivity_status if primary is not None else "UNCONFIGURED"
    last_scan = primary.last_successful_scan_at if primary else None
    if last_scan is not None and last_scan.tzinfo is None:
        last_scan = last_scan.replace(tzinfo=UTC)
    if not settings.continuous_monitor_enabled:
        monitor_state = "DISABLED"
    elif primary is None:
        monitor_state = "WORLD_RESET_REQUIRED" if bindings else "UNCONFIGURED"
    elif primary.world_reset_required:
        monitor_state = conn_status = "WORLD_RESET_REQUIRED"
    elif not primary.is_enabled:
        monitor_state = "PAUSED"
    elif conn_status != "CONNECTED":
        monitor_state = "DEGRADED" if conn_status != "UNCONFIGURED" else "UNCONFIGURED"
    elif last_scan is None:
        monitor_state = conn_status = "AWAITING_FIRST_SCAN"
    elif (datetime.now(UTC) - last_scan).total_seconds() > 300:
        monitor_state = "STALE"
    else:
        monitor_state = "ACTIVE"

    return MonitoringStatusResponse(
        monitor_enabled_in_config=settings.continuous_monitor_enabled,
        monitor_state=monitor_state,
        connectivity_status=conn_status,
        payment_provider_mode="FINSHOP_COMMERCE" if managed else "LOCAL_MOCK",
        vnpay_status="UNAVAILABLE" if managed else "SANDBOX_CREDENTIALS_PENDING",
        last_heartbeat_at=primary.last_heartbeat_at if primary else None,
        last_successful_scan_at=primary.last_successful_scan_at if primary else None,
        last_error=primary.last_error if primary and not managed else None,
        events_observed_count=events_count or 0,
        active_anomalies_count=active_anomalies,
        open_investigations_count=open_investigations,
        verified_recoveries_count=verified_recoveries,
        pending_reconciliation_count=pending_reconciliation,
        live_test=_live_test_availability(),
        bindings=[] if managed else [_binding_to_response(b) for b in bindings],
    )


@router.get("/anomalies", response_model=list[AnomalyObservationResponse])
def list_monitoring_anomalies(
    lifecycle_state: str | None = Query(default=None, max_length=32),
    detector_code: str | None = Query(default=None, max_length=16),
    limit: int = Query(default=50, ge=1, le=200),
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> list[AnomalyObservationResponse]:
    sup_state = ensure_supervisor_state(db, current_session.id)
    stmt = select(AnomalyObservation).where(
        AnomalyObservation.session_id == current_session.id,
        AnomalyObservation.world_epoch == sup_state.world_epoch,
    )
    if lifecycle_state:
        stmt = stmt.where(AnomalyObservation.lifecycle_state == lifecycle_state.strip().upper())
    if detector_code:
        stmt = stmt.where(AnomalyObservation.detector_code == detector_code.strip().upper())
    rows = list(
        db.scalars(stmt.order_by(AnomalyObservation.last_observed_at.desc()).limit(limit)).all()
    )
    return [_anomaly_to_response(a) for a in rows]


@router.post("/bindings", response_model=MonitoringBindingResponse)
def upsert_monitoring_binding(
    payload: MonitoringBindingRequest,
    current_session: DemoSession = Depends(get_current_session),
    _principal: ApproverPrincipal = Depends(get_current_approver_principal),
    db: Session = Depends(get_db),
) -> MonitoringBindingResponse:
    """P0 Hardened: requires manager capability, registered connector_id, and authorized scope."""
    settings = get_settings()
    req_mid = (payload.merchant_id or settings.commerce_merchant_id).strip()
    req_csid = (payload.commerce_session_id or settings.commerce_session_id).strip()
    if req_mid != settings.commerce_merchant_id or req_csid != settings.commerce_session_id:
        raise AppError(
            ErrorCode.FORBIDDEN,
            "UNAUTHORIZED_COMMERCE_SCOPE: cannot bind unauthorized merchant or Commerce session",
            status_code=403,
        )
    try:
        binding = ensure_commerce_binding(
            db,
            session_id=current_session.id,
            connector_id=payload.connector_id,
            merchant_id=req_mid,
            commerce_session_id=req_csid,
            commerce_world_epoch=payload.commerce_world_epoch,
            is_enabled=payload.is_enabled,
        )
    except CommerceConnectorError as exc:
        raise AppError(
            ErrorCode.BAD_REQUEST if exc.status_code != 403 else ErrorCode.FORBIDDEN,
            str(exc),
            status_code=exc.status_code or 400,
        ) from exc
    return _binding_to_response(binding)


@router.post("/scan-now")
def trigger_manual_scan(
    current_session: DemoSession = Depends(get_current_session),
    principal: ApproverPrincipal = Depends(get_current_approver_principal),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Authorized manual scan using the exact same PostgreSQL lease claiming & fencing as worker."""
    summaries = run_monitor_tick(
        db,
        worker_id=f"manual-{principal.principal_id}",
        session_id=current_session.id,
        limit=5,
    )
    if not summaries:
        raise AppError(
            ErrorCode.CONFLICT,
            "No unlocked enabled CommerceSourceBinding available to scan in this session",
            status_code=409,
        )
    return {
        "scans": [
            {
                "binding_id": s.binding_id,
                "connectivity_status": s.connectivity_status,
                "events_pulled": s.events_pulled,
                "events_new": s.events_new,
                "events_conflicts": s.events_conflicts,
                "events_scan_complete": s.events_scan_complete,
                "anomalies_detected": s.anomalies_detected,
                "cases_created": s.cases_created,
                "recoveries_verified": s.recoveries_verified,
                "orders_scanned": s.orders_scanned,
                "payments_scanned": s.payments_scanned,
                "error": s.error,
            }
            for s in summaries
        ]
    }


@router.post("/anomalies/{anomaly_id}/verify")
def verify_single_anomaly_recovery(
    anomaly_id: str,
    current_session: DemoSession = Depends(get_current_session),
    _principal: ApproverPrincipal = Depends(get_current_approver_principal),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    sup_state = ensure_supervisor_state(db, current_session.id)
    obs = db.scalar(
        select(AnomalyObservation).where(
            AnomalyObservation.id == anomaly_id,
            AnomalyObservation.session_id == current_session.id,
            AnomalyObservation.world_epoch == sup_state.world_epoch,
        )
    )
    if obs is None:
        raise AppError(
            ErrorCode.NOT_FOUND,
            f"Anomaly '{anomaly_id}' not found in current world",
            status_code=404,
        )
    binding = db.get(CommerceSourceBinding, obs.source_binding_id)
    if binding is None or binding.world_epoch != sup_state.world_epoch:
        raise AppError(
            ErrorCode.CONFLICT,
            "Associated CommerceSourceBinding unavailable or stale world epoch",
            status_code=409,
        )
    conn = build_connector_for_binding(binding)
    recovered, detail = verify_anomaly_recovery(
        db, obs=obs, connector=conn, expected_world_epoch=sup_state.world_epoch
    )
    return {
        "anomaly_id": obs.id,
        "recovered": recovered,
        "verdict": obs.verification_verdict,
        "lifecycle_state": obs.lifecycle_state,
        "recovery_source": obs.recovery_source,
        "detail": detail,
        "verification": obs.verification_json,
    }


class LiveTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    family: str = Field(..., pattern="^(C01|C03|C04|C05|C06|C07|RESTORE)$")


_LIVE_TEST_LABELS: dict[str, str] = {
    "C01": "Thanh toán thành công nhưng đơn Livestream chưa đồng bộ",
    "C03": "Tiền về trễ sau khi đơn Livestream đã hủy",
    "C04": "Sai lệch hạch toán hoàn tiền Livestream",
    "C05": "Nghẽn hàng đợi đồng bộ sự kiện Livestream",
    "C06": "Lệch tồn kho Flash Sale Livestream",
    "C07": "Biên lai thanh toán giả mạo trên đơn đang chờ",
    "RESTORE": "Khôi phục FinShop LIVE về trạng thái sạch",
}


@router.post("/live-test")
def trigger_live_commerce_test(
    payload: LiveTestRequest,
    current_session: DemoSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Run one FinShop fixture in the explicitly enabled, isolated MOCK stack."""
    eligibility = _live_test_availability()
    if not eligibility.available:
        raise AppError(
            "LIVE_TEST_UNAVAILABLE",
            " ".join(blocker.message_vi for blocker in eligibility.blockers),
            status_code=403,
            details={"blockers": [blocker.code for blocker in eligibility.blockers]},
        )

    settings = get_settings()
    base_url = resolve_registered_connector_url(settings.commerce_connector_id)
    state = ensure_supervisor_state(db, current_session.id)
    binding = db.scalar(
        select(CommerceSourceBinding).where(
            CommerceSourceBinding.session_id == current_session.id,
            CommerceSourceBinding.merchant_id == settings.commerce_merchant_id,
            CommerceSourceBinding.commerce_session_id == settings.commerce_session_id,
        )
    )
    if binding is None:
        binding = ensure_commerce_binding(db, session_id=current_session.id, is_enabled=True)
    if (
        not binding.is_enabled
        or binding.world_reset_required
        or binding.world_epoch != state.world_epoch
        or binding.commerce_world_epoch != settings.commerce_world_epoch
        or binding.base_url != base_url
    ):
        raise AppError(
            "LIVE_TEST_BINDING_UNAVAILABLE",
            "Phiên chưa có kết nối thử nghiệm FinShop hợp lệ trong phạm vi hiện tại.",
            status_code=409,
        )

    family = payload.family
    binding_id, epoch, merchant_id = binding.id, binding.world_epoch, binding.merchant_id
    scope = {
        "merchant_id": merchant_id,
        "commerce_session_id": binding.commerce_session_id,
        "world_epoch": binding.commerce_world_epoch,
    }
    headers = {"X-Chaos-Admin-Key": settings.commerce_chaos_admin_key.get_secret_value().strip()}
    db.rollback()
    triggered_at = datetime.now(UTC)
    try:
        with httpx.Client(timeout=12.0, trust_env=False) as client:
            if family == "RESTORE":
                response = client.post(
                    f"{base_url}/api/v1/chaos/restore",
                    params={"merchant_id": merchant_id},
                    headers=headers,
                )
            else:
                response = client.post(
                    f"{base_url}/api/v1/chaos/inject",
                    json={
                        **scope,
                        "family": family,
                        "seed": SystemRandom().randrange(100, 1_000_000),
                        "background_orders": 0,
                    },
                    headers=headers,
                )
        response.raise_for_status()
        injected = response.json()
        if not isinstance(injected, dict) or (
            family != "RESTORE"
            and (
                injected.get("challenge_family") != family
                or any(injected.get(key) != value for key, value in scope.items())
            )
        ):
            raise ValueError("Unexpected FinShop experiment receipt")
    except httpx.HTTPStatusError as exc:
        raise AppError(
            "LIVE_TEST_REJECTED",
            f"FinShop từ chối thử nghiệm (HTTP {exc.response.status_code}).",
            status_code=502,
        ) from exc
    except (httpx.RequestError, ValueError) as exc:
        raise AppError(
            "LIVE_TEST_OUTCOME_UNCONFIRMED",
            "Chưa xác nhận được kết quả thử nghiệm từ FinShop. "
            "Kiểm tra lần quét trước khi thử lại.",
            status_code=502,
        ) from exc

    scanned = False
    try:
        for attempt in range(4):
            summaries = run_monitor_tick(
                db, worker_id="live-demo-trigger", session_id=current_session.id
            )
            scan = next((item for item in summaries if item.binding_id == binding_id), None)
            if scan is not None:
                scanned = scan.connectivity_status == "CONNECTED" and scan.error is None
                break
            if attempt < 3:
                sleep(0.5)
    except SQLAlchemyError:
        db.rollback()

    order_id = injected.get("affected_order_id")
    payment_id = injected.get("affected_payment_id")
    event_id = injected.get("affected_event_id")
    variant_id = injected.get("affected_variant_id")
    anomaly_targets = []
    event_targets = []
    if isinstance(order_id, str):
        anomaly_targets.append(AnomalyObservation.affected_order_id == order_id)
        event_targets.append(NormalizedEvent.order_id == order_id)
    if isinstance(payment_id, str):
        anomaly_targets.append(AnomalyObservation.affected_payment_id == payment_id)
        event_targets.append(NormalizedEvent.payment_id == payment_id)
    if isinstance(event_id, str):
        anomaly_targets.append(
            AnomalyObservation.affected_entities_json["event_id"].as_string() == event_id
        )
        event_targets.append(NormalizedEvent.event_id == event_id)

    if isinstance(variant_id, str):
        anomaly_targets.append(
            and_(
                AnomalyObservation.affected_entities_json["variant_id"].as_string() == variant_id,
                AnomalyObservation.last_observed_at >= triggered_at,
            )
        )
    anomalies = []
    events = 0
    if anomaly_targets:
        anomalies = list(
            db.scalars(
                select(AnomalyObservation).where(
                    AnomalyObservation.session_id == current_session.id,
                    AnomalyObservation.world_epoch == epoch,
                    AnomalyObservation.source_binding_id == binding_id,
                    or_(*anomaly_targets),
                )
            )
        )
    related_events: list[NormalizedEvent] = []
    if event_targets:
        event_query = select(NormalizedEvent).where(
            NormalizedEvent.session_id == current_session.id,
            NormalizedEvent.world_epoch == epoch,
            NormalizedEvent.merchant_id == merchant_id,
            or_(*event_targets),
        )
        events = db.scalar(select(func.count()).select_from(event_query.subquery())) or 0
        related_events = list(
            db.scalars(
                event_query.order_by(NormalizedEvent.occurred_at, NormalizedEvent.event_id).limit(8)
            )
        )
    cases = sum(row.linked_case_id is not None for row in anomalies)
    label = _LIVE_TEST_LABELS[family]
    message = (
        "FinShop LIVE Sandbox đã tiếp nhận khôi phục dữ liệu thử nghiệm."
        if family == "RESTORE"
        else f"Đã kích hoạt «{label}» trên FinShop LIVE Sandbox (MOCK)."
    )
    if scanned:
        message += (
            f" Đã quét: {events} sự kiện, {len(anomalies)} bất thường, {cases} hồ sơ liên quan."
            if family != "RESTORE"
            else " Đã quét lại để đối soát."
        )
    else:
        message += " Đang chờ giám sát quét và xác nhận kết quả."

    return {
        "mode": "FINSHOP_LIVE_SANDBOX",
        "family": family,
        "label_vi": label,
        "scan_state": "SCANNED" if scanned else "PENDING",
        "affected_order_id": order_id,
        "affected_payment_id": payment_id,
        "affected_event_id": event_id,
        "events_observed": events,
        "related_events": [
            {"id": event.event_id, "type": event.event_type} for event in related_events
        ],
        "anomalies_detected": len(anomalies),
        "anomaly_ids": [row.id for row in anomalies],
        "cases_created": cases,
        "message_vi": message,
    }
