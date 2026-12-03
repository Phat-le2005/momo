"""Same-origin Merchant Portal and explicit FinResolve operations."""

import time
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import MerchantPrincipal, get_current_merchant
from app.core.config import get_settings
from app.db.session import get_db
from app.merchant_operations.wire import Delegation, sign, valid
from app.models.entities import CommerceSession, Merchant, MerchantAccount, MerchantSession, Order

router = APIRouter(prefix="/api/v1", tags=["product-merchant-operations"])
Actor = Annotated[MerchantPrincipal, Depends(get_current_merchant)]
Db = Annotated[Session, Depends(get_db)]


class Acknowledge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    scope_revision: int = Field(ge=1)
    idempotency_key: str = Field(pattern=r"^[a-zA-Z0-9_-]{16,80}$")


def install_product_portal(app: FastAPI) -> None:
    app.include_router(router)

    @app.middleware("http")
    async def guard_product_portal(request: Request, call_next: Any) -> Response:
        settings = get_settings()
        path = request.url.path
        if not settings.merchant_portal_origin or not path.startswith("/api/v1/merchant/"):
            return await call_next(request)  # type: ignore[no-any-return]
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            if request.headers.get("Origin") != settings.merchant_portal_origin:
                return JSONResponse(
                    {"error": {"code": "ORIGIN_FORBIDDEN"}},
                    status_code=403,
                    headers={"Cache-Control": "no-store"},
                )
            if path == "/api/v1/merchant/payments/sync-now" or path.endswith(
                ("/decision", "/reconciliation/resolve", "/querydr")
            ):
                return JSONResponse(
                    {"error": {"code": "FINANCIAL_ACTION_UNAVAILABLE"}},
                    status_code=403,
                    headers={"Cache-Control": "no-store"},
                )
        response: Response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response


def _request(
    actor: MerchantPrincipal,
    db: Session,
    operation: Literal["summary", "connection", "work", "incident", "order", "acknowledge"],
    *,
    target: str = "",
    offset: int = 0,
    action: Acknowledge | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    if not settings.merchant_portal_origin:
        raise HTTPException(404, "OPERATIONS_DISABLED")
    if actor.role != "MERCHANT_OWNER":
        raise HTTPException(403, "MERCHANT_CAPABILITY_REQUIRED")
    now = int(time.time())
    claim = Delegation(
        audience="finresolve-merchant-operations/v1",
        operation=operation,
        merchant=actor.merchant_id,
        commerce_session=actor.commerce_session_id,
        commerce_epoch=actor.world_epoch,
        account=actor.merchant_account_id,
        actor_session=actor.session_id,
        operator=actor.operator_id,
        role="MERCHANT_OWNER",
        issued=now,
        expires=now + 12,
        target=target,
        offset=offset,
        revision=action.scope_revision if action else None,
        version=action.expected_version if action else None,
        idempotency_key=action.idempotency_key if action else "",
    )
    # Auth and order checks are reads. Release their transaction before calling the other API.
    db.rollback()
    try:
        with httpx.Client(timeout=3, follow_redirects=False, trust_env=False) as http:
            response = http.post(
                "http://api:8000/api/v1/internal/merchant-operations",
                json=claim.model_dump(),
                headers={
                    "X-UOI-Signature": sign(
                        settings.merchant_delegation_secret.get_secret_value(), claim
                    )
                },
            )
            if response.status_code in {403, 404, 409, 422}:
                code = {
                    403: "ACCESS_NO_LONGER_VALID",
                    404: "SCOPED_RECORD_UNAVAILABLE",
                    409: "REFRESH_SCOPE_OR_WORK",
                    422: "INVALID_OPERATION",
                }[response.status_code]
                raise HTTPException(response.status_code, code)
            response.raise_for_status()
            body = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(503, "OPERATIONS_UNAVAILABLE") from exc
    if not isinstance(body, dict) or "data" not in body:
        raise HTTPException(503, "OPERATIONS_UNAVAILABLE")
    return body


@router.get("/merchant/operations/{view}")
def operations_view(
    view: Literal["summary", "connection", "work", "incident"],
    actor: Actor,
    db: Db,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> dict[str, Any]:
    return _request(actor, db, view, offset=offset)


@router.get("/merchant/operations/incident/{incident_id}")
def incident(incident_id: str, actor: Actor, db: Db) -> dict[str, Any]:
    if not 1 <= len(incident_id) <= 64:
        raise HTTPException(404, "INCIDENT_NOT_FOUND")
    return _request(actor, db, "incident", target=incident_id)


@router.get("/merchant/orders/{order_id}/operations")
def order_context(order_id: str, actor: Actor, db: Db) -> dict[str, Any]:
    if (
        db.scalar(
            select(Order.id).where(
                Order.id == order_id,
                Order.merchant_id == actor.merchant_id,
                Order.commerce_session_id == actor.commerce_session_id,
                Order.world_epoch == actor.world_epoch,
            )
        )
        is None
    ):
        raise HTTPException(404, "ORDER_NOT_FOUND")
    return _request(actor, db, "order", target=order_id)


@router.post("/merchant/operations/work/{item_id}/acknowledge")
def acknowledge(item_id: str, body: Acknowledge, actor: Actor, db: Db) -> dict[str, Any]:
    if len(item_id) != 64 or any(c not in "0123456789abcdef" for c in item_id):
        raise HTTPException(404, "WORK_NOT_FOUND")
    return _request(actor, db, "acknowledge", action=body, target=item_id)


@router.post("/internal/merchant-actor", status_code=204, response_class=Response)
def merchant_actor(
    body: Delegation,
    db: Db,
    x_uoi_signature: Annotated[str, Header(max_length=64)] = "",
) -> Response:
    settings = get_settings()
    if not settings.merchant_portal_origin:
        raise HTTPException(404, "OPERATIONS_DISABLED")
    if body.operation != "acknowledge" or not valid(
        settings.merchant_delegation_secret.get_secret_value(), body, x_uoi_signature, "actor-check"
    ):
        raise HTTPException(401, "DELEGATION_INVALID")
    active = db.scalar(
        select(MerchantSession.id)
        .join(MerchantAccount, MerchantAccount.id == MerchantSession.merchant_account_id)
        .join(CommerceSession, CommerceSession.id == MerchantSession.commerce_session_id)
        .join(Merchant, Merchant.id == MerchantSession.merchant_id)
        .where(
            MerchantSession.id == body.actor_session,
            MerchantSession.merchant_account_id == body.account,
            MerchantSession.merchant_id == body.merchant,
            MerchantSession.commerce_session_id == body.commerce_session,
            MerchantSession.operator_id == body.operator,
            MerchantSession.revoked_at.is_(None),
            MerchantSession.expires_at > datetime.now(UTC),
            MerchantAccount.merchant_id == body.merchant,
            MerchantAccount.is_active.is_(True),
            MerchantAccount.role == body.role,
            Merchant.is_active.is_(True),
            CommerceSession.is_active.is_(True),
            CommerceSession.merchant_id == body.merchant,
            CommerceSession.world_epoch == body.commerce_epoch,
        )
    )
    if not active:
        raise HTTPException(403, "ACTOR_NOT_CURRENT")
    return Response(status_code=204)
