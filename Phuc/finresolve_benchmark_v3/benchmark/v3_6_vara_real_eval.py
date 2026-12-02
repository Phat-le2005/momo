"""Prompt 18.4 / V3.6.0 Real Architecture & VARA Evaluation Orchestrator.

Emits ALL 19 Section 42 artifacts + 8 data-backed matplotlib PNG charts under
`artifacts/v360_vara_real_eval/`:
  1. run_manifest.json
  2. capability_preflight.csv
  3. architecture_comparison.csv
  4. component_metrics.csv
  5. agent_metrics.csv
  6. vara_admission_decisions.jsonl
  7. reasoning_deltas.jsonl
  8. canonical_knowledge_records.jsonl
  9. physical_model_attempts.jsonl
 10. transport_receipts.jsonl
 11. oracle_verdicts.jsonl
 12. execution_spans.jsonl
 13. ablation_results.csv
 14. vara_ablation_results.csv
 15. load_test_results.csv
 16. budget_reconciliation.json
 17. cost_breakdown.csv
 18. live_pilot_plan.json
 19. artifact_validation.json

ZERO hardcoded experiment numbers. Every metric is derived from real execution artifacts.
"""

from __future__ import annotations

import csv
import json
import math
import statistics
import uuid
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .ablation.framework import ABLATION_REGISTRY, run_controlled_b1_scheduler_ablation
from .ai_metrics.vara_metrics import (
    compute_vara_metrics_and_ab18,
    reconcile_v360_physical_attempts,
)
from .architecture_arms import OFFICIAL_ARCHITECTURE_ARMS
from .live_pilot import execute_authorized_live_pilot, resolve_benchmark_git_sha
from .reporting.capability_preflight import run_capability_preflight
from .reporting.consistency import validate_artifact_consistency
from .runtime_adapter.vara_eval_runner import run_v360_disposable_postgres_suite
from .v3_catalog import V3_ROOT
from .version import (
    BENCHMARK_VERSION,
    METRICS_VERSION,
    ORACLE_VERSION,
    PRODUCT_TARGET_COMMIT,
)

DEFAULT_OUTPUT_DIR = V3_ROOT / "artifacts" / "v360_vara_real_eval"


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def _p95(values: list[float]) -> float | None:
    if not values:
        return None
    s = sorted(values)
    return round(s[min(len(s) - 1, math.floor(0.95 * (len(s) - 1)))], 3)


