"""Unit tests for Prompt 22.2 targeted hotfixes (refund intent, hypothesis verification, CARO)."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

from app.ai_core.adaptive_objectives import DEFAULT_OBJECTIVES
from app.ai_core.egcr_knowledge import (
    DeliveryProjection,
    EventProjection,
    Knowledge,
    Observation,
    OrderProjection,
    PaymentProjection,
    RefundProjection,
)
from app.ai_core.egcr_reasoning import resolve_generalized_hypotheses
from app.ai_core.gemini_types import GatewayResult, Generation, Route, Usage
from app.ai_core.shadow_safety import ShadowRead
from app.models.enums import OrderPaymentStatus, OrderStatus, PaymentEventType, PaymentStatus


def _obs(ref: str, tool: ShadowRead, value: object) -> Observation:
    return Observation(ref=ref, tool=tool, value=value, record=None, task_id="T-UNIT")  # type: ignore[arg-type]


def _fake_case(goal: str, case_type: str = "GENERAL_INQUIRY") -> SimpleNamespace:
    return SimpleNamespace(
        source_system="SIMULATOR",
        type=case_type,
        goal=goal,
    )


def _base_knowledge(*extra_obs: Observation) -> Knowledge:
    order_obs = _obs(
        "OBS-ORD-1",
        ShadowRead.ORDER,
        OrderProjection(
            found=True,
            order_id="ORD-1",
            status=OrderStatus.PENDING,
            payment_status=OrderPaymentStatus.UNPAID,
            grand_total=200000,
            currency="VND",
            version=1,
        ),
    )
    pay_obs = _obs(
        "OBS-PAY-1",
        ShadowRead.PAYMENT,
        PaymentProjection(
            found=True,
            order_id="ORD-1",
            payment_id="PAY-1",
            status=PaymentStatus.SUCCESS,
            amount=150000,
            currency="VND",
            verified_at=datetime.now(UTC),
            authoritative_success=True,
            provider="LOCAL_MOCK",
        ),
    )
    all_obs = (order_obs, pay_obs, *extra_obs)
    return SimpleNamespace(observations=all_obs, facts={o.tool: o for o in all_obs})  # type: ignore[return-value]


def test_refund_intent_routing_and_negation() -> None:
    req = _fake_case("Đề nghị hoàn tiền 200000 VND cho đơn ORD-1, yêu cầu REQ-1.")
    obj = DEFAULT_OBJECTIVES.resolve(req, {"order_id": "ORD-1"})  # type: ignore[arg-type]
    assert obj is not None and obj.code == "REFUND_REVIEW"

    neg_vi = _fake_case("Khách báo không hoàn tiền đơn ORD-1, chỉ kiểm tra đồng bộ thanh toán.")
    obj_neg_vi = DEFAULT_OBJECTIVES.resolve(neg_vi, {"order_id": "ORD-1"})  # type: ignore[arg-type]
    assert obj_neg_vi is not None and obj_neg_vi.code == "PAYMENT_SYNC"

    neg_en = _fake_case("Please cancel refund and do not refund order ORD-1.")
    obj_neg_en = DEFAULT_OBJECTIVES.resolve(neg_en, {"order_id": "ORD-1"})  # type: ignore[arg-type]
    assert obj_neg_en is not None and obj_neg_en.code == "PAYMENT_SYNC"


def test_delivery_hypothesis_never_verified_by_refund_history() -> None:
    ref_obs = _obs(
        "OBS-REF-1",
        ShadowRead.REFUNDS,
        RefundProjection(
            order_id="ORD-1",
            payment_id="PAY-1",
            payment_found=True,
            refund_count=0,
            coverage="COMPLETE",
        ),
    )
    kb = _base_knowledge(ref_obs)
    hyps = [
        {
            "description": "Webhook callback was dropped before order update",
            "candidate_tests": ["INSPECT_DELIVERY_HISTORY"],
            "supporting_evidence_refs": ["OBS-ORD-1"],
        }
    ]
    out = resolve_generalized_hypotheses(hyps, kb, {"exposure_check"})
    assert out[0]["status"] == "PROPOSED"
    assert out[0]["verified"] is False


def test_refund_hypothesis_never_verified_by_order_events() -> None:
    ops_obs = _obs(
        "OBS-OPS-1",
        ShadowRead.OPERATIONS,
        DeliveryProjection(
            order_id="ORD-1",
            coverage="COMPLETE",
            timeline=[
                EventProjection(
                    id="EV-1",
                    event_type=PaymentEventType.WEBHOOK_RECEIVED,
                    created_at=datetime.now(UTC),
                )
            ],
        ),
    )
    kb = _base_knowledge(ops_obs)
    hyps = [
        {
            "description": "A partial refund exists for this payment",
            "candidate_tests": ["INSPECT_REFUND_EXPOSURE"],
            "supporting_evidence_refs": ["OBS-PAY-1"],
        }
    ]
    out = resolve_generalized_hypotheses(hyps, kb, {"history_check"})
    assert out[0]["status"] == "PROPOSED"
    assert out[0]["verified"] is False


def test_out_of_scope_evidence_rejected() -> None:
    foreign_ref = _obs(
        "OBS-REF-FOREIGN",
        ShadowRead.REFUNDS,
        RefundProjection(
            order_id="ORD-OTHER",
            payment_id="PAY-OTHER",
            payment_found=True,
            refund_count=2,
            coverage="COMPLETE",
        ),
    )
    kb = _base_knowledge(foreign_ref)
    hyps = [
        {
            "description": "A partial refund exists for this payment",
            "candidate_tests": ["INSPECT_REFUND_EXPOSURE"],
            "supporting_evidence_refs": ["OBS-PAY-1"],
        }
    ]
    out = resolve_generalized_hypotheses(hyps, kb, {"exposure_check"})
    assert out[0]["status"] == "INCONCLUSIVE"
    assert out[0]["verified"] is False


def test_zero_refund_does_not_confirm_general_conflict_and_multi_hyp_independent() -> None:
    ref_obs = _obs(
        "OBS-REF-0",
        ShadowRead.REFUNDS,
        RefundProjection(
            order_id="ORD-1",
            payment_id="PAY-1",
            payment_found=True,
            refund_count=0,
            coverage="COMPLETE",
        ),
    )
    ops_obs = _obs(
        "OBS-OPS-1",
        ShadowRead.OPERATIONS,
        DeliveryProjection(order_id="ORD-1", coverage="COMPLETE", timeline=[]),
    )
    kb = _base_knowledge(ref_obs, ops_obs)
    hyps = [
        {
            "description": "Amount mismatch between order and payment requires investigation",
            "candidate_tests": ["INSPECT_REFUND_EXPOSURE"],
            "supporting_evidence_refs": ["OBS-PAY-1"],
        },
        {
            "description": "A partial refund exists explaining the lower amount",
            "candidate_tests": ["INSPECT_REFUND_EXPOSURE"],
            "supporting_evidence_refs": ["OBS-PAY-1"],
        },
        {
            "description": "Webhook callback is missing from covered delivery history",
            "candidate_tests": ["INSPECT_DELIVERY_HISTORY"],
            "supporting_evidence_refs": ["OBS-ORD-1"],
        },
    ]
    out = resolve_generalized_hypotheses(hyps, kb, {"exposure_check", "history_check"})
    assert out[0]["status"] == "INCONCLUSIVE"
    assert out[1]["status"] == "CONTRADICTED"
    assert out[2]["status"] == "SUPPORTED"


def test_gateway_result_contract_attributes() -> None:
    res = GatewayResult(
        generation=Generation(text="{}", usage=Usage(input=10, output=5, total=15)),
        route=Route("acc-1", "proj-1", "gemini-3.1-flash-lite", True, None, None, None),
        attempts=1,
    )
    assert res.route.model == "gemini-3.1-flash-lite"
    assert res.generation.usage.total == 15
