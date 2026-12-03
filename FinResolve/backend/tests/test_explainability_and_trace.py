from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

from app.agent_console import Run, SourceEvent, _trace_completeness_for
from app.api.v1.case_workflow import _synthesize_explanation
from app.observability.explanation_benchmark import evaluate_explanation_quality


def test_synthesize_explanation_uses_generalized_hypotheses_and_multi_audience_views() -> None:
    now = datetime.now(UTC)
    case = SimpleNamespace(id="CASE-EXP-1", goal="Đối soát đơn hàng nghi ngờ hoàn tiền lặp")
    adaptive_event = SourceEvent(
        key="EVT-ADAPT-1",
        kind="ADAPTIVE_INVESTIGATION_FINISHED",
        at=now,
        title="Adaptive investigation finished",
        detail="Hoàn tất điều tra",
        payload={
            "stop_reason": "COMMERCE_RECOVERY_READY",
            "reasoning_lifecycle": "REASONING_EFFECT_VERIFIED",
            "replanning_rounds": 2,
            "missing_facts": ["delivery_callback_logs"],
            "generalized_hypotheses": [
                {
                    "code": "H_SYNC_LAG",
                    "description": "Thanh toán đã thành công nhưng đơn chưa đồng bộ PAID",
                    "status": "SUPPORTED",
                    "supporting_evidence_refs": ["EV-PAY-1", "EV-ORD-1"],
                    "contradicting_evidence_refs": [],
                    "missing_facts": [],
                },
                {
                    "code": "H_DUP_REFUND",
                    "description": "Phát sinh hoàn tiền lặp trên cổng thanh toán",
                    "status": "CONTRADICTED",
                    "supporting_evidence_refs": [],
                    "contradicting_evidence_refs": ["EV-REF-0"],
                    "missing_facts": [],
                },
            ],
        },
    )
    aggregate = Run(id="RUN-1", events=[adaptive_event])
    evidence = [
        {
            "id": "EV-PAY-1",
            "kind": "OBSERVED_FACT",
            "source": "MOCK_PAYMENT",
            "source_ref": "PAY-1",
        },
        {"id": "EV-ORD-1", "kind": "OBSERVED_FACT", "source": "MOCK_ORDER", "source_ref": "ORD-1"},
        {"id": "EV-REF-0", "kind": "OBSERVED_FACT", "source": "MOCK_REFUND", "source_ref": "REF-0"},
    ]
    proposals = [
        {
            "id": "PROP-1",
            "action_type": "SYNC_ORDER_PAYMENT_STATUS",
            "status": "PROPOSED",
            "contract": "v1",
        }
    ]
    verifications = [
        {"id": "VER-1", "verdict": "VERIFIED", "postconditions": {"order_status": "PAID"}}
    ]

    explanation = _synthesize_explanation(
        case=case,
        order_id="ORD-1",
        amount=250000,
        outcome="VERIFIED",
        base_label="FinResolve đã đồng bộ đơn sang PAID.",
        model_mode="GEMINI_LIVE",
        aggregate=aggregate,
        detail_evidence=evidence,
        detail_proposals=proposals,
        detail_approvals=[{"id": "APP-1"}],
        detail_executions=[{"id": "EXE-1"}],
        detail_verifications=verifications,
        unknowns=[],
    )

    assert len(explanation["accepted_hypotheses"]) == 1
    assert len(explanation["rejected_hypotheses"]) == 1
    assert explanation["replanning_rounds"] == 2
    assert "EV-PAY-1" in explanation["accepted_hypotheses"][0]["rationale_vi"]
    assert "EV-REF-0" in explanation["rejected_hypotheses"][0]["rationale_vi"]
    assert explanation["action_rationale"]["selected_action"] == "SYNC_ORDER_PAYMENT_STATUS"
    assert len(explanation["evidence_links"]) == 3
    assert set(explanation["audience_views"].keys()) == {
        "customer_vi",
        "merchant_vi",
        "engineer_vi",
    }

    score = evaluate_explanation_quality(
        explanation,
        expected_hypotheses_count=2,
        expected_action="SYNC_ORDER_PAYMENT_STATUS",
        expected_stop_reason="COMMERCE_RECOVERY_READY",
    )
    assert score.verdict == "PASS"
    assert score.overall_score == 1.0
    assert score.findings == []


def test_explanation_benchmark_flags_incomplete_explanation() -> None:
    score = evaluate_explanation_quality(
        {"summary_vi": "Chỉ có nhãn trạng thái"},
        expected_hypotheses_count=2,
        expected_action="SYNC_ORDER_PAYMENT_STATUS",
        expected_stop_reason="VERIFIED",
    )
    assert score.verdict == "FAIL"
    assert score.overall_score < 0.6
    assert len(score.findings) >= 3


def test_trace_completeness_distinguishes_complete_vs_partial_runs() -> None:
    now = datetime.now(UTC)
    running = Run(
        id="RUN-PARTIAL",
        events=[
            SourceEvent(
                key="E1",
                kind="INVESTIGATION_STARTED",
                at=now,
                title="Started",
                detail="Started",
                payload={},
            )
        ],
    )
    completed = Run(
        id="RUN-COMPLETE",
        events=[
            SourceEvent(
                key="E1",
                kind="INVESTIGATION_STARTED",
                at=now,
                title="Started",
                detail="Started",
                payload={},
            ),
            SourceEvent(
                key="E2",
                kind="INVESTIGATION_COMPLETED",
                at=now,
                title="Done",
                detail="Done",
                payload={},
            ),
        ],
    )
    assert _trace_completeness_for(running) == "PARTIAL"
    assert _trace_completeness_for(completed) == "COMPLETE"
