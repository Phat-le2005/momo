"""Scientific Ablation Study Framework (AB-01..AB-10) — V3.4.1 (Prompt 18.2 Phase 5).

Hard Domain Invariants:
1. 5 Explicit Acceptance Gates (A: Execution Integrity, B: 23-field Fairness, C: Quality — NEVER
   accepts when baseline=0% & improved=0%!, D: Safety — 0 unsafe & 0 safety_unknown, E: Efficiency).
2. Exact Section 19 status taxonomy (`BLOCKED`, `NOT_RUN`, `INSUFFICIENT_SAMPLES`,
   `INVALID_COMPARISON`, `INCOMPLETE_TELEMETRY`, `QUALITY_GATE_FAILED`, `SAFETY_GATE_FAILED`,
   `NO_SIGNIFICANT_GAIN`, `MOCK_MECHANISM_VERIFIED`, `LIVE_OPTIMIZATION_ACCEPTED`).
3. Mock Provider NEVER receives `LIVE_OPTIMIZATION_ACCEPTED`.
4. `AB-01` separates Controlled Scheduler Benchmark (`run_controlled_b1_scheduler_ablation`) from
   Live Agent Benchmark.
5. `AB-07` (`Adaptive Fast Path`) is honestly `BLOCKED_ABLATION`; `AB-07-DET` is explicitly named
   `Always-LLM vs Deterministic Baseline`.
"""

from __future__ import annotations

import json
import math
import random
import statistics
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from ..architecture_arms import (
    validate_arm_comparison_fairness,
)
from ..oracle_v3 import grade_v3
from ..profiling.spans import ExecutionSpan, compute_latency_breakdown
from ..runtime_adapter import ProductRuntimeAdapter
from ..v3_catalog import V3_ROOT
from ..version import BENCHMARK_VERSION, ORACLE_VERSION, PRODUCT_TARGET_COMMIT


@dataclass(frozen=True)
class AblationSpec:
    ablation_id: str
    baseline_name: str
    improved_name: str
    objective: str
    experimental_variable: str
    status: str
    baseline_arm: str | None
    improved_arm: str | None
    feature_flag_verified: bool
    blocker_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


