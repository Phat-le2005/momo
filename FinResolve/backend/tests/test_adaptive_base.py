"""G7 product path proofs using PostgreSQL and explicit synthetic routing."""

import json
from dataclasses import replace

import httpx
import pytest
from sqlalchemy import select

from app.ai_core import adaptive_integration
from app.ai_core.adaptive_objectives import Objective, ObjectiveRegistry, ObjectiveRule
from app.ai_core.agents.budget import DeadlineController
from app.ai_core.agents.registry import build_default_agent_registry
from app.ai_core.agents.runtime import ModelAgentPlannerAdapter
from app.ai_core.shadow_safety import ShadowAccess, ShadowRead, ShadowRole
from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.models import AgentTask, Case
from app.policy.recovery_skills import LOCAL_ORDER_SYNC, RecoverySkillRegistry
from app.supervisor.service import process_next_supervisor_job
from tests import test_g2_shared_reads as g2
from tests.test_adaptive_integration import enqueue, finish
from tests.test_g0_characterization import adapter_for, gemini_fixture
from tests.test_shadow_safety import claim

subject = g2.subject


def test_objective_extension_persists_worker_receipt(subject, monkeypatch):
    monkeypatch.setattr(get_settings(), "adaptive_coordinator_enabled", True)
    registry = ObjectiveRegistry(
        (
            ObjectiveRule(
                Objective("SYNTHETIC_LEDGER_CHECK", 2, "D01", "PAYMENT_SYNC_MISMATCH", "HIGH"),
                lambda case, _: case.type == "PAYMENT_DISPUTE",
            ),
        )
    )
    investigate = adaptive_integration.investigate
    monkeypatch.setattr(
        adaptive_integration, "investigate", lambda *args: investigate(*args, objectives=registry)
    )
    enqueue(subject)
    assert process_next_supervisor_job(session_id=subject, force_when_paused=True)
    event = finish(subject)
    with get_sessionmaker()() as db:
        task = db.scalars(select(AgentTask).where(AgentTask.adaptive_contract.is_not(None))).one()
        assert task.state == "COMPLETED"
        assert task.adaptive_contract["objective_code"] == "SYNTHETIC_LEDGER_CHECK"
        assert task.adaptive_contract["objective_revision"] == 2
        assert task.adaptive_receipt["run_id"] == event.payload_json["run_id"]
        assert task.adaptive_receipt["proposal_id"] == event.payload_json["proposal_id"]
        assert task.evidence_refs


def test_same_material_checkpoint_does_not_repeat_reads(subject, monkeypatch):
    monkeypatch.setattr(get_settings(), "adaptive_coordinator_enabled", True)
    with claim(subject), get_sessionmaker()() as db:
        db.get(Case, "CASE-G2").type = "REFUND_REQUEST"
        db.commit()
        first = adaptive_integration.investigate(db, "CASE-G2", subject)
        second = adaptive_integration.investigate(db, "CASE-G2", subject)
    assert first.logical_reads == 3
    assert second.outcome == "PRIOR_TASK_REVIEW_REQUIRED"
    assert second.logical_reads == second.llm_calls == 0
    with get_sessionmaker()() as db:
        tasks = db.scalars(select(AgentTask).where(AgentTask.adaptive_contract.is_not(None))).all()
        assert len(tasks) == 1 and tasks[0].adaptive_receipt["run_id"] == first.run_id


