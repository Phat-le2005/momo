"""Private read-only platform operations, using bounded host snapshots."""

import hmac
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import get_db
from app.models import CommerceSourceBinding, GeminiAttempt, SupervisorJob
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


def metrics(path: str) -> dict[str, Any]:
    if not path:
        return {"state": "UNAVAILABLE"}
    try:
        with Path(path).open("rb") as stream:
            data = json.loads(stream.read(4097))
        measured = datetime.fromisoformat(data["measured_at"]).astimezone(UTC)
        age = (datetime.now(UTC) - measured).total_seconds()
        values = {
            k: data[k]
            for k in (
                "cpu_percent",
                "ram_total",
                "ram_available",
                "disk_capacity",
                "disk_available",
            )
        }
        if not all(type(v) in (int, float) and v >= 0 for v in values.values()):
            raise ValueError("Invalid metric value")
        if (
            data["source"] != "LINUX_HOST_PROCFS"
            or not -2 <= age
            or values["cpu_percent"] > 100
            or values["ram_available"] > values["ram_total"]
            or values["disk_available"] > values["disk_capacity"]
        ):
            raise ValueError("Invalid host snapshot")
    except (OSError, KeyError, TypeError, ValueError, OverflowError):
        return {"state": "UNAVAILABLE"}
    return {
        "state": "STALE" if age > 120 else "CURRENT",
        "measured_at": measured,
        "source": "LINUX_HOST_PROCFS",
        "gpu": "UNKNOWN",
        **values,
    }


@router.get("/access", dependencies=[Depends(admin_authorized)], status_code=204)
def access() -> Response:
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.get("/status", dependencies=[Depends(admin_authorized)])
def platform_status(response: Response, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    db.execute(text("SELECT 1"))
    worker = get_worker_health(db)
    now = datetime.now(UTC)
    result = {
        "observed_at": now,
        "host": metrics(get_settings().platform_metrics_path),
        "finresolve_database": "READY",
        "supervisor_healthy": worker["worker_healthy"],
        "supervisor_heartbeat_at": worker["latest_worker_heartbeat_at"],
        "supervisor_queue": db.scalar(
            select(func.count()).select_from(SupervisorJob).where(SupervisorJob.status == "QUEUED")
        ),
        "monitor_heartbeat_at": db.scalar(
            select(func.max(CommerceSourceBinding.last_heartbeat_at))
        ),
    }
    attempts = (
        db.execute(
            select(GeminiAttempt.status, func.count())
            .where(GeminiAttempt.started_at >= (now - timedelta(hours=1)).timestamp())
            .group_by(GeminiAttempt.status)
        )
        .tuples()
        .all()
    )
    db.rollback()
    try:
        with httpx.Client(timeout=1.5, follow_redirects=False, trust_env=False) as http:
            commerce_ready = http.get("http://commerce-api:8100/readyz").status_code == 200
    except httpx.HTTPError:
        commerce_ready = False
    return {
        **result,
        "commerce_readiness": "READY" if commerce_ready else "UNAVAILABLE",
        "gateway_attempts_by_status_last_hour": dict(attempts),
        "gateway_billing": None,
    }
