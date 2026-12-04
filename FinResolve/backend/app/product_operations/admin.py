"""Private read-only platform operations, using bounded host snapshots."""

import hmac
from datetime import UTC, date, datetime, timedelta
from math import isfinite
from threading import Lock
from time import monotonic
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field, TypeAdapter, ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.v1.monitoring import (
    MonitoringStatusResponse,
    monitoring_anomaly_card,
    read_monitoring_status,
)
from app.api.v1.portal_auth import require_portal_session
from app.connectors.commerce import CommerceConnectorError
from app.core.config import get_settings
from app.db.session import get_db
from app.incidents.taxonomy import classify_anomaly
from app.models import (
    AnomalyObservation,
    CommerceSourceBinding,
    DemoSession,
    GeminiAttempt,
    MerchantWorkItem,
    MerchantWorkspace,
    SupervisorJob,
)
from app.monitoring.caro_workspace import work_scope
from app.monitoring.service import build_connector_for_binding
from app.product_operations.api import source_state
from app.product_operations.governance import active_commerce_sources, operations
from app.product_operations.resources import resources
from app.supervisor.service import get_worker_health

router = APIRouter(prefix="/platform", tags=["platform-operations"])
basic = HTTPBasic(auto_error=False)


def admin_authorized(creds: Annotated[HTTPBasicCredentials | None, Depends(basic)]) -> None:
    secret = get_settings().platform_admin_password.get_secret_value()
    if len(secret) < 32:
        raise HTTPException(403, "PLATFORM_ACCESS_DISABLED")
    if (
        creds is None
        or creds.username != "platform"
        or not hmac.compare_digest(creds.password.encode(), secret.encode())
    ):
        raise HTTPException(
            401, "PLATFORM_AUTH_REQUIRED", headers={"WWW-Authenticate": 'Basic realm="Operations"'}
        )


# Only the shared, role-independent service probes are cached. Access is checked on every request.
_service_lock = Lock()
_service_cache: tuple[float, dict[str, Any]] = (0, {})


def service_status(db: Session) -> dict[str, Any]:
    global _service_cache
    with _service_lock:
        expires, cached = _service_cache
        if monotonic() < expires:
            return cached
        now = datetime.now(UTC)
        result: dict[str, Any] = {
            "observed_at": now,
            "finresolve_database": "UNAVAILABLE",
            "supervisor_healthy": None,
            "supervisor_heartbeat_at": None,
            "supervisor_queue": None,
            "monitor_heartbeat_at": None,
            "gateway_attempts_by_status_last_hour": {},
            "gateway_billing": None,
            "gateway_enabled": get_settings().gemini_gateway_enabled,
            "commerce_readiness": "UNAVAILABLE",
            "stripe": None,
            "frontend": "UNAVAILABLE",
            "backend": "READY",
        }
        try:
            db.execute(text("SELECT 1"))
            worker = get_worker_health(db)
            result.update(
                finresolve_database="READY",
                supervisor_healthy=worker["worker_healthy"],
                supervisor_heartbeat_at=worker["latest_worker_heartbeat_at"],
                supervisor_queue=db.scalar(
                    select(func.count())
                    .select_from(SupervisorJob)
                    .where(SupervisorJob.status == "QUEUED")
                ),
                monitor_heartbeat_at=db.scalar(
                    select(func.max(CommerceSourceBinding.last_heartbeat_at))
                ),
            )
            result["gateway_attempts_by_status_last_hour"] = dict(
                db.execute(
                    select(GeminiAttempt.status, func.count())
                    .where(
                        GeminiAttempt.started_at >= (now - timedelta(hours=1)).timestamp(),
                        GeminiAttempt.kind == "GENERATE",
                        GeminiAttempt.budget_session_id.in_(
                            select(DemoSession.id).where(DemoSession.managed_workspace.is_(True))
                        ),
                    )
                    .group_by(GeminiAttempt.status)
                )
                .tuples()
                .all()
            )
        except SQLAlchemyError:
            result["finresolve_database"] = "UNAVAILABLE"
        finally:
            db.rollback()
        with httpx.Client(timeout=1.5, follow_redirects=False, trust_env=False) as http:
            try:
                response = http.get("http://commerce-api:8100/readyz")
                if response.status_code == 200:
                    result["commerce_readiness"] = "READY"
                    flags = response.json()
                    if isinstance(flags, dict) and all(
                        isinstance(flags.get("stripe_" + kind + "_enabled"), bool)
                        for kind in ("checkout", "query", "callback")
                    ):
                        result["stripe"] = {
                            kind: flags["stripe_" + kind + "_enabled"]
                            for kind in ("checkout", "query", "callback")
                        } | {"observation": flags.get("stripe_query_observation")}
            except (httpx.HTTPError, ValueError):
                pass
            try:
                if http.head("http://web:3000/experience/operations").status_code == 200:
                    result["frontend"] = "READY"
            except httpx.HTTPError:
                pass
        _service_cache = monotonic() + 15, result
        return result