@pytest.mark.parametrize("scenario", ["permitted", "foreign", "disabled", "unregistered"])
def test_model_typed_dag_uses_worker_admission(subject, monkeypatch, scenario):
    foreign = scenario == "foreign"
    eligible = scenario in {"permitted", "foreign"}
    agents = build_default_agent_registry()
    agent_id = "synthetic_ledger_specialist"
    if scenario != "unregistered":
        agents.register(
            agents.resolve("finance_agent").model_copy(update={"agent_id": agent_id}),
            validate_prompt=False,
        )
        if eligible:
            agents.enable(agent_id)
        else:
            agents.disable(agent_id)
    objectives = ObjectiveRegistry(
        (
            ObjectiveRule(
                Objective(
                    "SYNTHETIC_DELIVERY",
                    1,
                    "D08",
                    "OPERATIONAL_DEGRADATION",
                    "CRITICAL",
                    planner_agent=agent_id,
                ),
                lambda case, _: case.type == "PAYMENT_DISPUTE",
            ),
        )
    )
    monkeypatch.setattr(get_settings(), "adaptive_coordinator_enabled", True)
    enqueue(subject, cross_domain=True)
    requests = []

    def handler(request):
        requests.append(request.content)
        return gemini_fixture(
            json.dumps(
                {
                    "action_kind": "PARALLEL_READ_TOOLS",
                    "read_tasks": [
                        {
                            "task_id": "payment_lookup",
                            "tool_name": "get_payment_record",
                            "args": {"payment_id": "ungranted-target" if foreign else "payment"},
                        },
                        {
                            "task_id": "refund_lookup",
                            "tool_name": "get_refund_history",
                            "arg_refs": {
                                "payment_id": {
                                    "from_task_id": "payment_lookup",
                                    "output_field": "payment_id",
                                },
                            },
                        },
                    ],
                }
            ),
            usage={"promptTokenCount": 30, "candidatesTokenCount": 10, "totalTokenCount": 40},
        )

    investigate = adaptive_integration.investigate
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        planner = ModelAgentPlannerAdapter(adapter_for(http))
        monkeypatch.setattr(
            adaptive_integration,
            "investigate",
            lambda *args: investigate(*args, planner=planner, agents=agents, objectives=objectives),
        )
        assert process_next_supervisor_job(session_id=subject, force_when_paused=True)
    event = finish(subject)
    assert len(requests) == int(eligible)
    for request in requests:
        for raw_id in (subject, g2.ORDER_ID, g2.PAYMENT_ID):
            assert raw_id.encode() not in request
    assert event.payload_json["proposal_id"] is None
    assert event.payload_json["physical_reads"] == (4 if scenario == "permitted" else 2)
    assert event.payload_json["stop_reason"] == (
        "REVIEW_REQUIRED" if scenario == "permitted" else "FENCED_OR_UNAVAILABLE"
    )
    with get_sessionmaker()() as db:
        task = db.scalars(select(AgentTask).where(AgentTask.adaptive_contract.is_not(None))).one()
        steps = task.adaptive_receipt["steps"]
        if scenario != "permitted":
            assert task.handoff_json == {}
        if scenario == "permitted":
            assert task.handoff_json == {
                "kind": "B1_READ_PLAN",
                "version": 1,
                "nodes": [
                    {"id": "read_1", "tool": "get_payment_record", "depends_on": []},
                    {"id": "read_2", "tool": "get_refund_history", "depends_on": ["read_1"]},
                ],
            }
            ids = [step["task_id"] for step in steps if step["stage"] == "read"]
            assert ids.index("read_1") < ids.index("read_2")


def test_objective_change_fences_old_read_scope(subject):
    with claim(subject):
        old_access = ShadowAccess("CASE-G2", "INC-G2", DeadlineController(15))
        with get_sessionmaker().begin() as db:
            case = db.get(Case, "CASE-G2")
            case.type = "REFUND_REQUEST"
            assert case.version == old_access.scope.case_version
        with pytest.raises(PermissionError, match="SHADOW_CASE_CHANGED"):
            old_access.read(ShadowRole.FINANCE, ShadowRead.PAYMENT)


def test_recovery_skill_descriptor_extension_keeps_action_authority():
    extension = replace(LOCAL_ORDER_SYNC, version="SYNTHETIC_ORDER_SYNC_V1")
    registry = RecoverySkillRegistry((LOCAL_ORDER_SYNC, extension))
    assert (
        registry.resolve(extension.version, action_type="ORDER_SYNC", source_mode="MOCK")
        == extension
    )
    assert registry.resolve(extension.version, action_type="REFUND", source_mode="MOCK") is None
    assert registry.resolve(extension.version, action_type="ORDER_SYNC", source_mode="REAL") is None
    assert registry.resolve("UNREGISTERED", action_type="ORDER_SYNC", source_mode="MOCK") is None
    with pytest.raises(ValueError, match="INVALID_RECOVERY_SKILL"):
        RecoverySkillRegistry((replace(extension, required_preconditions=frozenset({"forged"})),))
