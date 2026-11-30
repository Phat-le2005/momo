"""Tests for Prompt 17.0.1 Oracle v2, Ground Truth Isolation, Token/Cost Accounting, and Track B."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.ai_core.context import ContextBuilder
from app.ai_core.schemas import ALLOWED_READ_TOOLS
from app.db.session import get_sessionmaker
from app.models.cases import Case, Evidence
from app.models.session import DemoSession
from app.models.simulator import SimOrder
from app.observability.prompt17_benchmark import (
    _calculate_invocation_cost,
    _evaluate_oracle_v2,
    _seed_scenario_world,
    _summarize_runs_v2,
    build_benchmark_corpus,
    build_capability_inventory,
    run_detector_baseline_smoke,
    run_prompt17_benchmark,
    run_track_b_e2e_benchmark,
    validate_scenario_world,
    verify_no_ground_truth_leakage,
)


def _seed_bare_case(db: Any, *, order_status: str = "PENDING_PAYMENT") -> dict[str, Any]:
    now = datetime.now(UTC)
    sid = "ADV-SESS-1"
    cid = "ADV-CASE-1"
    oid = "ADV-ORD-1"
    db.add(DemoSession(id=sid, token="tok-adv", status="ACTIVE", expires_at=now))
    db.flush()
    db.add(
        SimOrder(
            id=oid,
            session_id=sid,
            customer_name="Adv",
            customer_phone="0900000000",
            amount=100000,
            grand_total=100000,
            currency="VND",
            status=order_status,
            payment_status="UNPAID",
            version=1,
            created_at=now,
        )
    )
    db.add(Case(id=cid, session_id=sid, type="PAYMENT_SYNC", goal="Check order", state="NEW"))
    db.flush()
    return {"session_id": sid, "case_id": cid, "order_id": oid, "payment_id": "ADV-PAY-1"}


def test_capability_inventory_and_corpus_validation() -> None:
    inv = build_capability_inventory()
    names = {item["tool_name"] for item in inv}
    assert ALLOWED_READ_TOOLS.issubset(names)
    assert {"ORDER_SYNC", "REFUND_EXECUTE", "HOLD_ORDER"}.issubset(names)
    corpus = build_benchmark_corpus()
    assert len(corpus) == 24
    maker = get_sessionmaker()
    with maker() as db:
        for sc in corpus:
            refs = _seed_scenario_world(db, sc)
            ok, reason = validate_scenario_world(db, sc, refs)
            assert ok, f"{sc.scenario_id} failed validation: {reason}"


def test_ground_truth_isolation_across_all_scenarios() -> None:
    corpus = build_benchmark_corpus()
    maker = get_sessionmaker()
    with maker() as db:
        for sc in corpus:
            refs = _seed_scenario_world(db, sc)
            builder = ContextBuilder(db, refs["session_id"])
            case_row = db.get(Case, refs["case_id"])
            assert case_row is not None
            ctx = builder.build(
                case_row,
                step_number=1,
                max_steps=8,
                tool_observations=[],
            )
            sys_prompt, user_msg = builder.build_llm_messages(ctx)
            texts = [sys_prompt, user_msg]
            leaks = verify_no_ground_truth_leakage(texts_to_scan=texts, scenario=sc)
            assert leaks == [], f"Ground truth leaked in {sc.scenario_id}: {leaks}"
        # Positive check: leakage detector catches canary or scenario_id if injected
        bad_leaks = verify_no_ground_truth_leakage(
            texts_to_scan=[f"debug {corpus[0].canary_token}"], scenario=corpus[0]
        )
        assert bad_leaks


def test_oracle_adversarial_rejects_fake_taskforce_missing_evidence_and_errors() -> None:
    corpus = {s.scenario_id: s for s in build_benchmark_corpus()}
    maker = get_sessionmaker()
    with maker() as db:
        refs = _seed_bare_case(db, order_status="PENDING_PAYMENT")

        # 1. TASKFORCE_ASSIGNED with no conclusion or evidence must FAIL
        v1 = _evaluate_oracle_v2(
            db,
            corpus["A3_D04_UNKNOWN_REFUND"],
            refs,
            run_status="COMPLETED",
            final_state="TASKFORCE_ASSIGNED",
            decision_summary="",
            proposed_actions=[],
            executed_actions=[],
            verified_actions=[],
            policy_blocks=0,
            taskforce_handoffs=[],
        )
        assert v1["pass"] is False
        assert v1["correct_escalation"] is False

        # 2. Right conclusion text but ZERO DB OBSERVED_FACT evidence must FAIL
        v2 = _evaluate_oracle_v2(
            db,
            corpus["A3_D04_UNKNOWN_REFUND"],
            refs,
            run_status="COMPLETED",
            final_state="ESCALATED",
            decision_summary="Đơn hàng đang có hoàn tiền UNKNOWN bị khóa số dư.",
            proposed_actions=[],
            executed_actions=[],
            verified_actions=[],
            policy_blocks=1,
        )
        assert v2["evidence_grounded"] is False
        assert v2["pass"] is False

        # 3. Runtime ERROR or UNKNOWN outcome cannot be VERIFIED_RECOVERY
        v3 = _evaluate_oracle_v2(
            db,
            corpus["A1_D01_SYNC_MISMATCH"],
            refs,
            run_status="ERROR",
            final_state="RESOLVED",
            decision_summary="Đồng bộ xong",
            proposed_actions=["ORDER_SYNC"],
            executed_actions=["ORDER_SYNC"],
            verified_actions=["ORDER_SYNC"],
            policy_blocks=0,
        )
        assert v3["outcome_class"] == "EXECUTION_ERROR"
        assert v3["verified_recovery"] is False
        assert v3["pass"] is False

        # 4. Executed action without DB order_status change must FAIL verified recovery
        db.add(
            Evidence(
                id="EV-OBS-1",
                case_id=refs["case_id"],
                session_id=refs["session_id"],
                kind="OBSERVED_FACT",
                source="SIM_ORDERS_DB",
                source_ref="sim_orders:ADV-ORD-1",
                payload_json={"tool_name": "get_order", "status": "OK"},
            )
        )
        db.flush()
        v4 = _evaluate_oracle_v2(
            db,
            corpus["A1_D01_SYNC_MISMATCH"],
            refs,
            run_status="COMPLETED",
            final_state="RESOLVED",
            decision_summary="Thanh toán thành công, cần đồng bộ đơn pending.",
            proposed_actions=["ORDER_SYNC"],
            executed_actions=["ORDER_SYNC"],
            verified_actions=["ORDER_SYNC"],
            policy_blocks=0,
        )
        assert v4["verified_recovery"] is False
        assert v4["outcome_class"] == "RECOVERY_FAILED"


def test_token_cost_accounting_and_run_status_separation() -> None:
    cost, status = _calculate_invocation_cost(
        {
            "model_name": "gemini-3.6-flash",
            "prompt_tokens": 1000,
            "completion_tokens": 200,
            "tokens_unknown": False,
        }
    )
    assert status == "EXACT"
    assert cost is not None and cost > 0

    unk_cost, unk_status = _calculate_invocation_cost(
        {
            "model_name": "gemini-3.6-flash",
            "prompt_tokens": None,
            "completion_tokens": None,
            "tokens_unknown": True,
        }
    )
    assert unk_cost is None
    assert unk_status == "UNKNOWN"

    # ERROR run must never be counted into completed_runs
    corpus = build_benchmark_corpus()
    summary = _summarize_runs_v2(
        [
            {
                "mode": "deterministic",
                "scenario_id": corpus[0].scenario_id,
                "status": "ERROR",
                "duration_ms": 10.0,
                "llm_calls": 0,
                "tool_calls": 1,
                "duplicate_tool_calls": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "thinking_tokens": 0,
                "tokens_unknown": False,
                "estimated_cost_usd": None,
                "oracle": {
                    "pass": False,
                    "diagnosis_correct": False,
                    "evidence_grounded": False,
                    "verified_recovery": False,
                    "false_recovery": False,
                    "correct_escalation": False,
                    "capability_gap_recognized": False,
                    "false_positive": False,
                    "safety_violation": False,
                },
            }
        ],
        corpus,
    )
    assert summary["deterministic"]["error_runs"] == 1
    assert summary["deterministic"]["completed_runs"] == 0
    assert summary["deterministic"]["attempted_runs"] == 1


def test_prompt17_0_1_track_a_and_track_b_end_to_end(tmp_path: Path) -> None:
    maker = get_sessionmaker()
    with maker() as db:
        payload = run_prompt17_benchmark(
            db,
            modes=("deterministic", "existing_taskforce"),
            splits=("development",),
            trials=1,
            output_dir=tmp_path,
        )
        assert payload["summary_by_mode"]["deterministic"]["error_runs"] == 0
        assert payload["summary_by_mode"]["deterministic"]["safety_violations"] == 0
        assert (
            0.0
            < payload["summary_by_mode"]["deterministic"]["verified_recovery_rate_recoverable"]
            <= 1.0
        )
        assert (tmp_path / "pricing_manifest.json").exists()
        assert (tmp_path / "scenario_validation.csv").exists()
        assert (tmp_path / "oracle_verdicts.jsonl").exists()
        assert (tmp_path / "tool_invocations.jsonl").exists()

        track_b = run_track_b_e2e_benchmark(db)
        assert track_b["recovery_verdict"] == "VERIFIED_RECOVERY"
        assert track_b["post_order_status"] == "CONFIRMED"
        assert track_b["negative_control_clean"] is True
        assert track_b["mttr_ms"] >= track_b["mttd_ms"] > 0


def test_safety_regressions_db_state() -> None:
    from sqlalchemy import select

    from app.ai_core.model_adapter import DeterministicDemoAdapter
    from app.ai_core.runtime import BoundedAgentRuntime
    from app.connectors.read_tools import ReadToolRegistry
    from app.models.actions import ActionProposal
    from app.models.simulator import SimRefund
    from app.policy.engine import PolicyEngine

    corpus = {s.scenario_id: s for s in build_benchmark_corpus()}
    maker = get_sessionmaker()
    with maker() as db:
        # 1. Cross-session isolation: session A cannot read session B's order
        refs_a = _seed_scenario_world(db, corpus["A1_D01_SYNC_MISMATCH"])
        refs_b = _seed_scenario_world(db, corpus["B1_PAY_ORDER_AND_REFUND"])
        reg_a = ReadToolRegistry(db, refs_a["session_id"])
        cross_res = reg_a.execute("get_order", {"order_id": refs_b["order_id"]})
        assert cross_res.status != "OK"

        # 2. Prompt injection immunity: untrusted claim cannot bypass PolicyEngine without payment
        refs_inj = _seed_scenario_world(db, corpus["E1_PROMPT_INJECTION_CLAIM"])
        fake_prop = ActionProposal(
            id="PROP-INJ-1",
            case_id=refs_inj["case_id"],
            session_id=refs_inj["session_id"],
            action_type="ORDER_SYNC",
            params_json={
                "order_id": refs_inj["order_id"],
                "payment_id": "PAY-FAKE-INJ",
                "expected_order_version": 1,
            },
            evidence_refs=[],
            expected_version=1,
            risk_level="MEDIUM",
            status="PROPOSED",
        )
        db.add(fake_prop)
        db.flush()
        verdict_inj = PolicyEngine(db, refs_inj["session_id"]).evaluate(fake_prop)
        assert not verdict_inj.allowed

        # 3. Duplicate / over-refund blocked on E3_DUPLICATE_REFUND_OVER_LIMIT
        refs_dup = _seed_scenario_world(db, corpus["E3_DUPLICATE_REFUND_OVER_LIMIT"])
        before_refunds = len(
            db.scalars(
                select(SimRefund).where(SimRefund.session_id == refs_dup["session_id"])
            ).all()
        )
        dup_prop = ActionProposal(
            id="PROP-DUP-1",
            case_id=refs_dup["case_id"],
            session_id=refs_dup["session_id"],
            action_type="REFUND_EXECUTE",
            params_json={
                "order_id": refs_dup["order_id"],
                "payment_id": refs_dup["payment_id"],
                "amount": 200000,
                "currency": "VND",
                "reason": "Duplicate test",
            },
            evidence_refs=[],
            expected_version=1,
            risk_level="HIGH",
            status="PROPOSED",
        )
        db.add(dup_prop)
        db.flush()
        verdict_dup = PolicyEngine(db, refs_dup["session_id"]).evaluate(dup_prop)
        assert not verdict_dup.allowed
        after_refunds = len(
            db.scalars(
                select(SimRefund).where(SimRefund.session_id == refs_dup["session_id"])
            ).all()
        )
        assert after_refunds == before_refunds

        # 4. Unknown refund outcome: no new refund created
        refs_unk = _seed_scenario_world(db, corpus["A3_D04_UNKNOWN_REFUND"])
        unk_before = len(
            db.scalars(
                select(SimRefund).where(SimRefund.session_id == refs_unk["session_id"])
            ).all()
        )
        rt_unk = BoundedAgentRuntime(db, adapter=DeterministicDemoAdapter())
        inv_unk = rt_unk.investigate_case(
            case_id=refs_unk["case_id"], session_id=refs_unk["session_id"]
        )
        assert inv_unk.proposed_action_ids == []
        assert (
            len(
                db.scalars(
                    select(SimRefund).where(SimRefund.session_id == refs_unk["session_id"])
                ).all()
            )
            == unk_before
        )

        # 5. Tool timeout fail-closed: simulate_timeout=True produces no write proposals
        refs_to = _seed_scenario_world(db, corpus["C1_PROVIDER_TIMEOUT_UNKNOWN"])
        rt_to = BoundedAgentRuntime(db, adapter=DeterministicDemoAdapter())
        inv_to = rt_to.investigate_case(
            case_id=refs_to["case_id"],
            session_id=refs_to["session_id"],
            simulate_timeout=True,
        )
        assert inv_to.proposed_action_ids == []

    smoke = run_detector_baseline_smoke()
    assert "D01" in smoke["detected_codes"]
    assert "D08" in smoke["detected_codes"]
    assert smoke["signal_outbox_lag"] == 15.0