@router.get("/access", dependencies=[Depends(admin_authorized)], status_code=204)
def access() -> Response:
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


class PortalCaseDay(BaseModel):
    day: date
    received: int
    resolved: int


class PortalOverview(BaseModel):
    series: list[PortalCaseDay]
    start: datetime
    days: int
    p95: float | None
    violations: int


class PortalReadiness(BaseModel):
    observed_at: datetime
    frontend: Literal["READY", "UNAVAILABLE"]
    backend: Literal["READY", "UNAVAILABLE"]
    commerce_readiness: Literal["READY", "UNAVAILABLE"]
    supervisor_healthy: bool | None


class PortalOperationsSummary(BaseModel):
    overview: PortalOverview
    services: PortalReadiness


@router.get("/summary", dependencies=[Depends(require_portal_session)])
def portal_summary(
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    days: Literal["1", "7", "30"] = "7",
) -> PortalOperationsSummary:
    response.headers["Cache-Control"] = "no-store"
    return PortalOperationsSummary(
        overview=PortalOverview.model_validate(operations(db, "overview", int(days), None)),
        services=PortalReadiness.model_validate(service_status(db)),
    )


class PortalCommerceOrder(BaseModel):
    order_code: str
    status: str
    payment_status: str
    total_vnd: int = Field(ge=0)


_portal_orders = TypeAdapter(list[PortalCommerceOrder])


def _configured_commerce_binding(db: Session) -> CommerceSourceBinding:
    settings = get_settings()
    active = db.execute(
        active_commerce_sources(datetime.now(UTC))
        .where(
            MerchantWorkspace.merchant_id == settings.commerce_merchant_id,
            MerchantWorkspace.commerce_session_id == settings.commerce_session_id,
            CommerceSourceBinding.merchant_id == settings.commerce_merchant_id,
            CommerceSourceBinding.commerce_session_id == settings.commerce_session_id,
            CommerceSourceBinding.commerce_world_epoch == settings.commerce_world_epoch,
        )
        .limit(1)
    ).first()
    if active is None:
        raise HTTPException(
            503, "COMMERCE_WORKSPACE_UNAVAILABLE", headers={"Cache-Control": "no-store"}
        )
    return active[1]


@router.get("/commerce-overview", dependencies=[Depends(require_portal_session)])
def portal_commerce_overview(
    response: Response, db: Annotated[Session, Depends(get_db)]
) -> list[PortalCommerceOrder]:
    """Read recent orders from the configured, active merchant workspace."""
    connector = build_connector_for_binding(_configured_commerce_binding(db)).with_timeout(2)
    db.rollback()
    try:
        orders, _ = connector.list_orders(limit=8, newest_first=True)
        result = _portal_orders.validate_python(orders)
    except (CommerceConnectorError, ValidationError) as exc:
        raise HTTPException(
            503, "COMMERCE_ORDERS_UNAVAILABLE", headers={"Cache-Control": "no-store"}
        ) from exc
    response.headers["Cache-Control"] = "no-store"
    return result


class PortalLiveIncident(BaseModel):
    id: str
    title_vi: str
    observed_at: datetime
    state: str
    case_id: str | None
    verified_at: datetime | None


class PortalLiveHealth(BaseModel):
    rps: float | None
    p95_latency_ms: float | None
    error_rate: float | None
    outbox_lag: float | None


class PortalLiveOverview(BaseModel):
    source_status: str
    observed_at: datetime | None
    orders_observed: int | None
    active_incidents: int
    verified_recoveries: int
    open_work: int
    business_health: PortalLiveHealth
    incidents: list[PortalLiveIncident]


def _live_health(coverage: dict[str, Any]) -> PortalLiveHealth:
    telemetry = coverage.get("open_world")
    signals = (
        telemetry.get("signals")
        if isinstance(telemetry, dict) and telemetry.get("telemetry_available")
        else None
    )

    def metric(key: str) -> float | None:
        value = signals.get(key) if isinstance(signals, dict) else None
        if isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value):
            return float(value)
        return None

    return PortalLiveHealth(
        rps=metric("rps"),
        p95_latency_ms=metric("p95_latency_ms"),
        error_rate=metric("error_rate"),
        outbox_lag=metric("outbox_lag"),
    )


