"""FastAPI application entrypoint for FinShop LIVE independent Commerce API."""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select, text

from app.api.chaos import router as chaos_router
from app.api.merchant import router as merchant_router
from app.api.service_read import router as service_read_router
from app.api.service_write import router as service_write_router
from app.api.storefront import router as storefront_router
from app.core.auth import CUSTOMER_COOKIE_NAME, MERCHANT_COOKIE_NAME
from app.core.config import get_settings
from app.core.errors import CommerceError
from app.core.telemetry import get_telemetry_collector
from app.db.session import get_engine, get_sessionmaker
from app.merchant_operations.api import install_product_portal
from app.models.entities import PaymentQueryAttempt
from app.models.enums import PaymentProvider
from app.services.seed import seed_commerce_data

logger = logging.getLogger("finshop.commerce.api")


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    try:
        maker = get_sessionmaker()
        with maker() as db:
            seed_commerce_data(db)
    except Exception as exc:  # noqa: BLE001
        if get_settings().browser_cookie_only:
            raise RuntimeError("FinShop production seed failed") from None
        logger.warning("Startup seed skipped (DB may not be migrated yet): %s", exc)
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="FinShop LIVE — Independent Commerce API",
        version="0.1.0",
        lifespan=_lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def _enforce_browser_origin(request: Request, call_next: Any) -> Any:
        if settings.browser_cookie_only and request.url.path.startswith("/api/"):
            origin = request.headers.get("origin")
            has_session_cookie = any(
                name in request.cookies for name in (CUSTOMER_COOKIE_NAME, MERCHANT_COOKIE_NAME)
            )
            changes_state = request.method not in {"GET", "HEAD", "OPTIONS"}
            expected = f"https://{request.url.netloc.lower()}"
            if (
                origin is not None and (origin != expected or origin not in settings.cors_origins)
            ) or (changes_state and has_session_cookie and origin is None):
                return JSONResponse(
                    status_code=403,
                    content={"error": {"code": "ORIGIN_DENIED", "message": "Origin not allowed"}},
                    headers={"Cache-Control": "no-store"},
                )
        response = await call_next(request)
        if settings.browser_cookie_only and request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.middleware("http")
    async def _limit_request_body(request: Request, call_next: Any) -> Any:
        cl = request.headers.get("content-length")
        if cl and cl.isdigit() and int(cl) > settings.max_request_body_bytes:
            return JSONResponse(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                content={
                    "error": {
                        "code": "PAYLOAD_TOO_LARGE",
                        "message": "Request body exceeds maximum allowed size",
                    }
                },
            )
        return await call_next(request)

    @app.middleware("http")
    async def _measure_operational_telemetry(request: Request, call_next: Any) -> Any:
        t0 = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        get_telemetry_collector().record_http_request(
            path=request.url.path,
            status_code=response.status_code,
            duration_ms=elapsed_ms,
        )
        return response

    @app.exception_handler(CommerceError)
    async def _handle_commerce_error(_request: Request, exc: CommerceError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.code.value,
                    "message": exc.message,
                    "details": exc.details,
                }
            },
        )

    @app.get("/healthz", tags=["health"])
    def healthz() -> dict[str, str]:
        return {"status": "ok", "service": settings.app_name, "source_mode": settings.source_mode}

    @app.get("/readyz", tags=["health"])
    def readyz() -> JSONResponse:
        from app.core.ocr import get_ocr_readiness, verify_receipt_storage_writable

        engine = get_engine()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            stripe_observation = None
            if settings.stripe_query_enabled:
                query = PaymentQueryAttempt
                recent = conn.execute(
                    select(query.created_at, query.http_status, query.error_message.is_not(None))
                    .where(
                        query.provider == PaymentProvider.STRIPE_SANDBOX.value,
                        query.command == "hosted-query",
                        query.error_message.is_distinct_from("IN_FLIGHT"),
                        query.created_at >= datetime.now(UTC) - timedelta(hours=1),
                    )
                    .order_by(query.created_at.desc())
                    .limit(1)
                ).first()
                if recent:
                    stamp, status, failed = recent
                    stripe_observation = {
                        "at": stamp.isoformat(),
                        "state": "RESPONDED" if status == 200 and not failed else "FAILED",
                    }
        ocr_info = get_ocr_readiness()
        storage_info = verify_receipt_storage_writable()
        body = {
            "status": "ready" if storage_info["writable"] else "degraded",
            "database": "connected",
            "stripe_checkout_enabled": settings.stripe_checkout_enabled,
            "stripe_query_enabled": settings.stripe_query_enabled,
            "stripe_callback_enabled": settings.stripe_callback_enabled,
            "stripe_query_observation": stripe_observation,
            "source_mode": settings.source_mode,
            "ocr_ready": bool(ocr_info["ocr_ready"]),
            "ocr": ocr_info,
            "receipt_storage_writable": bool(storage_info["writable"]),
        }
        unavailable = settings.browser_cookie_only and (
            not body["receipt_storage_writable"] or not body["ocr_ready"]
        )
        return JSONResponse(body, status_code=503 if unavailable else 200)

    @app.get("/api/v1/health/ocr", tags=["health"])
    def health_ocr() -> dict[str, Any]:
        from app.core.ocr import get_ocr_readiness

        return get_ocr_readiness()

    app.include_router(storefront_router, prefix="/api/v1")
    app.include_router(merchant_router, prefix="/api/v1")
    install_product_portal(app)
    app.include_router(service_read_router, prefix="/api/v1")
    app.include_router(service_write_router, prefix="/api/v1")
    app.include_router(chaos_router, prefix="/api/v1")
    return app


app = create_app()
