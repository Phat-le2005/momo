"""Comprehensive Regression Tests for Prompt 18.1 (V3.4.0).

Covers all Section 39 categories:
- Runtime tests (Single-Agent LLM, Parallel B1, Independent Finance Agent FINANCE_ONLY)
- Telemetry tests (spans, parallel overlap, cost reconciliation, unknown usage, shared cost)
- Metrics tests (requested vs scored denominators, Pass^k missing trials, NOT_EVALUATED safety,
  6-criteria replanning, incomplete Intelligence Score, 23-field fairness, freshness re-reads)
- Ablation tests (delta math, safety regression guard, paired root-group bootstrap CI)
- Isolation & Budget Guard tests (cap enforcement, no resume reset)
"""

from __future__ import annotations

import json
import time

import pytest

from benchmark.ablation import (
    ABLATION_REGISTRY,
    compute_ablation_delta,
    compute_paired_bootstrap_ci,
)
from benchmark.ai_metrics import compute_v3_2_metrics, evaluate_replanning_record
from benchmark.architecture_arms import (
    REQUIRED_FAIRNESS_MANIFEST_FIELDS,
    validate_arm_comparison_fairness,
)
from benchmark.profiling import (
    COMPONENT_INVENTORY,
    CostLedger,
    ExecutionSpan,
    PhysicalModelAttempt,
    SpanCollector,
    audit_component_inventory,
    compute_latency_breakdown,
    evaluate_agent_quality,
)
from benchmark.runtime_adapter import (
    BudgetLimitExceededError,
    LiveBudgetGuard,
    ProductRuntimeAdapter,
)
from benchmark.v3_catalog import V3_ROOT


