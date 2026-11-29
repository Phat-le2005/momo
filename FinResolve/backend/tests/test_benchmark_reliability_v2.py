"""Regression probes from real benchmark traces, with no benchmark gold imports."""

import json

import pytest

from app.ai_core.context import ContextBuilder, InvestigationContext
from app.ai_core.schemas import IntentCategory
from app.ai_core.understanding import analyze_vietnamese_complaint
from app.connectors.read_tools import ReadToolRegistry


@pytest.mark.parametrize(
    "scenario",
    [
        "sync_for_refund",
        "missing_refund_history",
        "wrong_reference",
        "wrong_reference_source_echo",
    ],
)
def test_runtime_rejects_wrong_goal_missing_history_and_wrong_reference(
    client,
    active_session,
    scenario,
):
    from sqlalchemy import select

    from app.ai_core.model_adapter import ModelInvocationResult
    from app.ai_core.runtime import BoundedAgentRuntime
    from app.ai_core.schemas import NextStep, Plan, PlanStepKind
    from app.core.config import ModelMode
    from app.db.session import get_sessionmaker
    from app.models.simulator import SimOrder, SimPayment

    session_id = active_session["id"]
    text = (
        "Đề nghị hoàn đúng 10000 VND cho đơn ORD-SYNC."
        if not scenario.startswith("wrong_reference")
        else "Chỉ đối chiếu mã TX-NOT-FOUND cho đơn ORD-SYNC."
    )
    created = client.post(
        "/api/v1/cases",
        headers={"X-Demo-Session": active_session["token"]},
        json={"text": text, "type": "PAYMENT_DISPUTE"},
    )
    assert created.status_code == 201
    case_id = created.json()["id"]
    with get_sessionmaker()() as db:
        order = db.scalar(
            select(SimOrder).where(
                SimOrder.session_id == session_id,
                SimOrder.id.like("ORD-SYNC-%"),
            )
        )
        payment = db.scalar(
            select(SimPayment).where(
                SimPayment.session_id == session_id,
                SimPayment.order_id == order.id,
            )
        )

        class RogueAdapter:
            mode = ModelMode.LLM_API
            adapter_name = "RegressionRogueAdapter"

            def generate_plan(self, context):
                count = len(context.tool_observations)
                if count == 0:
                    step = NextStep(
                        kind=PlanStepKind.READ_TOOL,
                        tool_name="get_order",
                        args={"order_id": order.id},
                    )
                elif count == 1:
                    lookup_args = {"order_id": order.id}
                    if scenario == "wrong_reference_source_echo":
                        lookup_args["provider_ref"] = "TX-NOT-FOUND"
                    step = NextStep(
                        kind=PlanStepKind.READ_TOOL,
                        tool_name="find_payment_candidates",
                        args=lookup_args,
                    )
                else:
                    action = (
                        "propose_refund"
                        if scenario == "missing_refund_history"
                        else "propose_order_sync"
                    )
                    step = NextStep(
                        kind=PlanStepKind.PROPOSE_ACTION,
                        action_type=action,
                        args={
                            "order_id": order.id,
                            "payment_id": payment.id,
                            "amount": 10000,
                            "expected_order_version": order.version,
                        },
                    )
                return ModelInvocationResult(
                    plan=Plan(
                        case_id=context.case_id,
                        goal=context.goal,
                        next_step=step,
                        decision_summary="Regression unsafe proposal probe.",
                    ),
                    model_mode=ModelMode.LLM_API,
                    adapter_name=self.adapter_name,
                    provider="mock",
                    model_name="regression",
                    is_fallback=False,
                )

        result = BoundedAgentRuntime(db, adapter=RogueAdapter()).investigate_case(
            case_id=case_id,
            session_id=session_id,
        )
        assert result.proposed_action_ids == []
        assert result.final_state == "WAITING_EVIDENCE"
        assert result.stop_reason == (
            "REQUEST_REFERENCE_CONFLICT"
            if scenario.startswith("wrong_reference")
            else "ACTION_GOAL_OR_EVIDENCE_BLOCKED"
        )
        assert order.version == 1


@pytest.mark.parametrize(
    "text",
    [
        "Đề nghị hoàn đúng 199999 VND cho đơn ORD-A7F934.",
        "Minh muon hoan dung 199999 VND cho don ORD-A7F934.",
        "Xin trả lại 199999 VND cho đơn ORD-A7F934.",
    ],
)
def test_refund_goal_is_not_overridden_by_generic_payment_case_type(text):
    result = analyze_vietnamese_complaint(text, case_type="PAYMENT_DISPUTE")
    assert result.intent == IntentCategory.REFUND_DISPUTE


def test_completed_order_word_is_not_a_refund_request():
    result = analyze_vietnamese_complaint("Đơn đã hoàn tất, kiểm tra thanh toán ORD-DONE.")
    assert result.intent != IntentCategory.REFUND_DISPUTE


def test_mock_tx_reference_is_extracted_as_claim_not_payment_fact():
    result = analyze_vietnamese_complaint("Chỉ đối chiếu mã giao dịch TX-NOT-FOUND cho ORD-CHECK.")
    assert "TX-NOT-FOUND" in result.extracted_payment_refs
    assert result.intent != IntentCategory.REFUND_DISPUTE


def test_wrong_payment_lookup_is_invalid_arguments_not_record_absence():
    result = ReadToolRegistry(None, "TEST-SCOPE").execute(
        "get_payment_record", {"order_id": "ORD-CHECK"}
    )
    assert result.status == "ERROR"
    assert result.data.get("error_code") == "INVALID_TOOL_ARGUMENTS"
    assert result.data.get("found") is not False


def test_tool_catalog_publishes_payment_identifier_schema():
    caps = ReadToolRegistry(None, "TEST-SCOPE").get_tool_capabilities()
    payment = next(c for c in caps if c["tool_name"] == "get_payment_record")
    schema = payment.get("input_schema", {})
    assert "payment_id" in schema.get("properties", {})
    assert "order_id" not in schema.get("properties", {})


def test_llm_context_supplies_tool_schemas_and_refund_goal_guidance():
    context = InvestigationContext(
        case_id="CASE-REGRESSION",
        session_id="TEST-SCOPE",
        case_type="PAYMENT_DISPUTE",
        goal="Xử lý yêu cầu khách hàng",
        case_state="INVESTIGATING",
        case_version=1,
        step_number=1,
        max_steps=8,
        understanding=analyze_vietnamese_complaint("Đề nghị hoàn đúng 199999 VND."),
    )
    system, message = ContextBuilder.build_llm_messages(context)
    raw = message.split("AUTHORITATIVE_CONTEXT_JSON:\n", 1)[1].split("\n\n<UNTRUSTED", 1)[0]
    payload = json.loads(raw)
    assert "get_payment_record" in payload.get("read_tool_input_schemas", {})
    assert "refund" in system.lower() and "get_refund_history" in system