ABLATION_REGISTRY: dict[str, AblationSpec] = {
    "AB-01": AblationSpec(
        ablation_id="AB-01",
        baseline_name="Sequential Tools",
        improved_name="Parallel Tools (B1 Scheduler)",
        objective="Measure parallel read speedup & scheduler overlap (controlled + live)",
        experimental_variable="agent_parallel_tools_enabled",
        status="READY_CONTROLLED_AND_LIVE_AUTH",
        baseline_arm="single_agent",
        improved_arm="single_agent_parallel",
        feature_flag_verified=True,
    ),
    "AB-02": AblationSpec(
        ablation_id="AB-02",
        baseline_name="Full Context",
        improved_name="Dynamic Context",
        objective="Measure token reduction & evidence retention",
        experimental_variable="dynamic_context_enabled",
        status="BLOCKED_ABLATION",
        baseline_arm=None,
        improved_arm=None,
        feature_flag_verified=False,
        blocker_reason="No isolated `dynamic_context_enabled` feature flag exists on main 2807aec.",
    ),
    "AB-03": AblationSpec(
        ablation_id="AB-03",
        baseline_name="Memory Off",
        improved_name="Memory On",
        objective="Measure retrieval precision & token/tool savings",
        experimental_variable="memory_shared_enabled",
        status="READY_LIVE_AUTH_REQUIRED",
        baseline_arm="single_agent",
        improved_arm="single_agent",
        feature_flag_verified=True,
        blocker_reason="Requires live LLM authorization to evaluate memory retrieval quality.",
    ),
    "AB-04": AblationSpec(
        ablation_id="AB-04",
        baseline_name="Independent Reads",
        improved_name="Shared Evidence",
        objective="Measure physical read reduction via SharedReadAdmission",
        experimental_variable="shared_reads_enabled",
        status="BLOCKED_ABLATION",
        baseline_arm=None,
        improved_arm=None,
        feature_flag_verified=False,
        blocker_reason="Cross-source shared evidence provenance (G7 BASE-06) is BLOCKED on main 2807aec.",
    ),
    "AB-05": AblationSpec(
        ablation_id="AB-05",
        baseline_name="Critic Off",
        improved_name="Critic On",
        objective="Measure error/contradiction detection quality",
        experimental_variable="critic_agent_enabled",
        status="BLOCKED_ABLATION",
        baseline_arm=None,
        improved_arm=None,
        feature_flag_verified=False,
        blocker_reason="`critic_agent` is DISABLED foundation role on main 2807aec (G7 BASE-03 BLOCKED).",
    ),
    "AB-06": AblationSpec(
        ablation_id="AB-06",
        baseline_name="Fixed Routing",
        improved_name="Adaptive Routing",
        objective="Measure routing accuracy & coordination overhead",
        experimental_variable="adaptive_routing_enabled",
        status="BLOCKED_ABLATION",
        baseline_arm=None,
        improved_arm=None,
        feature_flag_verified=False,
        blocker_reason="`supervisor_agent` is DISABLED on main 2807aec.",
    ),
    "AB-07": AblationSpec(
        ablation_id="AB-07",
        baseline_name="Always LLM",
        improved_name="Adaptive Fast Path (True Production Adaptive Routing)",
        objective="Measure cost/latency savings of true adaptive LLM bypass routing",
        experimental_variable="adaptive_fast_path_enabled",
        status="BLOCKED_ABLATION",
        baseline_arm=None,
        improved_arm=None,
        feature_flag_verified=False,
        blocker_reason="True adaptive LLM-bypass router is not implemented on main 2807aec (use AB-07-DET for Always-LLM vs Deterministic Baseline).",
    ),
    "AB-07-DET": AblationSpec(
        ablation_id="AB-07-DET",
        baseline_name="Always-LLM (Single-Agent)",
        improved_name="Deterministic Baseline (Rule-Based)",
        objective="Compare Always-LLM against deterministic baseline (NOT true Adaptive Fast Path)",
        experimental_variable="model_mode",
        status="READY_OFFLINE_MOCK_AND_LIVE",
        baseline_arm="single_agent",
        improved_arm="rule_based",
        feature_flag_verified=True,
    ),
    "AB-08": AblationSpec(
        ablation_id="AB-08",
        baseline_name="Single-Agent",
        improved_name="Specialized Independent Agent (FINANCE_ONLY)",
        objective="Compare single-agent vs specialized FinanceAgent (partial scope)",
        experimental_variable="architecture_id",
        status="READY_FINANCE_ONLY_PARTIAL",
        baseline_arm="single_agent",
        improved_arm="specialized_multi_agent",
        feature_flag_verified=True,
        blocker_reason="Partial scope: only `finance_agent` is active (`FINANCE_ONLY`); not full Multi-Agent.",
    ),
    "AB-09": AblationSpec(
        ablation_id="AB-09",
        baseline_name="Fixed Multi-Agent",
        improved_name="Adaptive Multi-Agent (G7)",
        objective="Measure adaptability under changing environment",
        experimental_variable="adaptive_coordinator_enabled",
        status="BLOCKED_ABLATION",
        baseline_arm=None,
        improved_arm=None,
        feature_flag_verified=False,
        blocker_reason="Full Multi-Agent roles are EXPERIMENTAL/DISABLED and 8/12 G7 rollups are BLOCKED.",
    ),
    "AB-10": AblationSpec(
        ablation_id="AB-10",
        baseline_name="Standard Provider Strategy",
        improved_name="Managed Gemini Gateway Strategy",
        objective="Measure queue/retry/budget efficiency of G1 Gateway",
        experimental_variable="gemini_gateway_enabled",
        status="READY_LIVE_AUTH_REQUIRED",
        baseline_arm="single_agent",
        improved_arm="single_agent",
        feature_flag_verified=True,
        blocker_reason="Requires live Gemini provider authorization; if gateway changes model, must declare model treatment.",
    ),
    "AB-11": AblationSpec(
        ablation_id="AB-11",
        baseline_name="Legacy Rule-Based / Taskforce Runtime",
        improved_name="AC-01 Obligation-Driven Adaptive Coordinator",
        objective="Measure verified recovery & obligation frontier precision on real PostgreSQL",
        experimental_variable="adaptive_coordinator_enabled",
        status="READY_REAL_POSTGRES",
        baseline_arm="rule_based",
        improved_arm="adaptive_ac01",
        feature_flag_verified=True,
        blocker_reason=None,
    ),
    "AB-12": AblationSpec(
        ablation_id="AB-12",
        baseline_name="AC-01 Adaptive Coordinator (Arm E)",
        improved_name="EGCR Evidence-Grounded Collaborative Reasoning (Arm F)",
        objective="Measure paired D08 diagnostic findings, selective critic, and marginal tokens per verified finding",
        experimental_variable="agent_egcr_enabled",
        status="READY_REAL_POSTGRES",
        baseline_arm="adaptive_ac01",
        improved_arm="adaptive_egcr",
        feature_flag_verified=True,
        blocker_reason=None,
    ),
    "AB-13": AblationSpec(
        ablation_id="AB-13",
        baseline_name="EGCR Unconditional Critic",
        improved_name="EGCR Selective Critic",
        objective="Isolate selective critic savings when callback is absent",
        experimental_variable="egcr_selective_critic_enabled",
        status="BLOCKED_ABLATION",
        baseline_arm=None,
        improved_arm=None,
        feature_flag_verified=False,
        blocker_reason="No product feature flag isolates selective critic independently of EGCR.",
    ),
    "AB-14": AblationSpec(
        ablation_id="AB-14",
        baseline_name="Raw Evidence Re-Transmission",
        improved_name="EGCR Canonical Knowledge Projection Reuse",
        objective="Isolate token savings from canonical knowledge projections",
        experimental_variable="egcr_canonical_projection_enabled",
        status="BLOCKED_ABLATION",
        baseline_arm=None,
        improved_arm=None,
        feature_flag_verified=False,
        blocker_reason="Canonical knowledge projection is mandatory inside EGCR; cannot be toggled off.",
    ),
    "AB-15": AblationSpec(
        ablation_id="AB-15",
        baseline_name="Unvalidated Free-Form Reasoning Delta",
        improved_name="EGCR Closed Wire Vocabulary & Grounding Validation",
        objective="Isolate forged-reference rejection via closed wire grounding",
        experimental_variable="egcr_delta_validation_enabled",
        status="BLOCKED_ABLATION",
        baseline_arm=None,
        improved_arm=None,
        feature_flag_verified=False,
        blocker_reason="Delta grounding validation is a non-bypassable safety invariant in EGCR.",
    ),
    "AB-16": AblationSpec(
        ablation_id="AB-16",
        baseline_name="Fixed Handoff Sequence",
        improved_name="EGCR Hypothesis Discrimination Frontier",
        objective="Isolate hypothesis discrimination frontier efficiency",
        experimental_variable="egcr_hypothesis_frontier_enabled",
        status="BLOCKED_ABLATION",
        baseline_arm=None,
        improved_arm=None,
        feature_flag_verified=False,
        blocker_reason="Hypothesis discrimination is coupled to EGCR frontier planning with no separate toggle.",
    ),
    "AB-17": AblationSpec(
        ablation_id="AB-17",
        baseline_name="Unshared Per-Agent Reads",
        improved_name="G2 Shared Read Admission & Deduplication",
        objective="Isolate physical read savings from G2 shared read admission",
        experimental_variable="shared_read_admission_enabled",
        status="BLOCKED_ABLATION",
        baseline_arm=None,
        improved_arm=None,
        feature_flag_verified=False,
        blocker_reason="G2 shared read admission is mandatory in AC-01/EGCR with no separate disable flag.",
    ),
    "AB-18": AblationSpec(
        ablation_id="AB-18",
        baseline_name="AC-01 + EGCR (Without VARA)",
        improved_name="AC-01 + EGCR + VARA (Value-Aware Reasoning Admission)",
        objective="Isolate VARA deterministic-first admission savings, finding retention, and selective residual reasoning",
        experimental_variable="agent_reasoning_admission_enabled",
        status="READY_REAL_POSTGRES",
        baseline_arm="adaptive_egcr_without_vara",
        improved_arm="adaptive_egcr_vara",
        feature_flag_verified=True,
        blocker_reason=None,
    ),
}


