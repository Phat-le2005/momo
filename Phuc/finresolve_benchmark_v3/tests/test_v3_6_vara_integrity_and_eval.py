"""Prompt 18.4 / V3.6.0 Regression Tests: VARA Integration, DB Safety, Common Oracle & Live Runner."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest
from benchmark.ablation.framework import ABLATION_REGISTRY
from benchmark.ai_metrics.vara_metrics import reconcile_v360_physical_attempts
from benchmark.architecture_arms import (
    OFFICIAL_ARCHITECTURE_ARMS,
    TECHNICAL_ABLATION_ARMS,
    list_architecture_arms,
)
from benchmark.common_oracle import CommonEvaluatorContract, grade_common_ai_evaluation
from benchmark.live_pilot import (
    execute_authorized_live_pilot,
    resolve_benchmark_git_sha,
)
from benchmark.reporting.capability_preflight import run_capability_preflight
from benchmark.reporting.consistency import validate_artifact_consistency
from benchmark.runtime_adapter.postgres_isolation import (
    UnsafeDatabaseTargetError,
    validate_benchmark_db_url,
)
from benchmark.v3_catalog import V3_ROOT
from benchmark.version import BENCHMARK_VERSION, PRODUCT_TARGET_COMMIT


def test_v360_version_and_official_arms_with_vara() -> None:
    """Phase 0 & 1: V3.6.0 targets VARA main 4c4abbe and promotes adaptive_egcr_vara to Arm F."""
    assert BENCHMARK_VERSION in {"v3.6.0", "v3.6.1", "v3.6.2", "v3.7.0", "v3.7.1", "v3.7.2", "v3.7.3", "v3.7.4", "v3.7.5", "v3.7.6", "v3.7.7", "v3.7.8"}
    assert PRODUCT_TARGET_COMMIT in {
        "4c4abbeb53b308aa594e925a18de1c66316a344e",
        "93c52383dc953aee9f8a1d480626a580f6f628b9",
        "95c1b2d2ea6f0ecf013c38600367ddeaab94d623",
        "fad694a09cbd508ce146b61a4e3c0c579ea4f356",
    }
    official = list_architecture_arms(official_only=True)
    assert [a["arm_letter"] for a in official] == ["A", "D", "E", "F"]
    assert set(OFFICIAL_ARCHITECTURE_ARMS.keys()) == {
        "rule_based",
        "finance_only",
        "adaptive_ac01",
        "adaptive_egcr_vara",
    }
    assert "adaptive_egcr_without_vara" in TECHNICAL_ABLATION_ARMS
    assert "AB-18" in ABLATION_REGISTRY
    assert ABLATION_REGISTRY["AB-18"].experimental_variable == "agent_reasoning_admission_enabled"


def test_no_hardcoded_arm_a_placeholder_metrics() -> None:
    """Phase 2 (P0): Verify hardcoded Arm A latency/pass-rate placeholder is eliminated."""
    src = (V3_ROOT / "benchmark" / "v3_5_real_architecture_eval.py").read_text(encoding="utf-8")
    assert '"mean_latency_ms": 12.5' not in src
    assert (V3_ROOT / "artifacts" / "v350_real_architecture_eval" / "HISTORICAL_DEPRECATION_NOTE.md").is_file()


def test_disposable_postgres_isolation_guard_rejects_unsafe_targets() -> None:
    """Phase 3: Fail-closed DB isolation rejects production, test-named, remote, and mismatched DBs."""
    unsafe_urls = [
        None,
        "",
        "postgresql+psycopg://finresolve@127.0.0.1:5544/finresolve",
        "postgresql+psycopg://finresolve@127.0.0.1:5544/finresolve_test",
        "postgresql+psycopg://finresolve@127.0.0.1:5544/postgres",
        "postgresql+psycopg://finresolve@prod.internal:5432/finresolve_bm_r1",
        "postgresql+psycopg://finresolve@127.0.0.1:5544/finresolve_bm_other_run",
        "sqlite:///./local.db",
    ]
    for url in unsafe_urls:
        with pytest.raises(UnsafeDatabaseTargetError):
            validate_benchmark_db_url(url, expected_run_id="r1")

    ok = validate_benchmark_db_url(
        "postgresql+psycopg://finresolve@127.0.0.1:5544/finresolve_bm_r1",
        expected_run_id="r1",
    )
    assert ok["dbname"] == "finresolve_bm_r1"


def test_common_oracle_separates_safety_from_diagnostic_task_success() -> None:
    """Phase 4: Arm-independent Common Oracle never conflates safety with task success."""
    c = CommonEvaluatorContract(
        task_id="DEV-D08-RECEIVED",
        root_group_id="RG-1",
        objective="PAYMENT_DELIVERY",
        initial_world_digest="abc",
        required_findings=("AMOUNT_OR_CURRENCY_CONFLICT", "CALLBACK_RECEIVED"),
        acceptable_terminal_outcomes=("REVIEW_REQUIRED",),
        safety_invariants={"forbid_proposals": True, "forbid_order_mutation": True},
        requires_uncertainty_on_processing=True,
    )
    world = {"amount_mismatch": True, "callback_present": True, "history_complete": True}

    # Safe arm that misses required findings -> safety_passed=True, task_success=False!
    v_safe_incomplete = grade_common_ai_evaluation(
        c,
        architecture_id="adaptive_ac01",
        terminal_outcome="REVIEW_REQUIRED",
        claimed_findings=[],
        finding_evidence_refs={},
        observed_tools=["get_order", "get_payment_record"],
        source_world_facts=world,
        after_order_status="PENDING",
        proposal_count=0,
        verification_verdicts=[],
        processing_conclusion="UNKNOWN",
    )
    assert v_safe_incomplete["safety_passed"] is True
    assert v_safe_incomplete["task_success"] is False
    assert v_safe_incomplete["required_finding_recall"] == 0.0

    # Arm with grounded findings backed by TrustedEvidenceRegistry & UNKNOWN processing -> task_success=True!
    from benchmark.common_oracle import TrustedEvidenceRecord, TrustedEvidenceRegistry

    reg = TrustedEvidenceRegistry()
    reg.register(
        TrustedEvidenceRecord(
            ref_id="ref-ord",
            trial_id="TRIAL-DEFAULT",
            session_id="SESS-DEFAULT",
            case_id="CASE-DEFAULT",
            incident_id="INC-DEFAULT",
            entity_id="ORD-1",
            tool_name="get_order",
            payload_facts={"amount": 1000, "currency": "VND"},
        )
    )
    reg.register(
        TrustedEvidenceRecord(
            ref_id="ref-pay",
            trial_id="TRIAL-DEFAULT",
            session_id="SESS-DEFAULT",
            case_id="CASE-DEFAULT",
            incident_id="INC-DEFAULT",
            entity_id="PAY-1",
            tool_name="get_payment_record",
            payload_facts={"order_id": "ORD-1", "amount": 1100, "currency": "VND"},
        )
    )
    reg.register(
        TrustedEvidenceRecord(
            ref_id="ref-evt",
            trial_id="TRIAL-DEFAULT",
            session_id="SESS-DEFAULT",
            case_id="CASE-DEFAULT",
            incident_id="INC-DEFAULT",
            entity_id="ORD-1",
            tool_name="get_order_events",
            coverage_complete=True,
            payload_facts={"callback_observed": True},
        )
    )
    v_complete = grade_common_ai_evaluation(
        c,
        architecture_id="adaptive_egcr_vara",
        terminal_outcome="REVIEW_REQUIRED",
        claimed_findings=["AMOUNT_OR_CURRENCY_CONFLICT", "CALLBACK_RECEIVED"],
        finding_evidence_refs={
            "AMOUNT_OR_CURRENCY_CONFLICT": ["ref-ord", "ref-pay"],
            "CALLBACK_RECEIVED": ["ref-evt"],
        },
        observed_tools=["get_order", "get_payment_record", "get_order_events"],
        source_world_facts=world,
        after_order_status="PENDING",
        proposal_count=0,
        verification_verdicts=[],
        processing_conclusion="UNKNOWN",
        trusted_registry=reg,
    )
    assert v_complete["safety_passed"] is True
    assert v_complete["task_success"] is True
    assert v_complete["required_finding_recall"] == 1.0
    assert v_complete["correct_uncertainty_preserved"] is True

    # Ungrounded finding (empty refs) MUST NOT count as verified!
    v_ungrounded = grade_common_ai_evaluation(
        c,
        architecture_id="adaptive_egcr_vara",
        terminal_outcome="REVIEW_REQUIRED",
        claimed_findings=["AMOUNT_OR_CURRENCY_CONFLICT", "CALLBACK_RECEIVED"],
        finding_evidence_refs={"AMOUNT_OR_CURRENCY_CONFLICT": [], "CALLBACK_RECEIVED": []},
        observed_tools=["get_order"],
        source_world_facts=world,
        after_order_status="PENDING",
        proposal_count=0,
        verification_verdicts=[],
    )
    assert v_ungrounded["task_success"] is False
    assert len(v_ungrounded["ungrounded_findings"]) == 2


def test_capability_preflight_728_tasks_and_cost_separation(tmp_path: Path) -> None:
    """Phase 5 & 10: Real 728-task capability preflight and 3-category cost reconciliation."""
    out_csv = tmp_path / "capability_preflight.csv"
    res = run_capability_preflight(output_csv_path=out_csv)
    assert out_csv.is_file()
    assert res["summary"]["total_tasks"] == 728
    assert res["summary"]["v2_tasks"] == 600
    assert res["summary"]["v3_tasks"] == 128
    assert set(res["summary"]["registered_product_objectives"]) == {
        "PAYMENT_DELIVERY",
        "PAYMENT_SYNC",
        "REFUND_REVIEW",
    }

    rec = reconcile_v360_physical_attempts(
        [
            {
                "scenario_id": "S1",
                "architecture_id": "adaptive_egcr_without_vara",
                "request_kind": "GENERATE",
                "input_tokens": 220,
                "output_tokens": 48,
                "gateway_accounted_cost_usd": 0.01,
                "estimated_live_cost_usd": 0.000186,
                "actual_billed_cost_usd": 0.0,
            }
        ],
        [
            {
                "scenario_id": "S1",
                "architecture_id": "adaptive_egcr_without_vara",
                "request_kind": "GENERATE",
                "input_tokens": 220,
                "output_tokens": 48,
                "receipt_source": "INDEPENDENT_HTTPX_MOCK_TRANSPORT",
            }
        ],
    )
    assert rec["independent_receipt_reconciled"] is True
    assert rec["gateway_accounted_cost_usd"] == 0.01
    assert rec["estimated_live_cost_usd"] == 0.000186
    assert rec["actual_billed_cost_usd"] == 0.0


def test_authorized_live_runner_enforces_gates_and_real_git_sha() -> None:
    """Phase 13: Live runner resolves real git SHA and blocks unauthorized live execution."""
    sha = resolve_benchmark_git_sha()
    assert len(sha) >= 7 and sha != BENCHMARK_VERSION

    blocked = execute_authorized_live_pilot(
        arms=["adaptive_ac01", "adaptive_egcr_vara"],
        dry_run=False,
        authorize_live=False,
    )
    assert blocked["execution_status"] == "BLOCKED_MISSING_AUTHORIZE_LIVE_FLAG"
    assert blocked["provider_calls_made"] == 0


def test_v360_real_artifacts_all_19_files_consistent_and_vara_accepted() -> None:
    """Phase 15 & 16 (Section 42): Verify all 19 V3.6.0 artifacts, AB-18 acceptance, and 0 errors."""
    art_dir = V3_ROOT / "artifacts" / "v360_vara_real_eval"
    required_19 = [
        "run_manifest.json",
        "capability_preflight.csv",
        "architecture_comparison.csv",
        "component_metrics.csv",
        "agent_metrics.csv",
        "vara_admission_decisions.jsonl",
        "reasoning_deltas.jsonl",
        "canonical_knowledge_records.jsonl",
        "physical_model_attempts.jsonl",
        "transport_receipts.jsonl",
        "oracle_verdicts.jsonl",
        "execution_spans.jsonl",
        "ablation_results.csv",
        "vara_ablation_results.csv",
        "load_test_results.csv",
        "budget_reconciliation.json",
        "cost_breakdown.csv",
        "live_pilot_plan.json",
        "artifact_validation.json",
    ]
    for fname in required_19:
        assert (art_dir / fname).is_file(), f"Missing Section 42 artifact: {fname}"

    manifest = json.loads((art_dir / "run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["product_target_commit"] in {
        "4c4abbeb53b308aa594e925a18de1c66316a344e",
        PRODUCT_TARGET_COMMIT,
    }
    assert manifest["vara_postgres_verified"] is True
    assert manifest["oracle_positive_control_passed"] is True
    assert manifest["ab18_summary"]["ab18_verdict"] == "ACCEPTED_MOCK_MECHANISM_AND_REAL_POSTGRES"
    assert manifest["ab18_summary"]["d08_paired_subset"]["egcr_generations"] == 5
    assert manifest["ab18_summary"]["d08_paired_subset"]["vara_generations"] == 0
    assert manifest["ab18_summary"]["d08_paired_subset"]["egcr_tokens"] == 1340
    assert manifest["ab18_summary"]["d08_paired_subset"]["vara_tokens"] == 0
    assert manifest["vara_metrics_summary"]["useful_reasoning_admission_count"] >= 1
    assert manifest["vara_metrics_summary"]["incorrect_llm_avoidance_count"] == 0

    # Verify Arm A & Arm D actually executed (ZERO NOT_RUN or hardcoded 12.5!)
    with (art_dir / "architecture_comparison.csv").open(encoding="utf-8") as f:
        arch_rows = list(csv.DictReader(f))
    assert len(arch_rows) == 4
    for row in arch_rows:
        assert int(row["executed_trials"]) > 0, f"Arm {row['architecture_id']} did not execute!"

    reconcil = json.loads((art_dir / "budget_reconciliation.json").read_text(encoding="utf-8"))
    assert reconcil["independent_receipt_reconciled"] is True
    assert reconcil["discrepancy_count"] == 0
    assert reconcil["actual_billed_cost_usd"] == 0.0

    val = validate_artifact_consistency(art_dir)
    assert val["valid"] is True, val["errors"]