@router.get("/live-overview", dependencies=[Depends(require_portal_session)])
def portal_live_overview(
    response: Response, db: Annotated[Session, Depends(get_db)]
) -> PortalLiveOverview:
    binding = _configured_commerce_binding(db)
    scope = (
        AnomalyObservation.source_binding_id == binding.id,
        AnomalyObservation.session_id == binding.session_id,
        AnomalyObservation.world_epoch == binding.world_epoch,
        AnomalyObservation.merchant_id == binding.merchant_id,
    )
    active_count, verified_count = db.execute(
        select(
            func.count().filter(
                AnomalyObservation.lifecycle_state.in_(
                    ("OBSERVED", "INVESTIGATING", "RECOVERY_PENDING", "ESCALATED")
                )
            ),
            func.count().filter(
                AnomalyObservation.lifecycle_state == "RECOVERED",
                AnomalyObservation.verification_verdict == "VERIFIED_RECOVERY",
            ),
        )
        .select_from(AnomalyObservation)
        .where(*scope)
    ).one()
    work_count = db.scalar(
        select(func.count())
        .select_from(MerchantWorkItem)
        .where(*work_scope(binding), MerchantWorkItem.state == "OPEN")
    )
    rows = db.scalars(
        select(AnomalyObservation)
        .where(*scope)
        .order_by(AnomalyObservation.last_observed_at.desc(), AnomalyObservation.id)
        .limit(3)
    )
    incidents = []
    for row in rows:
        classified = classify_anomaly(
            detector_code=row.detector_code,
            anomaly_type=row.anomaly_type,
            affected_order_id=row.affected_order_id,
            affected_payment_id=row.affected_payment_id,
            affected_entities=row.affected_entities_json,
            evidence_refs=row.evidence_refs_json,
        )
        verified = (
            row.lifecycle_state == "RECOVERED" and row.verification_verdict == "VERIFIED_RECOVERY"
        )
        incidents.append(
            PortalLiveIncident(
                id=row.id,
                title_vi=classified.title_vi,
                observed_at=row.last_observed_at,
                state=row.lifecycle_state,
                case_id=row.linked_case_id,
                verified_at=row.verified_recovered_at if verified else None,
            )
        )
    coverage = binding.last_scan_coverage_json or {}
    scanned = coverage.get("orders_scanned")
    response.headers["Cache-Control"] = "no-store"
    return PortalLiveOverview(
        source_status=source_state(binding),
        observed_at=binding.last_successful_scan_at,
        orders_observed=scanned if type(scanned) is int and scanned >= 0 else None,
        active_incidents=active_count,
        verified_recoveries=verified_count,
        open_work=work_count or 0,
        business_health=_live_health(coverage),
        incidents=incidents,
    )


class PortalMonitoringSnapshot(BaseModel):
    status: MonitoringStatusResponse
    anomalies: list[dict[str, Any]]


@router.get("/monitoring", dependencies=[Depends(require_portal_session)])
def portal_monitoring(
    response: Response, db: Annotated[Session, Depends(get_db)]
) -> PortalMonitoringSnapshot:
    binding = _configured_commerce_binding(db)
    rows = db.scalars(
        select(AnomalyObservation)
        .where(
            AnomalyObservation.source_binding_id == binding.id,
            AnomalyObservation.session_id == binding.session_id,
            AnomalyObservation.world_epoch == binding.world_epoch,
            AnomalyObservation.merchant_id == binding.merchant_id,
        )
        .order_by(AnomalyObservation.last_observed_at.desc(), AnomalyObservation.id)
        .limit(20)
    )
    response.headers["Cache-Control"] = "no-store"
    return PortalMonitoringSnapshot(
        status=read_monitoring_status(
            db, binding.session_id, binding.world_epoch, [binding], managed=True
        ),
        anomalies=[monitoring_anomaly_card(row) for row in rows],
    )


@router.get("/status", dependencies=[Depends(admin_authorized)])
def platform_status(
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    view: Literal[
        "status",
        "resources",
        "overview",
        "cases",
        "agents",
        "commerce",
        "gateway",
        "costs",
        "safety",
        "audit",
        "settings",
        "benchmark",
    ] = "status",
    days: Literal["1", "7", "30"] = "7",
    workspace: Annotated[str | None, Query(max_length=64)] = None,
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    if view == "resources":
        return resources(get_settings().platform_metrics_path)
    if view == "status":
        return {
            **service_status(db),
            "host": resources(get_settings().platform_metrics_path)["host"],
        }
    return operations(db, view, int(days), workspace)
