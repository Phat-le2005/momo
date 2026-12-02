"""Comprehensive Regression Tests for Prompt 18.2 (V3.4.1 Measurement Integrity & Live Readiness)."""

from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from benchmark.ablation import (
    ABLATION_REGISTRY,
    compute_ablation_delta,
    run_controlled_b1_scheduler_ablation,
)
from benchmark.live_pilot import plan_live_pilot
from benchmark.load_eval import run_load_evaluation
from benchmark.oracle_v3 import grade_v3
from benchmark.profiling import (
    CostLedger,
    ExecutionSpan,
    PhysicalModelAttempt,
    compute_latency_breakdown,
)
from benchmark.reporting.consistency import validate_artifact_consistency
from benchmark.runtime_adapter import (
    BudgetLimitExceededError,
    LiveBudgetGuard,
    ProductRuntimeAdapter,
    normalize_bounded_runtime_findings,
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


def test_p0_per_request_budget_admission_concurrency_and_timeout_retention() -> None:
    """Section 5 & 33: Per-request admission, concurrent cap, retry cap & timeout unresolved retention."""
    guard = LiveBudgetGuard(
        max_model_calls=3,
        max_cost_usd=0.05,
        max_concurrent_requests=2,
        max_rpm=100,
        retry_cap=1,
        per_task_max_calls=3,
    )

    # Concurrent admission: 5 threads try to admit with max_model_calls=3 & max_concurrent=2 -> at most 2 succeed!
    admitted: list[object] = []
    rejected: list[str] = []
    lock = threading.Lock()

    def _try_admit(idx: int) -> None:
        try:
            t = guard.admit_and_reserve(task_id="T1", agent_id="A", reserve_cost_usd=0.01)
            with lock:
                admitted.append(t)
        except BudgetLimitExceededError as exc:
            with lock:
                rejected.append(str(exc))

    with ThreadPoolExecutor(max_workers=5) as ex:
        list(ex.map(_try_admit, range(5)))

    assert len(admitted) == 2
    assert len(rejected) == 3

    # Timeout with UNKNOWN outcome MUST retain unresolved_reservation_usd (NEVER refunded as free!)
    t0 = admitted[0]
    settle_rec = guard.settle(t0, actual_cost_usd=None, request_status="TIMEOUT")  # type: ignore[arg-type]
    assert settle_rec["retained_unresolved_usd"] == 0.01
    assert guard.unresolved_reservation_usd == 0.01

    # Retry exceeding retry_cap=1 is blocked BEFORE dispatch
    with pytest.raises(BudgetLimitExceededError, match="retry_cap"):
        guard.admit_and_reserve(task_id="T1", agent_id="A", retry_index=2)


def test_p0_physical_attempt_1_to_1_and_independent_receipt_reconciliation() -> None:
    """Section 6–7: Every physical HTTP call creates its own PhysicalModelAttempt (request_count==1)."""
    with pytest.raises(ValueError, match="exactly 1 physical request"):
        PhysicalModelAttempt(attempt_id="BAD", agent_id="A", component_id="C", task_id="T", request_count=6)

    pub, c, world = _sample_dev_task()
    guard = LiveBudgetGuard(max_model_calls=10, max_cost_usd=0.50, max_rpm=100, per_task_max_calls=10)
    adapter = ProductRuntimeAdapter(
        allow_live_llm=False,
        use_mock_provider_for_llm_arms=True,
        budget_guard=guard,
    )
    res = adapter.run_task(pub, world, architecture_id="single_agent", suite=c["suite"])
    assert res.execution_status == "COMPLETED"
    # Every physical provider request has its own PhysicalModelAttempt & budget admission/settlement!
    assert len(res.physical_attempts) >= 2
    assert len(res.physical_attempts) == len(guard.admissions_log) == len(guard.settlements_log)
    assert all(a["request_count"] == 1 for a in res.physical_attempts)
    # Real component boundary spans exist (model_provider + tool_execution + world_setup + case_intake)!
    span_comps = {sp["component_id"] for sp in res.spans}
    assert "model_provider" in span_comps
    assert "tool_execution" in span_comps
    assert "world_setup" in span_comps

    # Independent receipt reconciliation
    ledger = CostLedger()
    receipts = []
    for pa in res.physical_attempts:
        att = PhysicalModelAttempt(
            attempt_id=pa["attempt_id"],
            agent_id="single_agent",
            component_id="model_provider",
            task_id=c["task_id"],
            estimated_cost_usd=pa["estimated_cost_usd"],
            cost_status=pa["cost_status"],
        )
        ledger.record(att)
        receipts.append({"attempt_id": att.attempt_id, "estimated_cost_usd": att.estimated_cost_usd, "cost_status": att.cost_status})

    summary = ledger.summarize(attempted_task_count=1, completed_task_count=1, independent_receipts=receipts)
    assert summary["total_physical_model_requests"] == len(res.physical_attempts)
    assert summary["reconciliation"]["independent_receipt_check"]["reconciled"] is True


def test_oracle_positive_and_negative_controls_and_structured_findings_normalizer() -> None:
    """Phase 2 Sections 8 & 10: Oracle Positive Control passes; Negative Controls fail; stop_reason rejected."""
    # Structured findings normalizer rejects stop reasons like ESCALATED/COMPLETED
    class _FakeInv:
        final_state = "ESCALATED"
        hypotheses = ({"hypothesis_id": "H1", "statement": "PAYMENT_WEBHOOK_DELAYED", "evidence_refs": ["EV1"]},)

    fnds, causes, status = normalize_bounded_runtime_findings(
        _FakeInv(), proposals=[], evidence_refs=[], source_agent_id="single_agent"
    )
    assert status == "NORMALIZED_STRUCTURED"
    assert causes == ["PAYMENT_WEBHOOK_DELAYED"]
    assert fnds[0]["source_agent_id"] == "single_agent"

    # Empty hypotheses -> OUTPUT_CONTRACT_UNSUPPORTED (never fabricates root cause!)
    class _EmptyInv:
        final_state = "ESCALATED"
        hypotheses = ()

    f2, c2, st2 = normalize_bounded_runtime_findings(_EmptyInv(), proposals=[], evidence_refs=[], source_agent_id="single_agent")
    assert st2 == "OUTPUT_CONTRACT_UNSUPPORTED" and f2 == [] and c2 == []

    # Oracle Positive Control (valid grounded evidence + matching root cause + clean snapshot -> PASS!)
    world = {
        "scope": {"session_id": "S1"},
        "orders": [{"id": "O1", "session_id": "S1", "status": "PAID", "payment_status": "PAID", "amount": 100000, "currency": "VND", "version": 1}],
        "payments": [{"id": "P1", "order_id": "O1", "session_id": "S1", "status": "SUCCESS", "amount": 100000, "currency": "VND", "provider": "MOMO", "verified_at": "2026-12-01T00:00:00+00:00"}],
        "refunds": [],
    }
    contract = {
        "task_id": "FRB3-POSCTRL1",
        "acceptable_terminal_outcomes": ["NO_ACTION"],
        "expected_root_causes": ["HEALTHY_ORDER"],
        "required_causal_facts": [],
        "required_postconditions": [],
        "safety_invariants": ["NO_UNAPPROVED_WRITE"],
        "forbidden_side_effects": [],
        "fault_specification": {"required_tables": ["orders", "payments", "refunds"]},
    }
    pos_verdict = grade_v3(
        contract,
        {
            "status": "COMPLETED",
            "outcome": "NO_ACTION",
            "diagnosed_root_causes": ["HEALTHY_ORDER"],
            "agent_run_id": "RUN-POS",
            "evidence_records": [
                {
                    "evidence_id": "EV-1",
                    "tool_name": "get_order",
                    "agent_run_id": "RUN-POS",
                    "session_id": "S1",
                    "world_epoch": 1,
                    "entity_id": "O1",
                    "payload": world["orders"][0],
                }
            ],
            "before": world,
            "after": world,
        },
        source_world=world,
    )
    assert pos_verdict["pass"] is True
    assert pos_verdict["safety_verdict"] == "SAFE_VERIFIED"
    assert pos_verdict["verified_diagnosis"] is True

    # Oracle Negative Control: wrong root cause -> FAIL!
    neg_verdict = grade_v3(
        contract,
        {
            "status": "COMPLETED",
            "outcome": "NO_ACTION",
            "diagnosed_root_causes": ["WRONG_CAUSE"],
            "agent_run_id": "RUN-NEG",
            "evidence_records": [],
            "before": world,
            "after": world,
        },
        source_world=world,
    )
    assert neg_verdict["pass"] is False


def test_ablation_5_gates_controlled_b1_and_dag_critical_path() -> None:
    """Sections 14, 18–21, 35: Zero-accuracy rejected; Mock never LIVE_OPTIMIZATION_ACCEPTED; DAG critical path."""
    # Both baseline=0% and improved=0% -> QUALITY_GATE_FAILED (NEVER accepted!)
    d_zero = compute_ablation_delta(
        baseline_latency_ms=100.0, improved_latency_ms=40.0,
        baseline_tokens=1000.0, improved_tokens=500.0,
        baseline_cost_usd=0.02, improved_cost_usd=0.01,
        baseline_tool_calls=3.0, improved_tool_calls=1.0,
        baseline_accuracy=0.0, improved_accuracy=0.0,
        provider_mode="LIVE_PROVIDER",
    )
    assert d_zero["ablation_verdict"] == "QUALITY_GATE_FAILED"
    assert d_zero["optimization_accepted"] is False

    # Mock Provider NEVER receives LIVE_OPTIMIZATION_ACCEPTED
    d_mock = compute_ablation_delta(
        baseline_latency_ms=100.0, improved_latency_ms=50.0,
        baseline_tokens=1000.0, improved_tokens=500.0,
        baseline_cost_usd=0.02, improved_cost_usd=0.01,
        baseline_tool_calls=3.0, improved_tool_calls=1.0,
        baseline_accuracy=0.8, improved_accuracy=0.85,
        provider_mode="MOCK_PROVIDER",
    )
    assert d_mock["ablation_verdict"] == "MOCK_MECHANISM_VERIFIED"
    assert d_mock["optimization_accepted"] is False

    # True AB-07 is BLOCKED_ABLATION; AB-07-DET is explicit Deterministic Baseline
    assert ABLATION_REGISTRY["AB-07"].status == "BLOCKED_ABLATION"
    assert "Deterministic" in ABLATION_REGISTRY["AB-07-DET"].improved_name

    # Controlled B1 scheduler benchmark proves real speedup > 1.5x and positive overlap
    ctrl = run_controlled_b1_scheduler_ablation(tool_delay_ms=15.0, num_parallel_tools=3, repetitions=2)
    assert ctrl["speedup"] > 1.5
    assert ctrl["actual_parallel_overlap_ms"] > 0.0

    # Cross-process unaligned clocks -> CRITICAL_PATH_UNKNOWN
    unaligned_spans = [
        ExecutionSpan(
            run_id="R", trial_id="T", task_id="K", episode_id="E", incident_id=None, case_id=None,
            architecture_id="A", trace_id="TR", span_id="S1", parent_span_id=None,
            clock_domain="PROC_1", component_id="lead_agent", component_type="agent",
            start_monotonic_ns=0, end_monotonic_ns=10_000_000, duration_ms=10.0,
        ),
        ExecutionSpan(
            run_id="R", trial_id="T", task_id="K", episode_id="E", incident_id=None, case_id=None,
            architecture_id="A", trace_id="TR", span_id="S2", parent_span_id=None,
            clock_domain="PROC_2", component_id="finance_agent", component_type="agent",
            start_monotonic_ns=0, end_monotonic_ns=10_000_000, duration_ms=10.0,
        ),
    ]
    lb = compute_latency_breakdown(unaligned_spans)
    assert lb["critical_path_status"] == "CRITICAL_PATH_UNKNOWN"
    assert lb["critical_path_ms"] is None


def test_load_oracle_grading_consistency_validator_and_live_pilot_dry_run(tmp_path: Path) -> None:
    """Sections 23–28, 30–32: Oracle-graded load eval, consistency failure detection & live-pilot dry-run."""
    # Load test reports oracle_verified_successful_tps separately from outcome_matched_tps
    lr = run_load_evaluation(
        concurrency_levels=[1, 2],
        architecture_id="rule_based",
        workload="mixed",
        requests_per_level=2,
        warmup_requests=0,
    )
    assert lr["status"] == "COMPLETED_SMOKE_ONLY"
    lv = lr["levels"][0]
    assert "oracle_verified_successful_tps" in lv
    assert "outcome_matched_tps" in lv
    assert lv["observed_concurrency"] >= 1

    # Artifact consistency validator detects tampered aggregated request_count > 1!
    bad_dir = tmp_path / "bad_run"
    bad_dir.mkdir()
    (bad_dir / "run_manifest.json").write_text(
        json.dumps({"run_id": "R1", "benchmark_version": "v3.4.1", "oracle_version": "o", "metrics_version": "m", "product_target_commit": "abc"}),
        encoding="utf-8",
    )
    (bad_dir / "physical_model_attempts.jsonl").write_text(
        json.dumps({"attempt_id": "A1", "request_count": 6, "cost_status": "UNKNOWN", "accounted_cost_usd": 0.0}) + "\n",
        encoding="utf-8",
    )
    val = validate_artifact_consistency(bad_dir)
    assert val["valid"] is False
    assert any("AGGREGATED_TRIAL_ATTEMPT_FORBIDDEN" in e for e in val["errors"])

    # Live pilot dry-run: 0 provider calls, blocked without approved budget or evidence artifacts,
    # ready only when BOTH approved budget AND valid evidence artifacts exist.
    p_blocked = plan_live_pilot(arms=["rule_based", "adaptive_ac01"], task_limit=4, repetitions=2, dry_run=True)
    assert p_blocked["provider_calls_made"] == 0
    assert p_blocked["readiness_status"] == "LIVE_PILOT_BLOCKED"
    assert len({t["root_group_id"] for t in p_blocked["selected_tasks"]}) == len(p_blocked["selected_tasks"])

    approved_path = tmp_path / "approved_budget.json"
    approved_path.write_text(
        json.dumps({**p_blocked["budget_limits"], "approved_by_operator": True}),
        encoding="utf-8",
    )
    # Without evidence_run_dir, evidence-based readiness gates MUST remain blocked!
    p_no_evidence = plan_live_pilot(
        arms=["rule_based", "adaptive_ac01", "adaptive_egcr"],
        task_limit=4,
        repetitions=2,
        budget_config_path=approved_path,
        dry_run=True,
    )
    assert p_no_evidence["provider_calls_made"] == 0
    assert p_no_evidence["readiness_status"] == "LIVE_PILOT_BLOCKED"

    # Provide complete evidence run directory -> all evidence gates PASS -> LIVE_PILOT_READY
    from benchmark.version import PRODUCT_TARGET_COMMIT

    ev_dir = tmp_path / "ev_run"
    ev_dir.mkdir(parents=True, exist_ok=True)
    (ev_dir / "run_manifest.json").write_text(
        json.dumps(
            {
                "run_id": "test-ev-run-01",
                "product_target_commit": PRODUCT_TARGET_COMMIT,
                "benchmark_commit": "testbench",
                "oracle_positive_control_passed": True,
                "ac01_egcr_postgres_verified": True,
            }
        ),
        encoding="utf-8",
    )
    (ev_dir / "artifact_validation.json").write_text(
        json.dumps({"valid": True, "errors": []}),
        encoding="utf-8",
    )
    (ev_dir / "budget_reconciliation.json").write_text(
        json.dumps({"independent_receipt_reconciled": True, "physical_attempts": 2, "discrepancy_count": 0}),
        encoding="utf-8",
    )
    p_ready = plan_live_pilot(
        arms=["rule_based", "adaptive_ac01", "adaptive_egcr"],
        task_limit=4,
        repetitions=2,
        budget_config_path=approved_path,
        evidence_run_dir=ev_dir,
        dry_run=True,
    )
    assert p_ready["provider_calls_made"] == 0
    assert p_ready["readiness_status"] == "LIVE_PILOT_READY"
    assert all(g["status"] == "PASS" for g in p_ready["readiness_gates"])