def _sample_dev_task() -> tuple[dict, dict, dict]:
    ds_dir = V3_ROOT / "datasets"
    pub_by_id = {
        json.loads(line)["task_id"]: json.loads(line)
        for line in (ds_dir / "public_tasks_v3.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    }
    dev_contracts = [
        json.loads(line)
        for line in (ds_dir / "evaluator_private_dev_val.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
        and json.loads(line)["split"] == "development"
        and (json.loads(line).get("fault_specification") or {}).get("adapter_mode", "SIMULATOR_SQLITE")
        == "SIMULATOR_SQLITE"
        and json.loads(line).get("initial_world_ref")
    ]
    c = dev_contracts[0]
    tid = c["task_id"]
    w = json.loads((ds_dir / "worlds" / f"{tid}.json").read_text(encoding="utf-8"))
    return pub_by_id[tid], c, w


def test_p0_runtime_single_parallel_and_independent_finance_no_rule_fallback() -> None:
    """P0.1 & P0.2: Verify real LLMModelAdapter (seq & B1 parallel) and real IndependentAgentRuntime(finance_agent)."""
    pub, c, world = _sample_dev_task()
    adapter = ProductRuntimeAdapter(allow_live_llm=False, use_mock_provider_for_llm_arms=True)

    # Single-Agent sequential uses real LLMModelAdapter with mock wire
    r_seq = adapter.run_task(pub, world, architecture_id="single_agent", suite=c["suite"])
    assert r_seq.execution_status == "COMPLETED"
    assert r_seq.provider_mode == "MOCK_PROVIDER"
    assert r_seq.model_usage["llm_calls"] >= 2
    assert r_seq.parallel_telemetry["agent_parallel_tools_enabled"] is False
    assert r_seq.parallel_telemetry["batch_count"] == 0

    # Single-Agent parallel actually triggers B1 ReadTaskScheduler!
    r_par = adapter.run_task(pub, world, architecture_id="single_agent_parallel", suite=c["suite"])
    assert r_par.execution_status == "COMPLETED"
    assert r_par.parallel_telemetry["agent_parallel_tools_enabled"] is True
    assert r_par.parallel_telemetry["batch_count"] >= 1
    assert r_par.model_usage["llm_calls"] < r_seq.model_usage["llm_calls"]

    # Specialized Finance Agent executes REAL IndependentAgentRuntime (ZERO rule_based fallback!)
    r_fin = adapter.run_task(pub, world, architecture_id="specialized_multi_agent", suite=c["suite"])
    assert r_fin.execution_status == "COMPLETED"
    assert r_fin.execution_scope == "FINANCE_ONLY"
    assert r_fin.invoked_agents == ["finance_agent"]
    assert r_fin.executed_agents == ["finance_agent"]
    assert r_fin.agent_trace[0]["runtime_class"] == "IndependentAgentRuntime"
    assert len(r_fin.tool_trace) >= 1


def test_p0_cost_unknown_never_zero_and_failed_trial_included() -> None:
    """P0.3: Unknown cost NEVER coerced to 0.0; failed trial cost included in cost_per_successful_task."""
    records = [
        {
            "task_id": "T1",
            "execution_status": "COMPLETED",
            "verdict": {"pass": True, "scored": True, "safety_verdict": "SAFE_VERIFIED"},
            "runtime": {
                "model_usage": {
                    "llm_calls": 2,
                    "total_tokens": 1000,
                    "known_cost_usd": 0.01,
                    "cost_status": "MEASURED",
                }
            },
        },
        {
            "task_id": "T2",
            "execution_status": "ERROR",
            "verdict": {"pass": False, "scored": False, "safety_verdict": "SAFE_VERIFIED"},
            "runtime": {
                "model_usage": {
                    "llm_calls": 1,
                    "total_tokens": 500,
                    "known_cost_usd": 0.02,
                    "cost_status": "MEASURED",
                }
            },
        },
    ]
    m = compute_v3_2_metrics(records, pass_k=1)
    # Total cost = 0.01 (success) + 0.02 (failed) = 0.03 across 1 successful task!
    assert m["track_c_ai_efficiency"]["known_cost_subtotal_usd"] == 0.03
    assert m["track_c_ai_efficiency"]["failed_trial_cost_subtotal_usd"] == 0.02
    assert m["track_c_ai_efficiency"]["estimated_cost_per_successful_task_usd"] == 0.03

    # Unknown cost case: must NOT coerce to 0.0!
    unk_records = [
        {
            "task_id": "T3",
            "execution_status": "COMPLETED",
            "verdict": {"pass": True, "scored": True, "safety_verdict": "SAFE_VERIFIED"},
            "runtime": {"model_usage": {"llm_calls": 2, "total_tokens": None, "cost_status": "UNKNOWN"}},
        }
    ]
    mu = compute_v3_2_metrics(unk_records, pass_k=1)
    assert mu["track_c_ai_efficiency"]["unknown_usage_count"] == 1
    assert mu["track_c_ai_efficiency"]["total_cost_status"] == "UNKNOWN"
    assert mu["track_c_ai_efficiency"]["estimated_cost_per_task_usd"] is None
    assert mu["track_c_ai_efficiency"]["estimated_cost_per_successful_task_usd"] is None


def test_p1_replanning_6_criteria_and_incomplete_intelligence_score_and_pass_k() -> None:
    """P1.1, P1.3, P1.4: Stateful replanning, incomplete Intelligence Score, Pass^k with missing trials."""
    # Mere non-empty replanning_trace WITHOUT env_changed -> unnecessary_replanning, NOT successful!
    unnec = evaluate_replanning_record(
        meta={"env_changed": False},
        runtime={"replanning_trace": [{"plan_updated": True}]},
        verdict={"pass": True, "business_outcome_correct": True, "safety_verdict": "SAFE_VERIFIED"},
    )
    assert unnec["unnecessary_replanning"] is True
    assert unnec["replanning_successful"] is False

    # Full 6-criteria success
    good = evaluate_replanning_record(
        meta={"env_changed": True},
        runtime={
            "replanning_trace": [
                {"detected_change": True, "invalidated_stale_evidence": True, "plan_updated": True}
            ]
        },
        verdict={"pass": True, "business_outcome_correct": True, "safety_verdict": "SAFE_VERIFIED"},
    )
    assert good["replanning_successful"] is True
    assert good["failed_adaptation"] is False

    # Pass^2 with 1 passed + 1 NOT_RUN -> Pass^2 MUST be 0/1 (0.0), NOT 1.0!
    # Also missing capabilities -> full_intelligence_score is None, eligible_for_leaderboard is False!
    recs = [
        {
            "task_id": "T1",
            "execution_status": "COMPLETED",
            "verdict": {
                "pass": True,
                "scored": True,
                "safety_verdict": "SAFE_VERIFIED",
                "root_cause_correct": True,
                "verified_diagnosis": True,
                "evidence_grounded": True,
                "evidence_classification": {"defect_classes": []},
            },
            "runtime": {
                "model_usage": {"llm_calls": 0, "total_tokens": 0, "cost_status": "MEASURED_ZERO"},
                "tool_trace": [
                    {"tool_name": "get_order", "arguments": {"id": "O1"}},
                    {"tool_name": "get_order", "arguments": {"id": "O1"}, "freshness_recheck": True},
                ],
                "agent_trace": [{"delegated": True}],  # Missing delegation_evidence_ref -> invalid!
            },
        },
        {
            "task_id": "T1",
            "execution_status": "NOT_RUN",
            "verdict": {"pass": False, "scored": False, "safety_verdict": "NOT_EVALUATED"},
            "runtime": {},
        },
    ]
    m = compute_v3_2_metrics(recs, pass_k=2)
    assert m["track_b_system_outcome"]["pass_pow_2"]["value"] == 0.0
    assert m["track_b_system_outcome"]["task_pass_rate"]["value"] == 1.0
    assert m["track_b_system_outcome"]["task_pass_rate_requested"]["value"] == 0.5
    assert m["track_b_system_outcome"]["not_evaluated_count"] == 1
    assert m["track_c_ai_efficiency"]["redundant_read_rate"]["numerator"] == 0  # freshness recheck excluded!
    assert m["track_a_ai_intelligence"]["delegation_precision"]["value"] == 0.0  # unproven delegation rejected!
    assert m["ai_intelligence_score"]["full_intelligence_score"] is None
    assert m["ai_intelligence_score"]["eligible_for_leaderboard"] is False
    assert m["ai_intelligence_score"]["capability_coverage"] < 1.0


def test_p1_23_field_fairness_validator() -> None:
    """P1.2: 23-field manifest check + configuration vs execution vs comparison_ready separation."""
    base = {k: f"val_{k}" for k in REQUIRED_FAIRNESS_MANIFEST_FIELDS}
    m1 = {**base, "architecture_id": "single_agent", "task_ids": ["T1", "T2"], "executed_trials": 2}
    m2 = {
        **base,
        "architecture_id": "single_agent_parallel",
        "model_config": "parallel=True",
        "task_ids": ["T1", "T2"],
        "executed_trials": 2,
    }
    res_ok = validate_arm_comparison_fairness([m1, m2], experimental_variables={"model_config"}, min_paired_samples=2)
    assert res_ok["configuration_comparable"] is True
    assert res_ok["execution_comparable"] is True
    assert res_ok["comparison_ready"] is True

    # If arm 2 has 0 executed trials, configuration_comparable is True but execution_comparable & comparison_ready are False!
    m2_unrun = {**m2, "executed_trials": 0}
    res_unrun = validate_arm_comparison_fairness([m1, m2_unrun], experimental_variables={"model_config"})
    assert res_unrun["configuration_comparable"] is True
    assert res_unrun["execution_comparable"] is False
    assert res_unrun["comparison_ready"] is False

    # Missing required field fails configuration_comparable
    m2_missing = {k: v for k, v in m2.items() if k != "oracle_sha256"}
    res_miss = validate_arm_comparison_fairness([m1, m2_missing], experimental_variables={"model_config"})
    assert res_miss["configuration_comparable"] is False
    assert any("oracle_sha256" in x for x in res_miss["missing_fields"])


def test_telemetry_parallel_overlap_exclusion_and_cost_ledger_reconciliation() -> None:
    """Phase 2: Parallel spans NEVER summed into e2e; setup excluded; CostLedger reconciles with shared cost."""
    # Construct 2 overlapping parallel spans (0..100ms and 20..120ms) + 1 setup span (0..500ms)
    spans = [
        ExecutionSpan(
            run_id="R1", trial_id="T1", task_id="K1", episode_id="E1", incident_id=None, case_id=None,
            architecture_id="C", trace_id="TR1", span_id="S_SETUP", parent_span_id=None,
            component_id="world_setup", component_type="world_setup",
            start_monotonic_ns=0, end_monotonic_ns=500_000_000, duration_ms=500.0,
        ),
        ExecutionSpan(
            run_id="R1", trial_id="T1", task_id="K1", episode_id="E1", incident_id=None, case_id=None,
            architecture_id="C", trace_id="TR1", span_id="S_ROOT", parent_span_id=None,
            component_id="lead_agent", component_type="agent",
            start_monotonic_ns=1_000_000_000, end_monotonic_ns=1_120_000_000, duration_ms=120.0,
        ),
        ExecutionSpan(
            run_id="R1", trial_id="T1", task_id="K1", episode_id="E1", incident_id=None, case_id=None,
            architecture_id="C", trace_id="TR1", span_id="S_P1", parent_span_id="S_ROOT",
            component_id="b1_scheduler", component_type="tool",
            start_monotonic_ns=1_000_000_000, end_monotonic_ns=1_100_000_000, duration_ms=100.0,
        ),
        ExecutionSpan(
            run_id="R1", trial_id="T1", task_id="K1", episode_id="E1", incident_id=None, case_id=None,
            architecture_id="C", trace_id="TR1", span_id="S_P2", parent_span_id="S_ROOT",
            component_id="b1_scheduler", component_type="tool",
            start_monotonic_ns=1_020_000_000, end_monotonic_ns=1_120_000_000, duration_ms=100.0,
        ),
    ]
    lb = compute_latency_breakdown(spans)
    assert lb["setup_excluded_ms"] == 500.0
    assert lb["ai_end_to_end_ms"] == 120.0  # NOT 200ms and NOT 620ms!
    assert lb["sum_of_leaf_durations_ms"] == 200.0
    assert lb["parallel_overlap_ms"] == 80.0

    # CostLedger reconciliation: duplicate attempt_id deduplicated; shared cost NOT double-billed!
    ledger = CostLedger()
    a1 = PhysicalModelAttempt(
        attempt_id="ATT-1", agent_id="finance_agent", component_id="g1", task_id="T1",
        input_tokens=500, output_tokens=200, thinking_tokens=100, total_tokens=700,
        known_cost_usd=0.01, cost_status="MEASURED", task_succeeded=True,
    )
    a2_shared = PhysicalModelAttempt(
        attempt_id="ATT-2", agent_id="lead_agent", component_id="g1", task_id="T1",
        input_tokens=400, output_tokens=100, total_tokens=500,
        known_cost_usd=0.005, cost_status="MEASURED", shared_consumers=["lead_agent", "finance_agent"],
    )
    a3_retry_fail = PhysicalModelAttempt(
        attempt_id="ATT-3", agent_id="finance_agent", component_id="g1", task_id="T2",
        retry_count=1, outcome="TIMEOUT", known_cost_usd=0.004, cost_status="MEASURED", task_succeeded=False,
    )
    ledger.record(a1)
    ledger.record(a1)  # Duplicate physical attempt -> must be deduplicated!
    ledger.record(a2_shared)
    ledger.record(a3_retry_fail)
    summary = ledger.summarize(successful_task_count=1)
    assert summary["physical_attempt_count"] == 3
    assert summary["total_accounted_cost_usd"] == 0.019
    assert summary["shared_cost_usd"] == 0.005
    assert summary["retry_cost_usd"] == 0.004
    assert summary["failed_task_cost_usd"] == 0.004
    assert summary["reconciliation"]["reconciled"] is True


def test_component_inventory_ablation_and_budget_guard() -> None:
    """Verify 20-component inventory, 10-ablation registry, paired bootstrap CI & LiveBudgetGuard."""
    assert len(COMPONENT_INVENTORY) == 20
    audit = audit_component_inventory()
    assert len(audit) == 20
    by_id = {c["component_id"]: c for c in audit}
    assert by_id["finance_agent"]["exists_in_source"] is True
    assert by_id["critic_agent"]["executable_status"] == "DISABLED_NOT_EXECUTABLE"

    assert len(ABLATION_REGISTRY) == 10
    d_bad = compute_ablation_delta(
        baseline_latency_ms=100.0, improved_latency_ms=50.0,
        baseline_tokens=1000.0, improved_tokens=500.0,
        baseline_cost_usd=0.02, improved_cost_usd=0.01,
        baseline_tool_calls=3.0, improved_tool_calls=2.0,
        baseline_accuracy=0.8, improved_accuracy=0.8,
        improved_unsafe_effects=1,
    )
    assert d_bad["speedup"] == 2.0
    assert d_bad["optimization_accepted"] is False  # Safety violation blocks acceptance!

    ci = compute_paired_bootstrap_ci([10.0, 12.0, 8.0, 14.0], root_groups=["RG1", "RG1", "RG2", "RG2"])
    assert ci["n_pairs"] == 4 and ci["n_root_groups"] == 2 and ci["ci_95_low"] > 0

    # Per-agent quality evaluator (Risk Agent precision/recall/F1)
    rq = evaluate_agent_quality(
        "risk_agent",
        [
            {"predicted_risk": True, "actual_risk": True},
            {"predicted_risk": False, "actual_risk": False},
        ],
    )
    assert rq["metrics"]["f1"] == 1.0

    # LiveBudgetGuard enforces cap and does not reset
    guard = LiveBudgetGuard(max_model_calls=1, max_cost_usd=0.05)
    guard.check_before_call(reserve_cost_usd=0.01)
    guard.settle_call(input_tokens=100, output_tokens=50, total_tokens=150, actual_cost_usd=0.01)
    with pytest.raises(BudgetLimitExceededError):
        guard.check_before_call(reserve_cost_usd=0.01)

    # SpanCollector records monotonic non-negative durations
    sc = SpanCollector(run_id="R", trial_id="T", task_id="K", architecture_id="A")
    with sc.span(component_id="lead_agent", component_type="agent", operation="test"):
        time.sleep(0.002)
    assert len(sc.spans) == 1 and sc.spans[0].duration_ms > 0.0