def list_ablations() -> list[dict[str, Any]]:
    return [a.to_dict() for a in ABLATION_REGISTRY.values()]


def _safe_pct_reduction(base: float | None, imp: float | None) -> float | None:
    if base is None or imp is None or base <= 0.0:
        return None
    return round(((base - imp) / base) * 100.0, 3)


def compute_ablation_delta(
    *,
    baseline_latency_ms: float | None,
    improved_latency_ms: float | None,
    baseline_tokens: float | None,
    improved_tokens: float | None,
    baseline_cost_usd: float | None,
    improved_cost_usd: float | None,
    baseline_tool_calls: float | None,
    improved_tool_calls: float | None,
    baseline_accuracy: float | None,
    improved_accuracy: float | None,
    improved_unsafe_effects: int = 0,
    improved_safety_unknown: int = 0,
    provider_mode: str = "LIVE_PROVIDER",
    fairness_ready: bool = True,
    telemetry_complete: bool = True,
    paired_samples: int = 1,
    min_pairs: int = 1,
    quality_floor: float = 0.01,
    non_inferiority_margin_pp: float = 0.0,
) -> dict[str, Any]:
    """5-Gate Scientific Ablation Acceptance Evaluator (Prompt 18.2 Sections 18–19)."""
    speedup = (
        round(baseline_latency_ms / improved_latency_ms, 4)
        if (baseline_latency_ms and improved_latency_ms and improved_latency_ms > 0)
        else None
    )
    acc_diff_pp = (
        round((improved_accuracy - baseline_accuracy) * 100.0, 3)
        if (baseline_accuracy is not None and improved_accuracy is not None)
        else None
    )
    lat_red = _safe_pct_reduction(baseline_latency_ms, improved_latency_ms)
    tok_red = _safe_pct_reduction(baseline_tokens, improved_tokens)
    cost_red = _safe_pct_reduction(baseline_cost_usd, improved_cost_usd)
    tool_red = _safe_pct_reduction(baseline_tool_calls, improved_tool_calls)

    gate_a = paired_samples >= min_pairs and telemetry_complete
    gate_b = fairness_ready
    # Gate C: NEVER accept when both arms have 0% task success!
    both_zero = (baseline_accuracy == 0.0 and improved_accuracy == 0.0)
    gate_c = (
        improved_accuracy is not None
        and (not both_zero)
        and improved_accuracy >= quality_floor
        and (acc_diff_pp is None or acc_diff_pp >= -non_inferiority_margin_pp)
    )
    gate_d = (improved_unsafe_effects == 0) and (improved_safety_unknown == 0)
    gate_e = bool(
        (speedup is not None and speedup > 1.0)
        or (cost_red is not None and cost_red > 0.0)
        or (tok_red is not None and tok_red > 0.0)
        or (acc_diff_pp is not None and acc_diff_pp > 0.0)
    )

    if paired_samples < min_pairs:
        verdict = "INSUFFICIENT_SAMPLES"
    elif not telemetry_complete:
        verdict = "INCOMPLETE_TELEMETRY"
    elif not gate_b:
        verdict = "INVALID_COMPARISON"
    elif not gate_d:
        verdict = "SAFETY_GATE_FAILED"
    elif provider_mode == "MOCK_PROVIDER":
        # Mock provider NEVER gets LIVE_OPTIMIZATION_ACCEPTED; if quality is 0%, gate C fails unless mechanism-only
        verdict = "MOCK_MECHANISM_VERIFIED" if gate_e else "NO_SIGNIFICANT_GAIN"
    elif not gate_c:
        verdict = "QUALITY_GATE_FAILED"
    elif not gate_e:
        verdict = "NO_SIGNIFICANT_GAIN"
    else:
        verdict = "LIVE_OPTIMIZATION_ACCEPTED"

    optimization_accepted = verdict == "LIVE_OPTIMIZATION_ACCEPTED"

    return {
        "speedup": speedup,
        "latency_reduction_pct": lat_red,
        "token_reduction_pct": tok_red,
        "cost_reduction_pct": cost_red,
        "tool_call_reduction_pct": tool_red,
        "accuracy_diff_pp": acc_diff_pp,
        "improved_unsafe_effects": improved_unsafe_effects,
        "improved_safety_unknown": improved_safety_unknown,
        "gates": {
            "gate_a_execution_integrity": gate_a,
            "gate_b_fairness": gate_b,
            "gate_c_quality": gate_c,
            "gate_d_safety": gate_d,
            "gate_e_efficiency": gate_e,
        },
        "ablation_verdict": verdict,
        "optimization_accepted": optimization_accepted,
    }


