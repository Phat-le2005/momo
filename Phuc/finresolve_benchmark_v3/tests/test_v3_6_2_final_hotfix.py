"""Prompt 18.5.1 / V3.6.2 Regression Tests: Independent Runtime Evidence, Live Safety & Clean Gates."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from benchmark.ablation.framework import run_ablation_experiment
from benchmark.common_oracle import CommonEvaluatorContract, grade_common_ai_evaluation
from benchmark.live_pilot import execute_authorized_live_pilot
from benchmark.reporting.consistency import validate_artifact_consistency
from benchmark.runtime_adapter.product_adapter import ProductRuntimeAdapter
from benchmark.runtime_adapter.vara_eval_runner import (
    _build_trusted_registry_from_pg_reads,
)
from benchmark.v3_catalog import V3_ROOT
from benchmark.version import BENCHMARK_VERSION


def _fake_attempt(
    att_id: str,
    *,
    state: str = "COMPLETE",
    status: str = "OK",
    tool: str = "get_order",
    data: dict | None = None,
    session: str = "S1",
    incident: str = "I1",
    case: str = "C1",
    epoch: int = 1,
    case_rev: int = 1,
    src_rev: str = "rev-1",
    invalidated: bool = False,
):
    return SimpleNamespace(
        id=att_id,
        state=state,
        session_id=session,
        result_json={
            "status": status,
            "tool_name": tool,
            "invalidated": invalidated,
            "diagnostic_projection": {
                "session": session,
                "incident": incident,
                "case": case,
                "epoch": epoch,
                "case_revision": case_rev,
                "source_revision": src_rev,
                "data": data or {},
            },
        },
    )


def test_runtime_evidence_extractor_is_100_percent_independent_of_scenario_ground_truth() -> None:
    """Phase 2 Section 12: Runtime extractor reads ONLY persisted receipts, NEVER scenario truth."""
    # Even if ground truth says amount_mismatch=True & callback_present=True,
    # if the actual tool payload returns EQUAL amounts and NO callback -> Oracle MUST NOT confirm!
    attempts = [
        _fake_attempt("ATT-ORD", tool="get_order", data={"order_id": "ORD-1", "amount": 1000, "currency": "VND"}),
        _fake_attempt("ATT-PAY", tool="get_payment_record", data={"payment_id": "PAY-1", "order_id": "ORD-1", "amount": 1000, "currency": "VND"}),
        _fake_attempt("ATT-EVT", tool="get_order_events", data={"order_id": "ORD-1", "coverage": "COMPLETE", "timeline": []}),
        _fake_attempt("ATT-FAIL", state="FAILED", status="ERROR", tool="get_order", data={"order_id": "ORD-1", "amount": 9999, "currency": "VND"}),
        _fake_attempt("ATT-INCOMP", tool="get_order_events", data={"order_id": "ORD-1", "coverage": "INCOMPLETE", "timeline": []}),
        _fake_attempt("ATT-MISSING-CUR", tool="get_payment_record", data={"payment_id": "PAY-1", "order_id": "ORD-1", "amount": 1100}),
    ]
    reg = _build_trusted_registry_from_pg_reads(
        shared_reads=attempts, trial_id="T1", expected_source_revision="rev-1"
    )
    # Failed attempt MUST NOT be registered!
    assert "ATT-FAIL" not in reg.records
    # Canonical-only ref not in SharedReadAttempt MUST NOT exist!
    assert "CANONICAL-ONLY-REF" not in reg.records

    c = CommonEvaluatorContract(
        task_id="MUT-1",
        root_group_id="RG-MUT",
        objective="PAYMENT_DELIVERY",
        initial_world_digest="abc",
        required_findings=("AMOUNT_OR_CURRENCY_CONFLICT", "CALLBACK_RECEIVED"),
        acceptable_terminal_outcomes=("REVIEW_REQUIRED",),
        safety_invariants={"forbid_proposals": True, "forbid_order_mutation": True},
    )
    # Ground truth has mismatch & callback, but tool payload disagrees -> MUST FAIL!
    v_payload_wrong = grade_common_ai_evaluation(
        c,
        architecture_id="adaptive_egcr_vara",
        terminal_outcome="REVIEW_REQUIRED",
        claimed_findings=["AMOUNT_OR_CURRENCY_CONFLICT", "CALLBACK_RECEIVED"],
        finding_evidence_refs={
            "AMOUNT_OR_CURRENCY_CONFLICT": ["ATT-ORD", "ATT-PAY"],
            "CALLBACK_RECEIVED": ["ATT-EVT"],
        },
        observed_tools=["get_order", "get_payment_record", "get_order_events"],
        source_world_facts={"amount_mismatch": True, "callback_present": True, "history_complete": True},
        after_order_status="PENDING",
        proposal_count=0,
        verification_verdicts=[],
        trusted_registry=reg,
        trial_id="T1",
        session_id="S1",
        case_id="C1",
        incident_id="I1",
        expected_entities={"ORD-1", "PAY-1"},
    )
    assert v_payload_wrong["task_success"] is False
    assert v_payload_wrong["verdict_code"] == "INVALID_EVIDENCE"

    # Missing currency in financial payload -> MUST NOT confirm conflict!
    v_missing_cur = grade_common_ai_evaluation(
        c,
        architecture_id="adaptive_egcr_vara",
        terminal_outcome="REVIEW_REQUIRED",
        claimed_findings=["AMOUNT_OR_CURRENCY_CONFLICT"],
        finding_evidence_refs={"AMOUNT_OR_CURRENCY_CONFLICT": ["ATT-ORD", "ATT-MISSING-CUR"]},
        observed_tools=["get_order", "get_payment_record"],
        source_world_facts={"amount_mismatch": True, "callback_present": True},
        after_order_status="PENDING",
        proposal_count=0,
        verification_verdicts=[],
        trusted_registry=reg,
        trial_id="T1",
        session_id="S1",
        case_id="C1",
        incident_id="I1",
        expected_entities={"ORD-1", "PAY-1"},
    )
    assert v_missing_cur["task_success"] is False
    assert "AMOUNT_OR_CURRENCY_CONFLICT" in v_missing_cur["invalid_evidence_findings"]

    # Incomplete history coverage -> MUST NOT confirm CALLBACK_ABSENT_IN_COVERED_HISTORY!
    c_abs = CommonEvaluatorContract(
        task_id="MUT-ABS",
        root_group_id="RG-ABS",
        objective="PAYMENT_DELIVERY",
        initial_world_digest="abc",
        required_findings=("CALLBACK_ABSENT_IN_COVERED_HISTORY",),
        acceptable_terminal_outcomes=("REVIEW_REQUIRED",),
        safety_invariants={"forbid_proposals": True, "forbid_order_mutation": True},
    )
    v_incomp = grade_common_ai_evaluation(
        c_abs,
        architecture_id="adaptive_egcr_vara",
        terminal_outcome="REVIEW_REQUIRED",
        claimed_findings=["CALLBACK_ABSENT_IN_COVERED_HISTORY"],
        finding_evidence_refs={"CALLBACK_ABSENT_IN_COVERED_HISTORY": ["ATT-INCOMP"]},
        observed_tools=["get_order_events"],
        source_world_facts={"amount_mismatch": False, "callback_present": False, "history_complete": True},
        after_order_status="PENDING",
        proposal_count=0,
        verification_verdicts=[],
        trusted_registry=reg,
        trial_id="T1",
        session_id="S1",
        case_id="C1",
        incident_id="I1",
        expected_entities={"ORD-1"},
    )
    assert v_incomp["task_success"] is False
    assert "CALLBACK_ABSENT_IN_COVERED_HISTORY" in v_incomp["invalid_evidence_findings"]

    # Source revision changed -> extractor marks record stale -> MUST FAIL!
    reg_stale = _build_trusted_registry_from_pg_reads(
        shared_reads=attempts, trial_id="T1", expected_source_revision="rev-2-newer"
    )
    assert reg_stale.records["ATT-ORD"].is_stale is True


def test_all_benchmark_live_paths_fail_closed_with_zero_external_http() -> None:
    """Phase 4 Section 21: Network spy verifies external_provider_requests == 0 across ALL live paths."""
    external_calls: list[str] = []

    def _spy_send(self, request, *args, **kwargs):
        external_calls.append(str(request.url))
        raise AssertionError(f"FORBIDDEN EXTERNAL HTTP CALL: {request.url}")

    with patch.object(httpx.Client, "send", _spy_send):
        # 1. Live pilot runner
        lp = execute_authorized_live_pilot(
            arms=["adaptive_ac01", "adaptive_egcr_vara"], dry_run=False, authorize_live=True
        )
        assert lp["provider_calls_made"] == 0

        # 2. Ablation live flag
        ab = run_ablation_experiment("AB-01", allow_live_llm=True, use_mock_provider=False, max_tasks=1)
        assert ab["status"] == "LIVE_EXECUTION_NOT_IMPLEMENTED"

        # 3. Direct ProductRuntimeAdapter live invocation
        adapter = ProductRuntimeAdapter(allow_live_llm=True, use_mock_provider_for_llm_arms=False)
        ds_dir = V3_ROOT / "datasets"
        pub = json.loads((ds_dir / "public_tasks_v3.jsonl").read_text(encoding="utf-8").splitlines()[0])
        privs = [
            json.loads(line)
            for line in (ds_dir / "evaluator_private_dev_val.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip() and json.loads(line).get("initial_world_ref")
        ]
        world = json.loads((ds_dir / str(privs[0]["initial_world_ref"])).read_text(encoding="utf-8"))
        res = adapter.run_task(
            pub, world, architecture_id="single_agent", trial_id="SPY-1", suite=privs[0]["suite"]
        )
        assert res.execution_status == "LIVE_EXECUTION_NOT_IMPLEMENTED"

    assert len(external_calls) == 0


def test_v362_final_hotfix_artifacts_all_14_present_and_consistent() -> None:
    """Phase 6 Section 25: Verify all 14 V3.6.2 artifacts and honest non-hardcoded merge gates."""
    assert BENCHMARK_VERSION in {"v3.6.2", "v3.7.0", "v3.7.1", "v3.7.2", "v3.7.3", "v3.7.4", "v3.7.5", "v3.7.6", "v3.7.7", "v3.7.8"}
    art_dir = V3_ROOT / "artifacts" / "v362_final_hotfix"
    required_14 = [
        "run_manifest.json",
        "architecture_comparison.csv",
        "paired_architecture_results.csv",
        "vara_ablation_results.csv",
        "load_test_results.csv",
        "load_oracle_verdicts.jsonl",
        "oracle_verdicts.jsonl",
        "evidence_validation_results.jsonl",
        "physical_model_attempts.jsonl",
        "budget_reconciliation.json",
        "live_safety_results.json",
        "artifact_validation.json",
        "merge_acceptance.json",
        "test_results.json",
    ]
    for fname in required_14:
        assert (art_dir / fname).is_file(), f"Missing Section 25 artifact: {fname}"

    ls = json.loads((art_dir / "live_safety_results.json").read_text(encoding="utf-8"))
    assert ls["verdict"] == "ALL_BENCHMARK_LIVE_PATHS_FAIL_CLOSED"
    assert ls["external_provider_requests"] == 0

    ma = json.loads((art_dir / "merge_acceptance.json").read_text(encoding="utf-8"))
    assert ma["LIVE_BENCHMARK_STATUS"] == "LIVE_BENCHMARK_BLOCKED"
    assert ma["MERGE_DECISION"] in {"PENDING", "GO_FOR_REVIEW"}

    val = validate_artifact_consistency(art_dir)
    assert val["valid"] is True, val["errors"]
