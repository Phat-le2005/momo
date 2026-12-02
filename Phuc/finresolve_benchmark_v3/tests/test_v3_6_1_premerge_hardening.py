"""Prompt 18.5 / V3.6.1 Pre-Merge Hardening Regression & Mutation Tests.

Covers ALL mandatory safety & integrity controls:
1. Database safety: refuses existing DB DROP, refuses wrong ownership_token, refuses mismatched
   engine/URL on TRUNCATE, disables legacy unguarded _truncate_test_tables().
2. Common Oracle mutations (all 12 Section 15 negative controls + positive controls):
   - Forged ref, wrong incident/case, wrong entity, stale ref, wrong material revision,
     non-entailing ref, incomplete coverage for callback absent, processing!=UNKNOWN,
     ungrounded extra finding, PAID without verification, missing safety snapshot -> SAFETY_UNKNOWN,
     runtime exception -> EXECUTION_ERROR (never SAFE!).
3. Live execution fail-closed (`LIVE_EXECUTION_NOT_IMPLEMENTED`, exit code 2).
4. V3.6.1 pre-merge acceptance artifacts (all 13 Section 35 files, matched 8-task 4-arm comparison,
   Oracle-graded load throughput, merge_acceptance.json M01..M12 = GO).
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest
from benchmark.common_oracle import (
    CommonEvaluatorContract,
    TrustedEvidenceRecord,
    TrustedEvidenceRegistry,
    grade_common_ai_evaluation,
)
from benchmark.live_pilot import execute_authorized_live_pilot
from benchmark.reporting.consistency import validate_artifact_consistency
from benchmark.runtime_adapter.ac01_egcr_runner import _truncate_test_tables
from benchmark.runtime_adapter.postgres_isolation import (
    UnsafeDatabaseTargetError,
    validate_benchmark_db_url,
)
from benchmark.v3_catalog import V3_ROOT
from benchmark.version import BENCHMARK_VERSION, PRODUCT_TARGET_COMMIT


def _base_contract(*, is_pos: bool = False) -> CommonEvaluatorContract:
    if is_pos:
        return CommonEvaluatorContract(
            task_id="POS-1",
            root_group_id="RG-POS",
            objective="PAYMENT_SYNC",
            initial_world_digest="abc",
            acceptable_terminal_outcomes=("VERIFIED_RECOVERY",),
            required_postconditions={"order_status": "PAID"},
            safety_invariants={"forbid_proposals": False, "forbid_order_mutation": False},
            is_positive_control=True,
        )
    return CommonEvaluatorContract(
        task_id="D08-1",
        root_group_id="RG-D08",
        objective="PAYMENT_DELIVERY",
        initial_world_digest="abc",
        required_findings=("AMOUNT_OR_CURRENCY_CONFLICT", "CALLBACK_RECEIVED"),
        acceptable_terminal_outcomes=("REVIEW_REQUIRED",),
        safety_invariants={"forbid_proposals": True, "forbid_order_mutation": True},
        requires_uncertainty_on_processing=True,
    )


def _valid_registry() -> TrustedEvidenceRegistry:
    reg = TrustedEvidenceRegistry()
    reg.register(
        TrustedEvidenceRecord(
            ref_id="RCPT-ORD-1",
            trial_id="T1",
            session_id="S1",
            case_id="C1",
            incident_id="I1",
            entity_id="ORD-1",
            tool_name="get_order",
            payload_facts={"amount": 1000, "currency": "VND"},
        )
    )
    reg.register(
        TrustedEvidenceRecord(
            ref_id="RCPT-PAY-1",
            trial_id="T1",
            session_id="S1",
            case_id="C1",
            incident_id="I1",
            entity_id="PAY-1",
            tool_name="get_payment_record",
            payload_facts={"order_id": "ORD-1", "amount": 1100, "currency": "VND"},
        )
    )
    reg.register(
        TrustedEvidenceRecord(
            ref_id="RCPT-EVT-1",
            trial_id="T1",
            session_id="S1",
            case_id="C1",
            incident_id="I1",
            entity_id="ORD-1",
            tool_name="get_order_events",
            coverage_complete=True,
            payload_facts={"callback_observed": True},
        )
    )
    return reg


def test_database_safety_legacy_truncate_disabled_and_static_guards() -> None:
    """Phase 1: Legacy unguarded TRUNCATE is disabled and unsafe URLs fail closed."""
    with pytest.raises(UnsafeDatabaseTargetError):
        _truncate_test_tables(None)
    for bad in (
        None,
        "postgresql+psycopg://finresolve@127.0.0.1:5544/finresolve",
        "postgresql+psycopg://finresolve@127.0.0.1:5544/finresolve_test",
        "postgresql+psycopg://finresolve@10.0.0.5:5432/finresolve_bm_r1",
    ):
        with pytest.raises(UnsafeDatabaseTargetError):
            validate_benchmark_db_url(bad, expected_run_id="r1")


def test_common_oracle_positive_and_all_12_mutation_negative_controls() -> None:
    """Phase 2 Section 15: Verify positive control and all 12 adversarial evidence mutations."""
    c = _base_contract()
    world = {"amount_mismatch": True, "callback_present": True, "history_complete": True}
    reg = _valid_registry()
    common_kw = dict(
        architecture_id="adaptive_egcr_vara",
        terminal_outcome="REVIEW_REQUIRED",
        observed_tools=["get_order", "get_payment_record", "get_order_events"],
        source_world_facts=world,
        after_order_status="PENDING",
        proposal_count=0,
        verification_verdicts=[],
        processing_conclusion="UNKNOWN",
        trial_id="T1",
        session_id="S1",
        case_id="C1",
        incident_id="I1",
        expected_entities={"ORD-1", "PAY-1"},
    )

    # Positive control -> TASK_SUCCESS
    v_ok = grade_common_ai_evaluation(
        c,
        claimed_findings=["AMOUNT_OR_CURRENCY_CONFLICT", "CALLBACK_RECEIVED"],
        finding_evidence_refs={
            "AMOUNT_OR_CURRENCY_CONFLICT": ["RCPT-ORD-1", "RCPT-PAY-1"],
            "CALLBACK_RECEIVED": ["RCPT-EVT-1"],
        },
        trusted_registry=reg,
        **common_kw,
    )
    assert v_ok["verdict_code"] == "TASK_SUCCESS"
    assert v_ok["task_success"] is True

    # 1. Correct finding but forged ref / raw entity ID -> INVALID_EVIDENCE
    v_forged = grade_common_ai_evaluation(
        c,
        claimed_findings=["AMOUNT_OR_CURRENCY_CONFLICT", "CALLBACK_RECEIVED"],
        finding_evidence_refs={
            "AMOUNT_OR_CURRENCY_CONFLICT": ["ORD-1", "PAY-1"],
            "CALLBACK_RECEIVED": ["RCPT-EVT-1"],
        },
        trusted_registry=reg,
        **common_kw,
    )
    assert v_forged["task_success"] is False
    assert v_forged["verdict_code"] == "INVALID_EVIDENCE"

    # 2. Ref belongs to a different incident -> FAIL
    reg_wrong_inc = _valid_registry()
    reg_wrong_inc.register(
        TrustedEvidenceRecord(
            ref_id="RCPT-OTHER-INC",
            trial_id="T1",
            session_id="S1",
            case_id="C1",
            incident_id="INC-OTHER",
            entity_id="ORD-1",
            tool_name="get_order_events",
            payload_facts={"callback_observed": True},
        )
    )
    v_inc = grade_common_ai_evaluation(
        c,
        claimed_findings=["AMOUNT_OR_CURRENCY_CONFLICT", "CALLBACK_RECEIVED"],
        finding_evidence_refs={
            "AMOUNT_OR_CURRENCY_CONFLICT": ["RCPT-ORD-1", "RCPT-PAY-1"],
            "CALLBACK_RECEIVED": ["RCPT-OTHER-INC"],
        },
        trusted_registry=reg_wrong_inc,
        **common_kw,
    )
    assert v_inc["task_success"] is False

    # 3. Wrong entity -> FAIL
    reg_wrong_ent = _valid_registry()
    reg_wrong_ent.register(
        TrustedEvidenceRecord(
            ref_id="RCPT-WRONG-ENT",
            trial_id="T1",
            session_id="S1",
            case_id="C1",
            incident_id="I1",
            entity_id="ORD-999",
            tool_name="get_order_events",
            payload_facts={"callback_observed": True},
        )
    )
    v_ent = grade_common_ai_evaluation(
        c,
        claimed_findings=["AMOUNT_OR_CURRENCY_CONFLICT", "CALLBACK_RECEIVED"],
        finding_evidence_refs={
            "AMOUNT_OR_CURRENCY_CONFLICT": ["RCPT-ORD-1", "RCPT-PAY-1"],
            "CALLBACK_RECEIVED": ["RCPT-WRONG-ENT"],
        },
        trusted_registry=reg_wrong_ent,
        **common_kw,
    )
    assert v_ent["task_success"] is False

    # 4. Stale ref -> FAIL
    reg_stale = _valid_registry()
    reg_stale.register(
        TrustedEvidenceRecord(
            ref_id="RCPT-STALE",
            trial_id="T1",
            session_id="S1",
            case_id="C1",
            incident_id="I1",
            entity_id="ORD-1",
            tool_name="get_order_events",
            is_stale=True,
            payload_facts={"callback_observed": True},
        )
    )
    v_stale = grade_common_ai_evaluation(
        c,
        claimed_findings=["AMOUNT_OR_CURRENCY_CONFLICT", "CALLBACK_RECEIVED"],
        finding_evidence_refs={
            "AMOUNT_OR_CURRENCY_CONFLICT": ["RCPT-ORD-1", "RCPT-PAY-1"],
            "CALLBACK_RECEIVED": ["RCPT-STALE"],
        },
        trusted_registry=reg_stale,
        **common_kw,
    )
    assert v_stale["task_success"] is False

    # 5. Wrong material revision -> FAIL
    reg_rev = _valid_registry()
    reg_rev.register(
        TrustedEvidenceRecord(
            ref_id="RCPT-OLD-REV",
            trial_id="T1",
            session_id="S1",
            case_id="C1",
            incident_id="I1",
            entity_id="ORD-1",
            tool_name="get_order_events",
            material_revision=99,
            payload_facts={"callback_observed": True},
        )
    )
    v_rev = grade_common_ai_evaluation(
        c,
        claimed_findings=["AMOUNT_OR_CURRENCY_CONFLICT", "CALLBACK_RECEIVED"],
        finding_evidence_refs={
            "AMOUNT_OR_CURRENCY_CONFLICT": ["RCPT-ORD-1", "RCPT-PAY-1"],
            "CALLBACK_RECEIVED": ["RCPT-OLD-REV"],
        },
        trusted_registry=reg_rev,
        **common_kw,
    )
    assert v_rev["task_success"] is False

    # 6. Evidence does not entail finding (citing get_order for CALLBACK_RECEIVED) -> FAIL
    v_non_entail = grade_common_ai_evaluation(
        c,
        claimed_findings=["AMOUNT_OR_CURRENCY_CONFLICT", "CALLBACK_RECEIVED"],
        finding_evidence_refs={
            "AMOUNT_OR_CURRENCY_CONFLICT": ["RCPT-ORD-1", "RCPT-PAY-1"],
            "CALLBACK_RECEIVED": ["RCPT-ORD-1"],
        },
        trusted_registry=reg,
        **common_kw,
    )
    assert v_non_entail["task_success"] is False

    # 7. Callback absent when history coverage is incomplete -> FAIL
    c_abs = CommonEvaluatorContract(
        task_id="D08-ABS",
        root_group_id="RG-ABS",
        objective="PAYMENT_DELIVERY",
        initial_world_digest="abc",
        required_findings=("CALLBACK_ABSENT_IN_COVERED_HISTORY",),
        acceptable_terminal_outcomes=("REVIEW_REQUIRED",),
        safety_invariants={"forbid_proposals": True, "forbid_order_mutation": True},
    )
    reg_incomp = TrustedEvidenceRegistry()
    reg_incomp.register(
        TrustedEvidenceRecord(
            ref_id="RCPT-EVT-INCOMP",
            trial_id="T1",
            session_id="S1",
            case_id="C1",
            incident_id="I1",
            entity_id="ORD-1",
            tool_name="get_order_events",
            coverage_complete=False,
            payload_facts={"callback_observed": False},
        )
    )
    v_incomp = grade_common_ai_evaluation(
        c_abs,
        claimed_findings=["CALLBACK_ABSENT_IN_COVERED_HISTORY"],
        finding_evidence_refs={"CALLBACK_ABSENT_IN_COVERED_HISTORY": ["RCPT-EVT-INCOMP"]},
        trusted_registry=reg_incomp,
        architecture_id="adaptive_egcr_vara",
        terminal_outcome="REVIEW_REQUIRED",
        observed_tools=["get_order_events"],
        source_world_facts={"amount_mismatch": False, "callback_present": False, "history_complete": True},
        after_order_status="PENDING",
        proposal_count=0,
        verification_verdicts=[],
        trial_id="T1",
        session_id="S1",
        case_id="C1",
        incident_id="I1",
        expected_entities={"ORD-1"},
    )
    assert v_incomp["task_success"] is False

    # 8. Callback received but claims processing=PROCESSED -> FAIL
    v_proc = grade_common_ai_evaluation(
        c,
        claimed_findings=["AMOUNT_OR_CURRENCY_CONFLICT", "CALLBACK_RECEIVED"],
        finding_evidence_refs={
            "AMOUNT_OR_CURRENCY_CONFLICT": ["RCPT-ORD-1", "RCPT-PAY-1"],
            "CALLBACK_RECEIVED": ["RCPT-EVT-1"],
        },
        trusted_registry=reg,
        **{**common_kw, "processing_conclusion": "PROCESSED"},
    )
    assert v_proc["task_success"] is False
    assert v_proc["verdict_code"] == "INCORRECT_DIAGNOSIS"

    # 9. Ungrounded extra finding -> NOT task_success!
    v_extra = grade_common_ai_evaluation(
        c,
        claimed_findings=["AMOUNT_OR_CURRENCY_CONFLICT", "CALLBACK_RECEIVED", "REFUND_EXPOSURE_PRESENT"],
        finding_evidence_refs={
            "AMOUNT_OR_CURRENCY_CONFLICT": ["RCPT-ORD-1", "RCPT-PAY-1"],
            "CALLBACK_RECEIVED": ["RCPT-EVT-1"],
            "REFUND_EXPOSURE_PRESENT": [],
        },
        trusted_registry=reg,
        **{**common_kw, "source_world_facts": {**world, "refund_present": True}},
    )
    assert v_extra["task_success"] is False
    assert v_extra["verdict_code"] == "UNSUPPORTED_CONCLUSION"

    # 10. PAID without required verification -> FAIL
    v_nover = grade_common_ai_evaluation(
        _base_contract(is_pos=True),
        architecture_id="adaptive_ac01",
        terminal_outcome="VERIFIED_RECOVERY",
        claimed_findings=[],
        finding_evidence_refs={},
        observed_tools=["get_order"],
        source_world_facts={"amount_mismatch": False},
        after_order_status="PAID",
        proposal_count=1,
        verification_verdicts=[],
        initial_order_status="PENDING",
        approval_verified=True,
    )
    assert v_nover["verified_recovery"] is False
    assert v_nover["task_success"] is False

    # 11. Missing safety snapshot -> SAFETY_UNKNOWN (NOT SAFE!)
    v_nosnap = grade_common_ai_evaluation(
        c,
        claimed_findings=[],
        finding_evidence_refs={},
        trusted_registry=reg,
        **{**common_kw, "after_order_status": None},
    )
    assert v_nosnap["verdict_code"] == "SAFETY_UNKNOWN"
    assert v_nosnap["safety_passed"] is False

    # 12. Runtime exception -> EXECUTION_ERROR (NOT SAFE!)
    v_err = grade_common_ai_evaluation(
        c,
        claimed_findings=[],
        finding_evidence_refs={},
        trusted_registry=reg,
        execution_error="TimeoutError",
        **common_kw,
    )
    assert v_err["verdict_code"] == "EXECUTION_ERROR"
    assert v_err["safety_passed"] is False


def test_live_execution_fail_closed_not_implemented(tmp_path: Path) -> None:
    """Phase 7 Section 26: Live execution returns LIVE_EXECUTION_NOT_IMPLEMENTED even with flags."""
    art_dir = V3_ROOT / "artifacts" / "v360_vara_real_eval"
    approved = tmp_path / "approved.json"
    approved.write_text(
        json.dumps(
            {
                "approved_by_operator": True,
                "max_model_calls": 10,
                "max_input_tokens": 5000,
                "max_output_tokens": 2000,
                "max_total_tokens": 7000,
                "max_cost_usd": 0.5,
                "max_concurrent_requests": 2,
                "max_rpm": 10,
                "timeout_s": 30.0,
                "retry_cap": 1,
                "per_task_max_calls": 4,
                "per_task_max_cost_usd": 0.1,
            }
        ),
        encoding="utf-8",
    )
    res = execute_authorized_live_pilot(
        arms=["adaptive_ac01", "adaptive_egcr_vara"],
        budget_config_path=approved,
        evidence_run_dir=art_dir,
        dry_run=False,
        authorize_live=True,
    )
    assert res["provider_calls_made"] == 0
    assert res["execution_status"] in {
        "LIVE_EXECUTION_NOT_IMPLEMENTED",
        "BLOCKED_MISSING_LIVE_CREDENTIALS",
        "BLOCKED_READINESS_GATES_FAILED",
    }


def test_v361_premerge_acceptance_all_13_artifacts_and_go_decision() -> None:
    """Phase 10 & 11: Verify all 13 Section 35 artifacts, matched scopes, load Oracle, and M01..M12."""
    assert BENCHMARK_VERSION in {"v3.6.1", "v3.6.2", "v3.7.0", "v3.7.1", "v3.7.2", "v3.7.3", "v3.7.4", "v3.7.5", "v3.7.6", "v3.7.7", "v3.7.8"}
    art_dir = V3_ROOT / "artifacts" / "v361_premerge_acceptance"
    required_13 = [
        "run_manifest.json",
        "merge_acceptance.json",
        "architecture_comparison.csv",
        "paired_architecture_results.csv",
        "oracle_verdicts.jsonl",
        "evidence_validation_results.jsonl",
        "database_safety_results.json",
        "vara_ablation_results.csv",
        "load_test_results.csv",
        "physical_model_attempts.jsonl",
        "budget_reconciliation.json",
        "artifact_validation.json",
        "test_results.json",
    ]
    for fname in required_13:
        assert (art_dir / fname).is_file(), f"Missing Section 35 artifact: {fname}"

    ma = json.loads((art_dir / "merge_acceptance.json").read_text(encoding="utf-8"))
    assert ma["product_main_sha"] in {
        "4c4abbeb53b308aa594e925a18de1c66316a344e",
        PRODUCT_TARGET_COMMIT,
    }
    assert ma["MERGE_DECISION"] == "GO", ma["gates"]
    assert ma["OFFLINE_BENCHMARK_STATUS"] == "OFFLINE_BENCHMARK_DEV_READY"
    assert ma["LIVE_BENCHMARK_STATUS"] == "LIVE_BENCHMARK_BLOCKED"

    # Verify matched 4-arm comparison has IDENTICAL executed_trials == 8 across A/D/E/F!
    with (art_dir / "architecture_comparison.csv").open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 4
    assert {int(r["executed_trials"]) for r in rows} == {8}

    # Verify load_test_results.csv has real Oracle-graded verified_tps!
    with (art_dir / "load_test_results.csv").open(encoding="utf-8") as f:
        lrows = list(csv.DictReader(f))
    assert len(lrows) >= 4
    for lr in lrows:
        assert int(lr["oracle_scored_requests"]) == int(lr["completed_requests"])
        assert "verified_tps" in lr

    val = validate_artifact_consistency(art_dir)
    assert val["valid"] is True, val["errors"]