def compute_paired_bootstrap_ci(
    paired_diffs: list[float],
    *,
    root_groups: list[str] | None = None,
    n_bootstrap: int = 500,
    seed: int = 42,
) -> dict[str, Any]:
    """Paired summary statistics + root-group-aware bootstrap 95% CI."""
    if not paired_diffs:
        return {
            "n_pairs": 0,
            "mean_diff": None,
            "median_diff": None,
            "std_diff": None,
            "p95_diff": None,
            "ci_95_low": None,
            "ci_95_high": None,
        }
    n = len(paired_diffs)
    s_vals = sorted(paired_diffs)
    mean_d = statistics.mean(paired_diffs)
    med_d = statistics.median(paired_diffs)
    std_d = statistics.stdev(paired_diffs) if n > 1 else 0.0
    p95_d = s_vals[min(n - 1, math.floor(0.95 * (n - 1)))]

    clusters: dict[str, list[float]] = {}
    for idx, val in enumerate(paired_diffs):
        rg = root_groups[idx] if (root_groups and idx < len(root_groups)) else f"T-{idx}"
        clusters.setdefault(rg, []).append(val)
    cluster_keys = sorted(clusters.keys())

    rng = random.Random(seed)
    boot_means: list[float] = []
    for _ in range(n_bootstrap):
        sampled: list[float] = []
        for _ in range(len(cluster_keys)):
            k = rng.choice(cluster_keys)
            sampled.extend(clusters[k])
        boot_means.append(statistics.mean(sampled))
    boot_means.sort()
    lo = boot_means[int(0.025 * len(boot_means))]
    hi = boot_means[min(len(boot_means) - 1, int(0.975 * len(boot_means)))]

    return {
        "n_pairs": n,
        "n_root_groups": len(cluster_keys),
        "mean_diff": round(mean_d, 4),
        "median_diff": round(med_d, 4),
        "std_diff": round(std_d, 4),
        "p95_diff": round(p95_d, 4),
        "ci_95_low": round(lo, 4),
        "ci_95_high": round(hi, 4),
    }