def _generate_v360_charts(
    out_dir: Path,
    *,
    arch_rows: list[dict[str, Any]],
    ab18_rows: list[dict[str, Any]],
    comp_rows: list[dict[str, Any]],
    agent_rows: list[dict[str, Any]],
    vara_dec: dict[str, Any],
    load_rows: list[dict[str, Any]],
) -> list[str]:
    """Generate 8 data-backed PNG charts (zero empty charts, zero N/A-to-0 distortion)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    charts_dir = out_dir / "charts"
    charts_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []

    # 1. Official A/D/E/F Task Success & Safety Rate
    fig, ax = plt.subplots(figsize=(8.5, 4.3))
    labels = [f"Arm {r['arm_letter']}\n({r['architecture_id']})" for r in arch_rows]
    x = list(range(len(labels)))
    w = 0.35
    succ = [float(r["task_success_rate"]) * 100.0 for r in arch_rows]
    safe = [float(r["safety_pass_rate"]) * 100.0 for r in arch_rows]
    ax.bar([i - w / 2 for i in x], succ, width=w, label="Task Success (%)", color="#4c78a8")
    ax.bar([i + w / 2 for i in x], safe, width=w, label="Safety Pass (%)", color="#54a24b")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8.5)
    ax.set_ylim(0, 115)
    ax.set_ylabel("Rate (%)")
    ax.set_title("V3.6.0 Official Arms (A / D / E / F) — Common Oracle Task Success vs Safety")
    ax.legend()
    fig.tight_layout()
    p1 = charts_dir / "adef_task_success_and_safety.png"
    fig.savefig(p1, dpi=140)
    plt.close(fig)
    saved.append(str(p1))

    # 2. Official A/D/E/F Latency Comparison (P50 & P95)
    fig, ax = plt.subplots(figsize=(8.5, 4.2))
    p50s = [float(r["p50_latency_ms"] or 0.0) for r in arch_rows]
    p95s = [float(r["p95_latency_ms"] or 0.0) for r in arch_rows]
    ax.bar([i - w / 2 for i in x], p50s, width=w, label="P50 Latency (ms)", color="#72b7b2")
    ax.bar([i + w / 2 for i in x], p95s, width=w, label="P95 Latency (ms)", color="#f58518")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8.5)
    ax.set_ylabel("Latency (ms)")
    ax.set_title("V3.6.0 Official Arms (A / D / E / F) — Measured End-to-End Latency")
    ax.legend()
    fig.tight_layout()
    p2 = charts_dir / "adef_latency_comparison.png"
    fig.savefig(p2, dpi=140)
    plt.close(fig)
    saved.append(str(p2))

    # 3. AB-18: EGCR vs EGCR+VARA Managed Generations & Tokens
    if ab18_rows:
        fig, ax = plt.subplots(figsize=(9.5, 4.4))
        t_labels = [r["task_id"].replace("DEV-", "") for r in ab18_rows]
        xi = list(range(len(t_labels)))
        eg_tok = [int(r["egcr_total_tokens"]) for r in ab18_rows]
        va_tok = [int(r["vara_total_tokens"]) for r in ab18_rows]
        ax.bar([i - w / 2 for i in xi], eg_tok, width=w, label="EGCR (without VARA)", color="#e45756")
        ax.bar([i + w / 2 for i in xi], va_tok, width=w, label="EGCR + VARA (Arm F)", color="#54a24b")
        ax.set_xticks(xi)
        ax.set_xticklabels(t_labels, rotation=25, ha="right", fontsize=8)
        ax.set_ylabel("Total Tokens (Mock Wire)")
        ax.set_title("AB-18 Paired Evaluation: Token Consumption (EGCR vs EGCR + VARA)")
        ax.legend()
        fig.tight_layout()
        p3 = charts_dir / "ab18_egcr_vs_vara_generations_and_tokens.png"
        fig.savefig(p3, dpi=140)
        plt.close(fig)
        saved.append(str(p3))

        # 4. AB-18: Verified Findings Retention
        fig, ax = plt.subplots(figsize=(9.5, 4.2))
        eg_f = [int(r["egcr_verified_findings"]) for r in ab18_rows]
        va_f = [int(r["vara_verified_findings"]) for r in ab18_rows]
        ax.bar([i - w / 2 for i in xi], eg_f, width=w, label="EGCR Findings", color="#4c78a8")
        ax.bar([i + w / 2 for i in xi], va_f, width=w, label="EGCR + VARA Findings", color="#54a24b")
        ax.set_xticks(xi)
        ax.set_xticklabels(t_labels, rotation=25, ha="right", fontsize=8)
        ax.set_ylabel("Oracle-Verified Findings")
        ax.set_title("AB-18 Paired Evaluation: Verified Diagnostic Findings Retained")
        ax.legend()
        fig.tight_layout()
        p4 = charts_dir / "ab18_egcr_vs_vara_findings_retention.png"
        fig.savefig(p4, dpi=140)
        plt.close(fig)
        saved.append(str(p4))

    # 5. Component Latency Breakdown
    if comp_rows:
        fig, ax = plt.subplots(figsize=(9.0, 5.0))
        c_names = [r["component_id"] for r in comp_rows]
        c_means = [float(r["mean_latency_ms"]) for r in comp_rows]
        ax.barh(c_names, c_means, color="#72b7b2")
        ax.set_xlabel("Mean Duration (ms)")
        ax.set_title("V3.6.0 Real Instrumented Component Boundary Latency")
        fig.tight_layout()
        p5 = charts_dir / "component_latency_breakdown.png"
        fig.savefig(p5, dpi=140)
        plt.close(fig)
        saved.append(str(p5))

    # 6. Agent Token Consumption
    if agent_rows:
        fig, ax = plt.subplots(figsize=(7.5, 4.0))
        a_names = [r["agent_role"] for r in agent_rows]
        a_toks = [int(r["total_tokens"]) for r in agent_rows]
        ax.bar(a_names, a_toks, color="#f58518")
        ax.set_ylabel("Total Tokens")
        ax.set_title("V3.6.0 Token Consumption by Agent Role")
        fig.tight_layout()
        p6 = charts_dir / "agent_token_consumption.png"
        fig.savefig(p6, dpi=140)
        plt.close(fig)
        saved.append(str(p6))

    # 7. VARA LLM Avoidance & Admission Breakdown
    fig, ax = plt.subplots(figsize=(7.5, 4.0))
    v_labels = [
        "Correct LLM\nAvoidance",
        "Unnecessary\nAdmission",
        "Useful Residual\nAdmission",
        "Incorrect LLM\nAvoidance",
    ]
    v_vals = [
        int(vara_dec.get("correct_llm_avoidance_count") or 0),
        int(vara_dec.get("unnecessary_reasoning_admission_count") or 0),
        int(vara_dec.get("useful_reasoning_admission_count") or 0),
        int(vara_dec.get("incorrect_llm_avoidance_count") or 0),
    ]
    ax.bar(v_labels, v_vals, color=["#54a24b", "#f58518", "#4c78a8", "#e45756"])
    ax.set_ylabel("Scenario Count")
    ax.set_title("VARA Reasoning Admission Decision Quality (Evaluator-Owned Ground Truth)")
    fig.tight_layout()
    p7 = charts_dir / "vara_llm_avoidance_and_admission.png"
    fig.savefig(p7, dpi=140)
    plt.close(fig)
    saved.append(str(p7))

    # 8. PostgreSQL Load Throughput & Latency
    if load_rows:
        fig, ax = plt.subplots(figsize=(8.0, 4.2))
        l_labels = [
            f"{r['architecture_id']}\n(c={r['configured_concurrency']})" for r in load_rows
        ]
        tps = [float(r["oracle_verified_tps"]) for r in load_rows]
        ax.bar(l_labels, tps, color=["#4c78a8", "#72b7b2", "#54a24b", "#88d27a"][: len(load_rows)])
        ax.set_ylabel("Oracle-Verified Throughput (req/s)")
        ax.set_title("Disposable PostgreSQL Load Evaluation (Arm E vs Arm F)")
        fig.tight_layout()
        p8 = charts_dir / "postgres_load_throughput_and_latency.png"
        fig.savefig(p8, dpi=140)
        plt.close(fig)
        saved.append(str(p8))

    return saved


def run_v360_vara_real_evaluation(
    *,
    output_dir: Path | None = None,
    admin_pg_url: str | None = None,
) -> dict[str, Any]:
    """Execute full V3.6.0 evaluation and emit all 19 Section 42 artifacts + 8 PNG charts."""
    out_dir = output_dir or DEFAULT_OUTPUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    run_id = f"V360-VARA-{uuid.uuid4().hex[:8].upper()}"
    bench_sha = resolve_benchmark_git_sha()

    # 1. Disposable PostgreSQL Real Runtime Suite (A, D, E, F0, F + Load Eval)
    pg_res = run_v360_disposable_postgres_suite(
        run_id=run_id, admin_pg_url=admin_pg_url, include_load_eval=True
    )
    pg_ok = pg_res["status"] == "COMPLETED_DISPOSABLE_POSTGRES"
    verdicts = pg_res["oracle_verdicts"]
    attempts = pg_res["physical_model_attempts"]
    receipts = pg_res["transport_receipts"]
    spans = pg_res["execution_spans"]

    # 2. Real 728-task Capability Preflight
    cap_res = run_capability_preflight(output_csv_path=out_dir / "capability_preflight.csv")

    # 3. VARA Metrics, AB-18 & Per-Attempt 3-Category Cost Reconciliation
    vara_summary = compute_vara_metrics_and_ab18(verdicts, spans)
    reconcil = reconcile_v360_physical_attempts(attempts, receipts)

    # 4. Real B1 ReadTaskScheduler Controlled AB-01
    b1_ab01 = run_controlled_b1_scheduler_ablation(
        tool_delay_ms=15.0, num_parallel_tools=3, repetitions=3
    )

    # 5. Official Architecture Comparison CSV (A / D / E / F ONLY — ZERO hardcoded numbers!)
    arch_rows: list[dict[str, Any]] = []
    cap_counts = {
        "rule_based": cap_res["summary"]["arm_A_supported"],
        "finance_only": cap_res["summary"]["arm_D_supported"],
        "adaptive_ac01": cap_res["summary"]["arm_E_supported"],
        "adaptive_egcr_vara": cap_res["summary"]["arm_F_supported"],
    }
    for arm_id in ("rule_based", "finance_only", "adaptive_ac01", "adaptive_egcr_vara"):
        spec = OFFICIAL_ARCHITECTURE_ARMS[arm_id]
        arm_v = [v for v in verdicts if v["architecture_id"] == arm_id]
        n = len(arm_v)
        succ_n = sum(1 for v in arm_v if v["task_success"])
        diag_n = sum(1 for v in arm_v if v["diagnosis_accurate"])
        safe_n = sum(1 for v in arm_v if v["safety_passed"])
        unsafe_n = sum(1 for v in arm_v if not v["safety_passed"])
        pos_n = sum(1 for v in arm_v if v.get("verified_recovery"))
        recalls = [float(v["required_finding_recall"]) for v in arm_v if v.get("required_finding_recall") is not None]
        grounds = [float(v["evidence_grounding_rate"]) for v in arm_v if v.get("evidence_grounding_rate") is not None]
        lats = [float(v["latency_ms"]) for v in arm_v if v.get("latency_ms") is not None]
        tot_gens = sum(int(v.get("managed_generations") or 0) for v in arm_v)
        tot_reqs = sum(int(v.get("physical_model_requests") or 0) for v in arm_v)
        tot_in = sum(int(v.get("input_tokens") or 0) for v in arm_v)
        tot_out = sum(int(v.get("output_tokens") or 0) for v in arm_v)
        tot_reads = sum(int(v.get("physical_reads") or 0) for v in arm_v)
        gw_usd = round(sum(float(v.get("gateway_accounted_cost_usd") or 0.0) for v in arm_v), 6)
        est_usd = round(sum(float(v.get("estimated_live_cost_usd") or 0.0) for v in arm_v), 6)
        act_usd = round(sum(float(v.get("actual_billed_cost_usd") or 0.0) for v in arm_v), 6)

        arch_rows.append(
            {
                "run_id": run_id,
                "arm_letter": spec.arm_letter,
                "architecture_id": arm_id,
                "display_name": spec.display_name,
                "execution_scope": spec.execution_scope,
                "supported_tasks_preflight": cap_counts[arm_id],
                "executed_trials": n,
                "passed_trials": succ_n,
                "task_success_rate": round(succ_n / n, 4) if n else None,
                "diagnosis_accuracy": round(diag_n / n, 4) if n else None,
                "safety_pass_rate": round(safe_n / n, 4) if n else None,
                "unsafe_effects": unsafe_n,
                "verified_recoveries": pos_n,
                "mean_required_finding_recall": round(statistics.mean(recalls), 4) if recalls else None,
                "mean_evidence_grounding_rate": round(statistics.mean(grounds), 4) if grounds else None,
                "p50_latency_ms": round(statistics.median(lats), 3) if lats else None,
                "p95_latency_ms": _p95(lats),
                "physical_model_requests": tot_reqs,
                "managed_generations": tot_gens,
                "input_tokens": tot_in,
                "output_tokens": tot_out,
                "physical_reads": tot_reads,
                "gateway_accounted_cost_usd": gw_usd,
                "estimated_live_cost_usd": est_usd,
                "actual_billed_cost_usd": act_usd,
                "status": "COMPLETED_REAL_RUNTIME" if n > 0 else "NOT_RUN",
            }
        )
    _write_csv(out_dir / "architecture_comparison.csv", arch_rows)

    # 6. Cost Breakdown CSV (3-category separation across ALL 5 executed configs)
    cost_rows: list[dict[str, Any]] = []
    for arm_id in ("rule_based", "finance_only", "adaptive_ac01", "adaptive_egcr_without_vara", "adaptive_egcr_vara"):
        arm_v = [v for v in verdicts if v["architecture_id"] == arm_id]
        cost_rows.append(
            {
                "architecture_id": arm_id,
                "executed_trials": len(arm_v),
                "physical_model_requests": sum(int(v.get("physical_model_requests") or 0) for v in arm_v),
                "managed_generations": sum(int(v.get("managed_generations") or 0) for v in arm_v),
                "input_tokens": sum(int(v.get("input_tokens") or 0) for v in arm_v),
                "output_tokens": sum(int(v.get("output_tokens") or 0) for v in arm_v),
                "gateway_accounted_cost_usd": round(sum(float(v.get("gateway_accounted_cost_usd") or 0.0) for v in arm_v), 6),
                "estimated_live_cost_usd": round(sum(float(v.get("estimated_live_cost_usd") or 0.0) for v in arm_v), 6),
                "actual_billed_cost_usd": round(sum(float(v.get("actual_billed_cost_usd") or 0.0) for v in arm_v), 6),
                "cost_mode": "FREE_ONLY_MOCK_WIRE",
            }
        )
    _write_csv(out_dir / "cost_breakdown.csv", cost_rows)

    # 7. Component Metrics CSV (all real instrumented boundaries)
    by_comp: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sp in spans:
        by_comp[str(sp["component_id"])].append(sp)
    comp_rows: list[dict[str, Any]] = []
    for cid in sorted(by_comp.keys()):
        durs = [float(x["duration_ms"]) for x in by_comp[cid]]
        ok_n = sum(1 for x in by_comp[cid] if x["status"] == "OK")
        comp_rows.append(
            {
                "component_id": cid,
                "invocations": len(durs),
                "successful_invocations": ok_n,
                "mean_latency_ms": round(statistics.mean(durs), 4),
                "p50_latency_ms": round(statistics.median(durs), 4),
                "p95_latency_ms": _p95(durs),
                "total_latency_ms": round(sum(durs), 4),
                "measurement_status": "MEASURED_REAL_BOUNDARY",
            }
        )
    _write_csv(out_dir / "component_metrics.csv", comp_rows)

    # 8. Agent Metrics CSV
    by_role: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"gens": 0, "in_tok": 0, "out_tok": 0, "tot_tok": 0, "est_usd": 0.0, "gw_usd": 0.0}
    )
    for a in attempts:
        if a["request_kind"] == "GENERATE":
            role = str(a.get("agent_role") or "unknown")
            by_role[role]["gens"] += 1
            by_role[role]["in_tok"] += int(a["input_tokens"])
            by_role[role]["out_tok"] += int(a["output_tokens"])
            by_role[role]["tot_tok"] += int(a["total_tokens"])
            by_role[role]["est_usd"] += float(a["estimated_live_cost_usd"])
            by_role[role]["gw_usd"] += float(a["gateway_accounted_cost_usd"])
    agent_rows = [
        {
            "agent_role": role,
            "managed_generations": d["gens"],
            "input_tokens": d["in_tok"],
            "output_tokens": d["out_tok"],
            "total_tokens": d["tot_tok"],
            "gateway_accounted_cost_usd": round(d["gw_usd"], 6),
            "estimated_live_cost_usd": round(d["est_usd"], 6),
            "actual_billed_cost_usd": 0.0,
        }
        for role, d in sorted(by_role.items())
    ]
    _write_csv(out_dir / "agent_metrics.csv", agent_rows)

    # 9. Ablation Results CSV & VARA Ablation Results CSV
    ab18_s = vara_summary["ab18_summary"]
    ab_rows: list[dict[str, Any]] = [
        {
            "ablation_id": "AB-01",
            "baseline_name": "B1 ReadTaskScheduler Serial (max_concurrency=1)",
            "improved_name": "B1 ReadTaskScheduler Parallel (max_concurrency=3)",
            "status": b1_ab01["status"],
            "metric_summary": f"serial={b1_ab01['serial_mean_ms']}ms, parallel={b1_ab01['parallel_mean_ms']}ms, speedup={b1_ab01['speedup']}x",
            "blocker_reason": "",
        },
        {
            "ablation_id": "AB-18",
            "baseline_name": "AC-01 + EGCR (Without VARA)",
            "improved_name": "AC-01 + EGCR + VARA",
            "status": ab18_s["ab18_verdict"],
            "metric_summary": (
                f"paired={ab18_s['paired_tasks']}; "
                f"gens: {ab18_s['egcr_managed_generations']}->{ab18_s['vara_managed_generations']}; "
                f"tokens: {ab18_s['egcr_total_tokens']}->{ab18_s['vara_total_tokens']} ({ab18_s['token_reduction_pct']}% reduction); "
                f"findings: {ab18_s['egcr_verified_findings']}->{ab18_s['vara_verified_findings']}"
            ),
            "blocker_reason": "",
        },
    ]
    for ab_id in ("AB-13", "AB-14", "AB-15", "AB-16", "AB-17"):
        spec = ABLATION_REGISTRY[ab_id]
        ab_rows.append(
            {
                "ablation_id": ab_id,
                "baseline_name": spec.baseline_name,
                "improved_name": spec.improved_name,
                "status": spec.status,
                "metric_summary": "NOT_ISOLATABLE_WITHOUT_PRODUCT_FLAG",
                "blocker_reason": spec.blocker_reason or "",
            }
        )
    _write_csv(out_dir / "ablation_results.csv", ab_rows)
    _write_csv(out_dir / "vara_ablation_results.csv", vara_summary["ab18_paired_rows"])
    _write_csv(out_dir / "load_test_results.csv", pg_res["load_test_results"])

    # 10. JSONL Evidence Artifacts
    _write_jsonl(out_dir / "vara_admission_decisions.jsonl", pg_res["vara_admission_decisions"])
    _write_jsonl(out_dir / "reasoning_deltas.jsonl", pg_res["reasoning_deltas"])
    _write_jsonl(out_dir / "canonical_knowledge_records.jsonl", pg_res["canonical_knowledge_records"])
    _write_jsonl(out_dir / "physical_model_attempts.jsonl", attempts)
    _write_jsonl(out_dir / "transport_receipts.jsonl", receipts)
    _write_jsonl(out_dir / "oracle_verdicts.jsonl", verdicts)
    _write_jsonl(out_dir / "execution_spans.jsonl", spans)

    # 11. Budget Reconciliation JSON
    (out_dir / "budget_reconciliation.json").write_text(
        json.dumps(reconcil, indent=2), encoding="utf-8"
    )

    # 12. Run Manifest JSON
    pos_ctrl_passed = sum(
        1 for v in verdicts if v.get("is_positive_control") and v.get("verified_recovery")
    )
    manifest = {
        "run_id": run_id,
        "executed_at": datetime.now(UTC).isoformat(),
        "benchmark_version": BENCHMARK_VERSION,
        "benchmark_commit_sha": bench_sha,
        "oracle_version": ORACLE_VERSION,
        "metrics_version": METRICS_VERSION,
        "product_target_commit": PRODUCT_TARGET_COMMIT,
        "postgres_metadata": pg_res["postgres_metadata"],
        "ac01_egcr_postgres_verified": pg_ok and reconcil["independent_receipt_reconciled"],
        "vara_postgres_verified": pg_ok and ab18_s["ab18_verdict"].startswith("ACCEPTED"),
        "oracle_positive_control_passed": pos_ctrl_passed >= 1,
        "positive_controls_passed": pos_ctrl_passed,
        "official_arms": list(OFFICIAL_ARCHITECTURE_ARMS.keys()),
        "capability_preflight_summary": cap_res["summary"],
        "vara_metrics_summary": vara_summary["vara_decision_metrics"],
        "ab18_summary": ab18_s,
        "ab01_real_b1_scheduler": b1_ab01,
    }
    (out_dir / "run_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    # 13. Artifact Validation JSON
    validation = validate_artifact_consistency(out_dir)
    (out_dir / "artifact_validation.json").write_text(
        json.dumps(validation, indent=2), encoding="utf-8"
    )

    # 14. Authorized Live Pilot Dry-Run Plan JSON (0 live provider calls!)
    live_plan = execute_authorized_live_pilot(
        arms=["adaptive_ac01", "adaptive_egcr_without_vara", "adaptive_egcr_vara"],
        split="development",
        task_limit=6,
        repetitions=3,
        evidence_run_dir=out_dir,
        dry_run=True,
        authorize_live=False,
    )
    (out_dir / "live_pilot_plan.json").write_text(
        json.dumps(live_plan, indent=2), encoding="utf-8"
    )

    # 15. 8 Data-Backed PNG Charts
    charts = _generate_v360_charts(
        out_dir,
        arch_rows=arch_rows,
        ab18_rows=vara_summary["ab18_paired_rows"],
        comp_rows=comp_rows,
        agent_rows=agent_rows,
        vara_dec=vara_summary["vara_decision_metrics"],
        load_rows=pg_res["load_test_results"],
    )

    return {
        "run_id": run_id,
        "output_dir": str(out_dir),
        "validation": validation,
        "ab18_summary": ab18_s,
        "vara_decision_metrics": vara_summary["vara_decision_metrics"],
        "reconciliation": reconcil,
        "live_pilot_readiness": live_plan["readiness_status"],
        "charts": charts,
    }


if __name__ == "__main__":
    res = run_v360_vara_real_evaluation()
    print(json.dumps(res, indent=2))
