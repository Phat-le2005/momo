"""Versioned API root mounting demo sessions, cases, policy-gated actions, and Risk Center."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app import __version__
from app.api.v1.actions import router as actions_router
from app.api.v1.agent_console import router as agent_console_router
from app.api.v1.caro_workspace import router as caro_workspace_router
from app.api.v1.case_workflow import router as case_workflow_router
from app.api.v1.cases import router as cases_router
from app.api.v1.demo_scenarios import router as demo_scenarios_router
from app.api.v1.experience import router as experience_router
from app.api.v1.gemini_gateway import router as gemini_gateway_router
from app.api.v1.incidents import router as incidents_router
from app.api.v1.judge import router as judge_router
from app.api.v1.monitoring import router as monitoring_router
from app.api.v1.portal_auth import router as portal_auth_router
from app.api.v1.public_policy import router as public_policy_router
from app.api.v1.risks import router as risks_router
from app.api.v1.sessions import router as sessions_router
from app.api.v1.supervisor import router as supervisor_router
from app.core.config import ModelMode, SourceMode, get_settings
from app.product_operations.admin import router as platform_router
from app.product_operations.api import router as merchant_operations_router

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(sessions_router)
api_v1_router.include_router(demo_scenarios_router)
api_v1_router.include_router(cases_router)
api_v1_router.include_router(actions_router)
api_v1_router.include_router(risks_router)
api_v1_router.include_router(incidents_router)
api_v1_router.include_router(supervisor_router)
api_v1_router.include_router(monitoring_router)
api_v1_router.include_router(judge_router)
api_v1_router.include_router(experience_router)
api_v1_router.include_router(caro_workspace_router)
api_v1_router.include_router(case_workflow_router)
api_v1_router.include_router(agent_console_router)
api_v1_router.include_router(public_policy_router)
api_v1_router.include_router(gemini_gateway_router)
api_v1_router.include_router(merchant_operations_router)
api_v1_router.include_router(platform_router)
api_v1_router.include_router(portal_auth_router)


class ApiMeta(BaseModel):
    api_version: str
    service_version: str
    source_mode: SourceMode
    model_mode: ModelMode
    synthetic_data_only: bool
    notice: str


@api_v1_router.get("", response_model=ApiMeta, tags=["meta"], summary="API metadata")
async def api_meta() -> ApiMeta:
    settings = get_settings()
    if settings.is_production:
        return ApiMeta(
            api_version="v1",
            service_version=__version__,
            source_mode=settings.source_mode,
            model_mode=settings.model_mode,
            synthetic_data_only=False,
            notice=(
                "Môi trường vận hành FinResolve Production. "
                "Các công cụ mô phỏng và tiêm lỗi thử nghiệm đã bị tắt."
            ),
        )
    return ApiMeta(
        api_version="v1",
        service_version=__version__,
        source_mode=settings.source_mode,
        model_mode=settings.model_mode,
        synthetic_data_only=True,
        notice=(
            "Dữ liệu mô phỏng (MOCK). Không có giao dịch tiền thật, "
            "không kết nối hệ thống thanh toán production."
        ),
    )