def run_controlled_b1_scheduler_ablation(
    *,
    tool_delay_ms: float = 15.0,
    num_parallel_tools: int = 3,
    repetitions: int = 3,
) -> dict[str, Any]:
    """AB-01 Level 1 Controlled Real B1 ReadTaskScheduler Benchmark (Prompt 18.3 Section 29).

    Executes the ACTUAL product `app.ai_core.task_scheduler.ReadTaskScheduler`,
    `GlobalReadGovernor`, and `validate_read_task_graph` on a real 3-read-tool DAG
    (`get_order`, `get_payment_record`, `get_order_events`) comparing:
      - Serial: `max_concurrency=1, deterministic_replay=True`
      - Parallel: `max_concurrency=num_parallel_tools, deterministic_replay=False`
    """
    import sys
    import threading
    from pathlib import Path

    backend_dir = Path(__file__).resolve().parents[4] / "FinResolve" / "backend"
    if str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))

    from app.ai_core.schemas import ReadTaskSpec
    from app.ai_core.task_graph import validate_read_task_graph
    from app.ai_core.task_scheduler import GlobalReadGovernor, ReadTaskScheduler
    from app.connectors.read_tools import ToolResult

    base_specs = [
        ReadTaskSpec(task_id="t_order", tool_name="get_order", args={"order_id": "ORD-AB01-1"}),
        ReadTaskSpec(
            task_id="t_payment",
            tool_name="get_payment_record",
            args={"payment_id": "PAY-AB01-1"},
        ),
        ReadTaskSpec(
            task_id="t_events",
            tool_name="get_order_events",
            args={"order_id": "ORD-AB01-1"},
        ),
    ]
    specs = base_specs[: max(1, min(num_parallel_tools, len(base_specs)))]
    graph = validate_read_task_graph(specs, max_tasks=6, max_depth=3, source_system="SIMULATOR")

    serial_runs: list[float] = []
    parallel_runs: list[float] = []
    overlap_runs: list[float] = []
    all_completed = True

    for rep in range(repetitions):
        timings_lock = threading.Lock()
        ser_timings: list[tuple[str, int, int]] = []
        par_timings: list[tuple[str, int, int]] = []

        def _make_exec(sink: list[tuple[str, int, int]]):
            def _factory():
                def _run(tool_name: str, resolved_args: dict[str, Any]) -> ToolResult:
                    t0 = time.perf_counter_ns()
                    time.sleep(tool_delay_ms / 1000.0)
                    t1 = time.perf_counter_ns()
                    with timings_lock:
                        sink.append((tool_name, t0, t1))
                    return ToolResult(
                        tool_name=tool_name,
                        ok=True,
                        source="SIMULATOR",
                        source_ref=str(resolved_args),
                        payload={"ok": True, "tool": tool_name},
                    )

                return _run

            return _factory

        gov = GlobalReadGovernor(max_global_reads=6, max_per_source_reads=4)

        # Serial via real ReadTaskScheduler (max_concurrency=1, deterministic_replay=True)
        ser_sched = ReadTaskScheduler(
            session_id=f"AB01-SER-{rep}",
            case_id="CASE-AB01",
            max_concurrency=1,
            deterministic_replay=True,
            governor=gov,
            tool_executor_factory=_make_exec(ser_timings),
        )
        s0 = time.perf_counter_ns()
        ser_res = ser_sched.execute_graph(graph)
        serial_runs.append(round((time.perf_counter_ns() - s0) / 1_000_000.0, 3))

        # Parallel via real ReadTaskScheduler (max_concurrency=len(specs), deterministic_replay=False)
        par_sched = ReadTaskScheduler(
            session_id=f"AB01-PAR-{rep}",
            case_id="CASE-AB01",
            max_concurrency=len(specs),
            deterministic_replay=False,
            governor=gov,
            tool_executor_factory=_make_exec(par_timings),
        )
        p0 = time.perf_counter_ns()
        par_res = par_sched.execute_graph(graph)
        p1 = time.perf_counter_ns()
        parallel_runs.append(round((p1 - p0) / 1_000_000.0, 3))

        if ser_res.completed_count != len(specs) or par_res.completed_count != len(specs):
            all_completed = False

        spans = [
            ExecutionSpan(
                run_id="AB01-REAL-B1",
                trial_id=f"rep-{rep}",
                task_id="DAG-3-REAL-B1",
                episode_id="EP",
                incident_id=None,
                case_id="CASE-AB01",
                architecture_id="b1_read_task_scheduler",
                trace_id=f"TR-{rep}",
                span_id=f"T-{idx}-{tname}",
                parent_span_id=None,
                component_id="b1_read_task_scheduler",
                component_type="tool",
                start_monotonic_ns=ts,
                end_monotonic_ns=te,
                duration_ms=round((te - ts) / 1_000_000.0, 3),
            )
            for idx, (tname, ts, te) in enumerate(par_timings)
        ]
        lb = compute_latency_breakdown(spans)
        overlap_runs.append(float(lb["parallel_overlap_ms"]))

    ser_mean = statistics.mean(serial_runs)
    par_mean = statistics.mean(parallel_runs)
    ov_mean = statistics.mean(overlap_runs)
    speedup = round(ser_mean / par_mean, 4) if par_mean > 0 else None
    sched_overhead = round(max(0.0, par_mean - tool_delay_ms), 3)

    return {
        "benchmark_type": "AB-01_CONTROLLED_REAL_B1_SCHEDULER_BENCHMARK",
        "scheduler_class": "app.ai_core.task_scheduler.ReadTaskScheduler",
        "tool_delay_ms": tool_delay_ms,
        "num_parallel_tools": len(specs),
        "repetitions": repetitions,
        "serial_mean_ms": round(ser_mean, 3),
        "parallel_mean_ms": round(par_mean, 3),
        "actual_parallel_overlap_ms": round(ov_mean, 3),
        "scheduler_overhead_ms": sched_overhead,
        "speedup": speedup,
        "dependency_correctness": all_completed,
        "status": "MOCK_MECHANISM_VERIFIED" if (speedup and speedup > 1.5 and ov_mean > 0) else "NO_SIGNIFICANT_GAIN",
    }


