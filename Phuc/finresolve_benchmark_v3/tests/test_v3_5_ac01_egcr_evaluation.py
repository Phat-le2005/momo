"""Prompt 18.3 / V3.5.0 Regression Tests for Real AC-01 & EGCR Integration."""

from __future__ import annotations

import json
from pathlib import Path

from benchmark.ablation.framework import (
    ABLATION_REGISTRY,
    run_controlled_b1_scheduler_ablation,
)
from benchmark.ai_metrics.egcr_metrics import reconcile_independent_transport_receipts
from benchmark.architecture_arms import (
    OFFICIAL_ARCHITECTURE_ARMS,
    TECHNICAL_ABLATION_ARMS,
    list_architecture_arms,
)
from benchmark.live_pilot import plan_live_pilot
from benchmark.reporting.capability_matrix import build_capability_matrix
from benchmark.reporting.consistency import validate_artifact_consistency
from benchmark.v3_catalog import V3_ROOT
from benchmark.version import BENCHMARK_VERSION, PRODUCT_TARGET_COMMIT


def test_v350_version_and_official_arms() -> None:
    """Phase 0 & Phase 1: v3.5.0 targets 5868399 and separates 4 official arms from B/C."""
    assert BENCHMARK_VERSION == "v3.5.0"
    assert PRODUCT_TARGET_COMMIT == "586839979b53616a2b42c1739c81e3c7d5026352"
    official = list_architecture_arms(official_only=True)
    assert [a["arm_letter"] for a in official] == ["A", "D", "E", "F"]
    assert set(OFFICIAL_ARCHITECTURE_ARMS.keys()) == {
        "rule_based",
        "finance_only",
        "adaptive_ac01",
        "adaptive_egcr",
    }
    assert set(TECHNICAL_ABLATION_ARMS.keys()) == {"single_agent", "single_agent_parallel"}


def test_evidence_based_readiness_gates_reject_stale_sha(tmp_path: Path) -> None:
    """Phase 3: Readiness gates MUST reject missing or stale product_target_commit evidence."""
    stale_dir = tmp_path / "stale"
    stale_dir.mkdir()
    (stale_dir / "run_manifest.json").write_text(
        json.dumps(
            {
                "run_id": "STALE-1",
                "product_target_commit": "2807aeca8aa0449a6cf4c153bf86fffe432f9932",
                "oracle_positive_control_passed": True,
                "ac01_egcr_postgres_verified": True,
            }
        ),
        encoding="utf-8",
    )
    (stale_dir / "artifact_validation.json").write_text(
        json.dumps({"valid": True, "errors": []}), encoding="utf-8"
    )
    (stale_dir / "budget_reconciliation.json").write_text(
        json.dumps({"independent_receipt_reconciled": True, "physical_attempts": 4}),
        encoding="utf-8",
    )
    plan = plan_live_pilot(
        arms=["rule_based", "adaptive_ac01", "adaptive_egcr"],
        evidence_run_dir=stale_dir,
        dry_run=True,
    )
    assert plan["provider_calls_made"] == 0
    assert plan["readiness_status"] == "LIVE_PILOT_BLOCKED"
    assert any(
        g["blocker_reason"] == "EVIDENCE_PRODUCT_COMMIT_MISMATCH" for g in plan["readiness_gates"]
    )


def test_independent_transport_receipt_reconciliation_detects_forgery_and_drift() -> None:
    """Phase 3: Reconciliation rejects non-independent receipts or mismatched counts/tokens."""
    attempts = [
        {
            "scenario_id": "S1",
            "architecture_id": "adaptive_egcr",
            "kind": "GENERATE",
            "total_tokens": 268,
            "accounted_cost_usd": 0.0,
        }
    ]
    good_receipts = [
        {
            "scenario_id": "S1",
            "architecture_id": "adaptive_egcr",
            "endpoint": "generateContent",
            "total_tokens": 268,
            "receipt_source": "INDEPENDENT_HTTPX_MOCK_TRANSPORT",
        }
    ]
    ok = reconcile_independent_transport_receipts(attempts, good_receipts)
    assert ok["independent_receipt_reconciled"] is True
    assert ok["discrepancy_count"] == 0

    bad_source = [{**good_receipts[0], "receipt_source": "COPIED_FROM_ATTEMPT"}]
    fail_src = reconcile_independent_transport_receipts(attempts, bad_source)
    assert fail_src["independent_receipt_reconciled"] is False

    bad_tok = [{**good_receipts[0], "total_tokens": 999}]
    fail_tok = reconcile_independent_transport_receipts(attempts, bad_tok)
    assert fail_tok["independent_receipt_reconciled"] is False


