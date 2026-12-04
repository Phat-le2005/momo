"""Bounded platform projections. Only managed workspace cases contribute to operations KPIs."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, cast

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session
from sqlalchemy.sql import Executable
from sqlalchemy.sql.selectable import GenerativeSelect

from app.connectors.commerce import CommerceConnectorError
from app.core.config import get_settings
from app.models import (
    ActionProposal,
    AgentMemoryRun,
    AgentTask,
    Approval,
    Case,
    CaseEvent,
    CommerceSourceBinding,
    DemoSession,
    GeminiAttempt,
    GeminiBilling,
    GeminiLimit,
    MerchantWorkspace,
    MerchantWorkspaceAudit,
    RiskSignal,
    SharedReadAttempt,
    SharedReadConsumer,
    SupervisorActivity,
    Verification,
)
from app.monitoring.service import build_connector_for_binding


@lru_cache(maxsize=1)
def benchmark() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(Path(__file__).with_name("benchmark.json").read_bytes())
    return data


def rows(db: Session, query: GenerativeSelect) -> list[dict[str, Any]]:
    statement = cast(Executable, query.limit(50))
    return [dict(row) for row in db.execute(statement).mappings()]


def active_commerce_sources(
    now: datetime,
) -> Select[MerchantWorkspace, CommerceSourceBinding]:
    return (
        select(MerchantWorkspace, CommerceSourceBinding)
        .join(CommerceSourceBinding, MerchantWorkspace.binding_id == CommerceSourceBinding.id)
        .join(DemoSession, CommerceSourceBinding.session_id == DemoSession.id)
        .where(
            MerchantWorkspace.status == "ACTIVE",
            DemoSession.managed_workspace.is_(True),
            DemoSession.status == "ACTIVE",
            DemoSession.expires_at > now,
            CommerceSourceBinding.is_enabled.is_(True),
            CommerceSourceBinding.world_reset_required.is_(False),
        )
        .order_by(MerchantWorkspace.id)
    )


def operations(db: Session, view: str, days: int, workspace: str | None) -> dict[str, Any]:
    now = datetime.now(UTC)
    start = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    managed = select(DemoSession.id).where(DemoSession.managed_workspace.is_(True))
    cases = (Case.session_id.in_(managed), Case.created_at >= start)
    if view == "overview":
        day = func.date(func.timezone("UTC", Case.created_at))
        series = rows(
            db,
            select(
                day.label("day"),
                func.count().label("received"),
                func.count().filter(Case.state == "RESOLVED").label("resolved"),
            )
            .where(*cases)
            .group_by(day)
            .order_by(day),
        )
        verifications = (
            select(Verification.case_id, func.min(Verification.checked_at).label("verified_at"))
            .join(Case)
            .where(
                *cases,
                Case.state == "RESOLVED",
                Verification.verdict == "PASSED",
                Verification.checked_at >= Case.created_at,
            )
            .group_by(Verification.case_id)
            .subquery()
        )
        latency = db.scalar(
            select(
                func.percentile_cont(0.95).within_group(
                    func.extract("epoch", verifications.c.verified_at - Case.created_at)
                )
            ).join(verifications, verifications.c.case_id == Case.id)
        )
        violations = db.scalar(
            select(func.count(RiskSignal.id)).where(
                RiskSignal.category == "CONFIRMED_POLICY_VIOLATION",
                RiskSignal.created_at >= start,
                RiskSignal.session_id.in_(managed),
            )
        )
        return {
            "series": series,
            "start": start,
            "days": days,
            "p95": latency,
            "violations": violations,
        }
    if view == "cases":
        return {
            "cases": rows(
                db,
                select(Case.id, Case.type, Case.state, Case.created_at)
                .where(*cases)
                .order_by(Case.created_at.desc()),
            )
        }
    if view == "agents":
        return {
            "graph": rows(
                db,
                select(
                    AgentTask.case_id,
                    AgentTask.id.label("node"),
                    AgentTask.role,
                    AgentTask.adaptive_contract["root_id"].as_string().label("parent"),
                    AgentTask.state.label("status"),
                    AgentTask.adaptive_receipt["reasoning_lifecycle"]
                    .as_string()
                    .label("lifecycle"),
                )
                .where(
                    AgentTask.session_id.in_(managed),
                    AgentTask.created_at >= start,
                    AgentTask.adaptive_contract.is_not(None),
                )
                .order_by(AgentTask.created_at.desc()),
            ),
            "tools": rows(
                db,
                select(
                    SharedReadConsumer.case_id,
                    SharedReadConsumer.use_kind,
                    SharedReadAttempt.state,
                    SharedReadAttempt.started_at,
                )
                .join(SharedReadAttempt)
                .where(
                    SharedReadAttempt.session_id.in_(managed), SharedReadAttempt.started_at >= start
                )
                .order_by(SharedReadAttempt.started_at.desc()),
            ),
            "tasks": rows(
                db,
                select(AgentTask.case_id, AgentTask.role, AgentTask.state, AgentTask.created_at)
                .where(AgentTask.session_id.in_(managed), AgentTask.created_at >= start)
                .order_by(AgentTask.created_at.desc()),
            ),
            "timeline": rows(
                db,
                select(
                    SupervisorActivity.case_id,
                    SupervisorActivity.job_id,
                    SupervisorActivity.kind,
                    SupervisorActivity.created_at,
                )
                .where(
                    SupervisorActivity.session_id.in_(managed),
                    SupervisorActivity.created_at >= start,
                )
                .order_by(SupervisorActivity.created_at.desc()),
            ),
            "memory": rows(
                db,
                select(
                    AgentMemoryRun.case_id,
                    AgentMemoryRun.execution_mode,
                    AgentMemoryRun.status,
                    AgentMemoryRun.version,
                )
                .where(AgentMemoryRun.session_id.in_(managed), AgentMemoryRun.updated_at >= start)
                .order_by(AgentMemoryRun.updated_at.desc()),
            ),
            "verifications": rows(
                db,
                select(Verification.case_id, Verification.verdict, Verification.checked_at)
                .join(Case)
                .where(Case.session_id.in_(managed), Verification.checked_at >= start)
                .order_by(Verification.checked_at.desc()),
            ),
        }
    if view == "costs" or view == "gateway":
        # Only managed-session generations contribute to operational usage.
        g = GeminiAttempt
        attempts = (
            select(
                g,
                func.row_number()
                .over(
                    partition_by=func.coalesce(g.logical_turn_id, g.id),
                    order_by=(g.started_at, g.id),
                )
                .label("sequence"),
            )
            .where(
                g.started_at >= start.timestamp(),
                g.budget_session_id.in_(managed),
                g.kind == "GENERATE",
            )
            .subquery()
        )
        a = attempts.c
        usage = rows(
            db,
            select(
                a.model,
                a.status,
                func.count().label("attempts"),
                func.count().filter(a.sequence > 1).label("retries"),
                func.sum(a.total_tokens).label("tokens"),
                func.avg(a.latency_ms).label("latency_ms"),
                func.sum(a.paid_estimate_usd).label("estimate_usd"),
                func.count(a.paid_estimate_usd).label("priced"),
            )
            .group_by(a.model, a.status)
            .order_by(func.count().desc()),
        )
        gq = GeminiLimit
        quotas = (
            rows(
                db,
                select(
                    gq.model, gq.project, gq.rpm, gq.tpm, gq.rpd, gq.expires_at, gq.cooldown_until
                ).order_by(gq.model, gq.project),
            )
            if view == "gateway"
            else []
        )
        for quota in quotas:
            quota["expires"] = datetime.fromtimestamp(quota.pop("expires_at"), UTC)
            quota["state"] = (
                "STALE"
                if quota["expires"] <= now
                else "COOLDOWN"
                if quota.pop("cooldown_until") > now.timestamp()
                else "CURRENT"
            )
            quota.pop("cooldown_until", None)
        # Invoices cover entire projects and calendar months. Never prorate or mix currencies.
        billing = rows(
            db,
            select(
                GeminiBilling.project,
                GeminiBilling.invoice_month,
                GeminiBilling.currency,
                GeminiBilling.net_cost,
            )
            .where(
                GeminiBilling.invoice_month >= start.date().replace(day=1),
                GeminiBilling.invoice_month <= now.date(),
            )
            .order_by(GeminiBilling.invoice_month.desc()),
        )
        return {"usage": usage, "billing": billing, "quotas": quotas}
    if view == "safety":
        return {
            "proposals": rows(
                db,
                select(
                    ActionProposal.case_id,
                    ActionProposal.action_type,
                    ActionProposal.risk_level,
                    ActionProposal.status,
                )
                .where(ActionProposal.session_id.in_(managed), ActionProposal.created_at >= start)
                .order_by(ActionProposal.created_at.desc()),
            ),
            "decisions": rows(
                db,
                select(
                    ActionProposal.case_id,
                    Approval.decision,
                    Approval.approver_role,
                    Approval.policy_version,
                    Approval.created_at,
                )
                .join(ActionProposal)
                .where(ActionProposal.session_id.in_(managed), Approval.created_at >= start)
                .order_by(Approval.created_at.desc()),
            ),
        }
    if view == "audit":
        return {
            "audit": rows(
                db,
                select(
                    MerchantWorkspaceAudit.created_at,
                    MerchantWorkspaceAudit.operation,
                    MerchantWorkspaceAudit.actor_operator,
                    MerchantWorkspaceAudit.workspace_id,
                )
                .where(MerchantWorkspaceAudit.created_at >= start)
                .order_by(MerchantWorkspaceAudit.created_at.desc()),
            ),
            "events": rows(
                db,
                select(CaseEvent.created_at, CaseEvent.case_id, CaseEvent.type)
                .where(CaseEvent.session_id.in_(managed), CaseEvent.created_at >= start)
                .order_by(CaseEvent.created_at.desc()),
            ),
        }
    if view == "commerce":
        grants = active_commerce_sources(now)
        available = db.execute(grants.limit(50)).all()
        options = [{"id": grant.id, "merchant": grant.merchant_id} for grant, _ in available]
        active = next(
            (
                (grant, binding)
                for grant, binding in available
                if workspace is None or workspace == grant.id
            ),
            None,
        )
        register = None
        if active:
            connector = build_connector_for_binding(active[1]).with_timeout(2)
            db.rollback()
            try:
                register = connector.operations_register(days)
            except CommerceConnectorError:
                pass
        return {"workspaces": options, "register": register}
    if view == "benchmark":
        return benchmark()
    settings = get_settings()
    return {
        "environment": settings.app_env,
        "parallel_tools": settings.agent_parallel_tools_enabled,
        "shared_reads": settings.agent_shared_reads_enabled,
        "caro": settings.adaptive_coordinator_enabled,
        "gateway": settings.gemini_gateway_enabled,
        "autonomous_recovery": settings.autonomous_recovery_enabled,
    }