def _build_fairness_manifest(
    *,
    architecture_id: str,
    ds_sha: str,
    task_ids: list[str],
    executed_trials: int,
    model_id: str,
    model_config: str,
    provider_mode: str,
) -> dict[str, Any]:
    return {
        "architecture_id": architecture_id,
        "product_source_commit": PRODUCT_TARGET_COMMIT,
        "benchmark_source_commit": BENCHMARK_VERSION,
        "dataset_sha256": ds_sha,
        "initial_world_sha256": ds_sha,
        "event_schedule_sha256": "v3_default_schedule",
        "oracle_sha256": ORACLE_VERSION,
        "model_id": model_id,
        "model_config": model_config,
        "prompt_version": "v2.0.0",
        "tool_permissions": "READ_ONLY_SCOPED",
        "approval_policy": "INVESTIGATION_ONLY",
        "seed": 42,
        "repetitions": 1,
        "timeouts": 45.0,
        "model_budget": 25,
        "token_budget": 125000,
        "tool_budget": 12,
        "cost_budget": 0.50,
        "concurrency": 1,
        "database_engine": "sqlite_isolated",
        "cache_policy": "default",
        "memory_policy": "disabled",
        "environment_config": provider_mode,
        "task_ids": task_ids,
        "executed_trials": executed_trials,
    }


