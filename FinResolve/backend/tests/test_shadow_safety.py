"""Research-boundary scenarios with actual PostgreSQL admission and a fake Gemini wire."""

import json
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from app.ai_core.agents.budget import BudgetLimits, BudgetNode, DeadlineController
from app.ai_core.agents.registry import build_default_agent_registry
from app.ai_core.agents.runtime import ModelAgentPlannerAdapter
from app.ai_core.shadow_safety import ShadowAccess, ShadowRead, ShadowRole
from app.ai_core.telemetry import JobSupersededError, reset_execution_context, set_execution_context
from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.models import Case, IncidentCase, SharedReadConsumer, SimOrder, SupervisorJob
from app.supervisor.service import _build_execution_context, ensure_supervisor_state
from tests import test_g2_shared_reads as shared_fixture
from tests.test_g0_characterization import adapter_for, gemini_fixture
from tests.test_g2_shared_reads import ORDER_ID, PAYMENT_ID

subject = shared_fixture.subject
MARKER = "SYNTHETIC-PRIVACY-MARKER"


@contextmanager
def claim(sid, *, case_id="CASE-G2"):
    with get_sessionmaker().begin() as db:
        ensure_supervisor_state(db, sid)
        case = db.get(Case, case_id)
        case.goal = MARKER
        link = db.get(IncidentCase, f"link-{case_id}")
        link.causal_factors_json = {"order_id": ORDER_ID, "payment_id": PAYMENT_ID}
        job_id = f"SHADOW-FIXTURE-{case_id}"
        db.add(
            SupervisorJob(
                id=job_id,
                session_id=sid,
                target_case_id=case_id,
                world_epoch=1,
                job_type="INVESTIGATE_CASE",
                status="RUNNING",
                dedupe_key=job_id,
                claim_token=f"claim-{case_id}",
                locked_until=datetime.now(UTC) + timedelta(minutes=3),
            )
        )
    ctx = _build_execution_context(
        job_id=job_id,
        session_id=sid,
        claim_token=f"claim-{case_id}",
        world_epoch=1,
        worker_id="offline-shadow",
        worker_mode="LOCAL",
        challenge_id=None,
        case_id=case_id,
    )
    token = set_execution_context(ctx)
    try:
        yield
    finally:
        reset_execution_context(token)


def test_scope_role_fresh_only_and_incident_budget(subject, monkeypatch):
    monkeypatch.setattr(get_settings(), "agent_max_total_read_tools", 2)
    with claim(subject):
        access = ShadowAccess("CASE-G2", "INC-G2", DeadlineController(10))
        with pytest.raises(PermissionError, match="FENCED"):
            ShadowAccess("CASE-G2-OPS", "INC-G2", DeadlineController(10))
        with pytest.raises(PermissionError, match="NOT_GRANTED"):
            access.read(ShadowRole.FINANCE, ShadowRead.OPERATIONS)
        first = access.read(ShadowRole.LEAD, ShadowRead.ORDER)
        second = access.read(ShadowRole.FINANCE, ShadowRead.ORDER)
    with claim(subject, case_id="CASE-G2-OPS"):
        sibling = ShadowAccess("CASE-G2-OPS", "INC-G2", DeadlineController(10))
        blocked = sibling.read(ShadowRole.FINANCE, ShadowRead.ORDER)
    assert first.physical_dispatch_count == second.physical_dispatch_count == 1
    assert first.cache_hit_count == second.cache_hit_count == blocked.physical_dispatch_count == 0
    assert blocked.task_outcomes[0].tool_result.data["error_code"] == "SHARED_LOGICAL_READ_LIMIT"
    with get_sessionmaker()() as db:
        rows = db.scalars(select(SharedReadConsumer)).all()
        assert len(rows) == 2 and {r.use_kind for r in rows} == {"PHYSICAL"}


def test_real_gateway_wire_and_foreign_alias_rejected(subject):
    bodies = []

    def handler(request):
        bodies.append(request.content)
        return gemini_fixture(
            json.dumps(
                {
                    "action_kind": "READ_TOOL",
                    "tool_calls": [
                        {"tool_name": "get_refund_history", "args": {"payment_id": "foreign"}}
                    ],
                }
            ),
            usage={"promptTokenCount": 30, "candidatesTokenCount": 10, "totalTokenCount": 40},
        )

    with claim(subject), httpx.Client(transport=httpx.MockTransport(handler)) as http:
        access = ShadowAccess("CASE-G2", "INC-G2", DeadlineController(15))
        choice = access.reason(
            role=ShadowRole.FINANCE,
            offered=ShadowRead.REFUNDS,
            payment_verified=True,
            planner=ModelAgentPlannerAdapter(adapter_for(http)),
            registry=build_default_agent_registry(),
            budget=BudgetNode(scope_name="fixture", limits=BudgetLimits(max_llm_requests=1)),
        )
        assert not access.accepts(choice, ShadowRead.REFUNDS)
    assert len(bodies) == 1 and b"offered_tool_call" in bodies[0]
    for private in (subject, MARKER, ORDER_ID, PAYMENT_ID, "CASE-G2", "INC-G2", "REF-G2"):
        assert private.encode() not in bodies[0]
    with get_sessionmaker()() as db:
        assert db.scalars(select(SharedReadConsumer)).all() == []


def test_stale_version_and_lost_claim_are_fenced(subject):
    with claim(subject):
        access = ShadowAccess("CASE-G2", "INC-G2", DeadlineController(15))
        batch = access.read(ShadowRole.FINANCE, ShadowRead.ORDER, ShadowRead.PAYMENT)
        order, payment = [o.tool_result for o in batch.task_outcomes]
        assert access.current_pair(order, payment)
        with get_sessionmaker().begin() as db:
            db.get(SimOrder, ORDER_ID).version += 1
        assert not access.current_pair(order, payment)
        with get_sessionmaker().begin() as db:
            db.get(Case, "CASE-G2").version += 1
        with pytest.raises(PermissionError, match="CASE_CHANGED"):
            access.read(ShadowRole.LEAD, ShadowRead.ORDER)
        access = ShadowAccess("CASE-G2", "INC-G2", DeadlineController(15))
        with get_sessionmaker().begin() as db:
            db.get(SupervisorJob, "SHADOW-FIXTURE-CASE-G2").claim_token = uuid4().hex
        with pytest.raises(JobSupersededError):
            access.read(ShadowRole.LEAD, ShadowRead.ORDER)