def test_real_b1_scheduler_ab01_and_ab11_to_ab17_registry() -> None:
    """Phase 8: AB-01 runs real ReadTaskScheduler; AB-11..AB-17 are registered honestly."""
    b1 = run_controlled_b1_scheduler_ablation(tool_delay_ms=15.0, num_parallel_tools=3, repetitions=2)
    assert b1["scheduler_class"] == "app.ai_core.task_scheduler.ReadTaskScheduler"
    assert b1["dependency_correctness"] is True
    assert b1["speedup"] is not None and b1["speedup"] > 1.3
    assert b1["actual_parallel_overlap_ms"] > 0.0

    for ab_id in ("AB-11", "AB-12"):
        assert ab_id in ABLATION_REGISTRY
        assert ABLATION_REGISTRY[ab_id].status == "READY_REAL_POSTGRES"
    for ab_id in ("AB-13", "AB-14", "AB-15", "AB-16", "AB-17"):
        assert ab_id in ABLATION_REGISTRY
        assert ABLATION_REGISTRY[ab_id].status == "BLOCKED_ABLATION"


def test_capability_matrix_covers_all_728_tasks(tmp_path: Path) -> None:
    """Phase 4: Capability matrix maps all 600 V2 + 128 V3 = 728 tasks across A/D/E/F."""
    out_csv = tmp_path / "capability_matrix.csv"
    res = build_capability_matrix(output_csv_path=out_csv)
    assert out_csv.is_file()
    s = res["summary"]
    assert s["v2_tasks"] == 600
    assert s["v3_tasks"] == 128
    assert s["total_tasks"] == 728
    assert s["common_scope_eligible"] > 0
    assert s["extended_capability_only"] > 0


def test_v350_real_architecture_artifacts_complete_and_consistent() -> None:
    """Phase 9 & Section 39: Verify all 16 artifacts from real PostgreSQL AC-01/EGCR run."""
    art_dir = V3_ROOT / "artifacts" / "v350_real_architecture_eval"
    required_16 = [
        "run_manifest.json",
        "capability_matrix.csv",
        "architecture_comparison.csv",
        "component_metrics.csv",
        "agent_metrics.csv",
        "physical_model_attempts.jsonl",
        "execution_spans.jsonl",
        "frontier_decisions.jsonl",
        "canonical_knowledge_records.jsonl",
        "reasoning_deltas.jsonl",
        "hypothesis_assessments.jsonl",
        "oracle_verdicts.jsonl",
        "ablation_results.csv",
        "budget_reconciliation.json",
        "live_pilot_plan.json",
        "artifact_validation.json",
    ]
    for fname in required_16:
        assert (art_dir / fname).is_file(), f"Missing Section 39 artifact: {fname}"

    manifest = json.loads((art_dir / "run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["product_target_commit"] == PRODUCT_TARGET_COMMIT
    assert manifest["ac01_egcr_postgres_verified"] is True
    assert manifest["oracle_positive_control_passed"] is True
    assert manifest["egcr_metrics_summary"]["arms"]["adaptive_egcr"]["selective_critic_verified"] is True

    reconcil = json.loads((art_dir / "budget_reconciliation.json").read_text(encoding="utf-8"))
    assert reconcil["independent_receipt_reconciled"] is True
    assert reconcil["discrepancy_count"] == 0
    assert reconcil["physical_attempts"] == reconcil["independent_transport_receipts"]
    assert reconcil["physical_attempts"] > 0

    val = validate_artifact_consistency(art_dir)
    assert val["valid"] is True, val["errors"]