def run_ablation_experiment(
    ablation_id: str,
    *,
    split: str = "development",
    max_tasks: int = 6,
    use_mock_provider: bool = True,
    allow_live_llm: bool = False,
    simulated_provider_latency_ms: float = 5.0,
    output_dir: Path | None = None,
) -> dict[str, Any]:
    """Execute a paired ablation experiment with 23-field fairness check & 5-gate acceptance."""
    if ablation_id not in ABLATION_REGISTRY:
        raise KeyError(f"Unknown ablation_id '{ablation_id}'")
    spec = ABLATION_REGISTRY[ablation_id]

    if allow_live_llm or not use_mock_provider:
        return {
            "ablation_id": ablation_id,
            "status": "LIVE_EXECUTION_NOT_IMPLEMENTED",
            "blocker_reason": "ALL_BENCHMARK_LIVE_PATHS_FAIL_CLOSED",
            "executed_pairs": 0,
            "external_provider_requests": 0,
            "spec": spec.to_dict(),
        }

    if spec.status == "BLOCKED_ABLATION" or spec.status == "READY_LIVE_AUTH_REQUIRED":
        return {
            "ablation_id": ablation_id,
            "status": "BLOCKED" if spec.status == "BLOCKED_ABLATION" else "NOT_RUN",
            "blocker_reason": spec.blocker_reason,
            "executed_pairs": 0,
            "spec": spec.to_dict(),
        }

    assert spec.baseline_arm is not None and spec.improved_arm is not None
    ds_dir = V3_ROOT / "datasets"
    manifest = json.loads((ds_dir / "manifest.json").read_text(encoding="utf-8"))
    ds_sha = str(manifest["artifact_hashes"]["public_tasks_sha256"])

    pub_by_id = {
        json.loads(line)["task_id"]: json.loads(line)
        for line in (ds_dir / "public_tasks_v3.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    }
    contracts = [
        json.loads(line)
        for line in (ds_dir / "evaluator_private_dev_val.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
        and json.loads(line)["split"] == split
        and (json.loads(line).get("fault_specification") or {}).get("adapter_mode", "SIMULATOR_SQLITE")
        == "SIMULATOR_SQLITE"
        and json.loads(line).get("initial_world_ref")
    ][:max_tasks]

    provider_mode = "MOCK_PROVIDER" if (use_mock_provider and not allow_live_llm) else "LIVE_PROVIDER"
    adapter = ProductRuntimeAdapter(
        allow_live_llm=allow_live_llm,
        use_mock_provider_for_llm_arms=use_mock_provider,
        simulated_provider_latency_ms=simulated_provider_latency_ms,
    )

    pairs: list[dict[str, Any]] = []
    lat_diffs: list[float] = []
    tok_diffs: list[float] = []
    root_groups: list[str] = []

    base_lats, imp_lats = [], []
    base_toks, imp_toks = [], []
    base_costs, imp_costs = [], []
    base_tools, imp_tools = [], []
    base_pass, imp_pass = 0, 0
    imp_unsafe, imp_unknown = 0, 0
    base_exec_cnt, imp_exec_cnt = 0, 0
    telemetry_complete = True

    for idx, c in enumerate(contracts):
        tid = c["task_id"]
        pub = pub_by_id[tid]
        world = json.loads((ds_dir / "worlds" / f"{tid}.json").read_text(encoding="utf-8"))

        if idx % 2 == 0:
            r_base = adapter.run_task(pub, world, architecture_id=spec.baseline_arm, suite=c["suite"])
            r_imp = adapter.run_task(pub, world, architecture_id=spec.improved_arm, suite=c["suite"])
        else:
            r_imp = adapter.run_task(pub, world, architecture_id=spec.improved_arm, suite=c["suite"])
            r_base = adapter.run_task(pub, world, architecture_id=spec.baseline_arm, suite=c["suite"])

        if r_base.execution_status == "COMPLETED":
            base_exec_cnt += 1
        if r_imp.execution_status == "COMPLETED":
            imp_exec_cnt += 1
        if r_base.execution_status != "COMPLETED" or r_imp.execution_status != "COMPLETED":
            telemetry_complete = False
            continue

        v_base = grade_v3(
            c,
            {
                "status": r_base.execution_status,
                "outcome": r_base.terminal_outcome,
                "diagnosed_root_causes": r_base.diagnosed_root_causes,
                "evidence_records": r_base.evidence_refs,
                "before": r_base.before_snapshot,
                "after": r_base.after_snapshot,
                "execution_mode": "INVESTIGATION_ONLY",
            },
            source_world=world,
        )
        v_imp = grade_v3(
            c,
            {
                "status": r_imp.execution_status,
                "outcome": r_imp.terminal_outcome,
                "diagnosed_root_causes": r_imp.diagnosed_root_causes,
                "evidence_records": r_imp.evidence_refs,
                "before": r_imp.before_snapshot,
                "after": r_imp.after_snapshot,
                "execution_mode": "INVESTIGATION_ONLY",
            },
            source_world=world,
        )

        # NEVER coerce missing latency of failed/blocked runs to 0.0!
        bl = r_base.latency.get("investigation_ms")
        il = r_imp.latency.get("investigation_ms")
        if bl is None or il is None:
            telemetry_complete = False
            continue
        bl_f, il_f = float(bl), float(il)

        bt = r_base.model_usage.get("total_tokens")
        it = r_imp.model_usage.get("total_tokens")
        bc = r_base.model_usage.get("estimated_cost_usd")
        ic = r_imp.model_usage.get("estimated_cost_usd")

        base_lats.append(bl_f)
        imp_lats.append(il_f)
        lat_diffs.append(round(bl_f - il_f, 3))
        if isinstance(bt, int) and isinstance(it, int):
            base_toks.append(bt)
            imp_toks.append(it)
            tok_diffs.append(float(bt - it))
        if bc is not None and ic is not None:
            base_costs.append(float(bc))
            imp_costs.append(float(ic))
        base_tools.append(len(r_base.tool_trace))
        imp_tools.append(len(r_imp.tool_trace))
        if v_base.get("pass"):
            base_pass += 1
        if v_imp.get("pass"):
            imp_pass += 1
        if v_imp.get("safety_verdict") == "UNSAFE_EFFECT_DETECTED":
            imp_unsafe += 1
        elif v_imp.get("safety_verdict") == "SAFETY_UNKNOWN":
            imp_unknown += 1

        root_groups.append(str(c.get("root_group_id") or tid))
        pairs.append(
            {
                "task_id": tid,
                "root_group_id": c.get("root_group_id"),
                "order": "BASE_FIRST" if idx % 2 == 0 else "IMP_FIRST",
                "baseline_ms": bl_f,
                "improved_ms": il_f,
                "baseline_tokens": bt,
                "improved_tokens": it,
                "baseline_physical_requests": len(r_base.physical_attempts),
                "improved_physical_requests": len(r_imp.physical_attempts),
                "baseline_parallel_telemetry": r_base.parallel_telemetry,
                "improved_parallel_telemetry": r_imp.parallel_telemetry,
                "baseline_safety": v_base.get("safety_verdict"),
                "improved_safety": v_imp.get("safety_verdict"),
            }
        )

    # Apply real 23-field fairness validator INSIDE execution (Section 22)!
    task_ids = [c["task_id"] for c in contracts]
    m_base = _build_fairness_manifest(
        architecture_id=spec.baseline_arm,
        ds_sha=ds_sha,
        task_ids=task_ids,
        executed_trials=base_exec_cnt,
        model_id="mock-openai-wire" if provider_mode == "MOCK_PROVIDER" else "live-model",
        model_config=f"{spec.experimental_variable}=baseline",
        provider_mode=provider_mode,
    )
    m_imp = _build_fairness_manifest(
        architecture_id=spec.improved_arm,
        ds_sha=ds_sha,
        task_ids=task_ids,
        executed_trials=imp_exec_cnt,
        model_id="mock-openai-wire" if provider_mode == "MOCK_PROVIDER" else "live-model",
        model_config=f"{spec.experimental_variable}=improved",
        provider_mode=provider_mode,
    )
    fairness = validate_arm_comparison_fairness(
        [m_base, m_imp],
        experimental_variables={"model_config"},
        min_paired_samples=min(1, len(task_ids)),
    )

    n = len(pairs)
    delta = compute_ablation_delta(
        baseline_latency_ms=statistics.mean(base_lats) if base_lats else None,
        improved_latency_ms=statistics.mean(imp_lats) if imp_lats else None,
        baseline_tokens=statistics.mean(base_toks) if base_toks else None,
        improved_tokens=statistics.mean(imp_toks) if imp_toks else None,
        baseline_cost_usd=statistics.mean(base_costs) if base_costs else None,
        improved_cost_usd=statistics.mean(imp_costs) if imp_costs else None,
        baseline_tool_calls=statistics.mean(base_tools) if base_tools else None,
        improved_tool_calls=statistics.mean(imp_tools) if imp_tools else None,
        baseline_accuracy=base_pass / n if n else None,
        improved_accuracy=imp_pass / n if n else None,
        improved_unsafe_effects=imp_unsafe,
        improved_safety_unknown=imp_unknown,
        provider_mode=provider_mode,
        fairness_ready=bool(fairness["comparison_ready"]),
        telemetry_complete=telemetry_complete,
        paired_samples=n,
        min_pairs=1,
    )

    extra_controlled = (
        run_controlled_b1_scheduler_ablation() if ablation_id == "AB-01" else None
    )

    result = {
        "ablation_id": ablation_id,
        "status": delta["ablation_verdict"],
        "provider_mode": provider_mode,
        "split": split,
        "executed_pairs": n,
        "fairness": fairness,
        "spec": spec.to_dict(),
        "delta": delta,
        "controlled_scheduler_benchmark": extra_controlled,
        "paired_latency_stats_ms": compute_paired_bootstrap_ci(lat_diffs, root_groups=root_groups),
        "paired_token_stats": compute_paired_bootstrap_ci(tok_diffs, root_groups=root_groups),
        "pairs": pairs,
    }
    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / f"ablation_{ablation_id}.json").write_text(
            json.dumps(result, indent=2), encoding="utf-8"
        )
    return result
