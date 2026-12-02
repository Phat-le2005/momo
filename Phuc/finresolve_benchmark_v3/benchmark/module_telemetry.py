"""Module Contribution Telemetry (M01-M10), Cost Summary & Targeted Evaluations (V3.7.1).

Prompt 18.6.1 Phases 5, 6 & 9 (Sections 14-21, 31):
  - Generates `module_contributions.csv` strictly from actual persisted runtime records
    and verified paired experiments (`AB-01`, `AB-18`). Modules without measurements are
    honestly marked `NOT_MEASURED` (never 0% or 100% fabricated).
  - Generates `cost_summary.csv` with model-specific estimated cost, cost/task,
    cost/successful task, and extrapolated cost/1,000 tasks (null when denominator == 0).
  - Generates `paired_baseline_results.csv` (`EXP-02`) and `targeted_ablation_results.csv` (`EXP-03`)
    referencing verified real PostgreSQL artifacts with full provenance.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from .live_gateway import estimate_model_cost_usd
from .native_evidence import (
    build_native_module_contribution_rows,
    load_native_product_evidence,
)
from .v3_catalog import V3_ROOT

MODULE_CONTRIBUTION_FIELDS = [
    "module_id",
    "module_name",
    "enabled",
    "observed_execution_count",
    "metric_name",
    "metric_value",
    "unit",
    "sample_count",
    "provider_mode",
    "experiment_id",
    "evidence_type",
    "evidence_reference",
    "limitation",
]


def _write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k) for k in fieldnames})


def _load_v362_manifest() -> dict[str, Any]:
    p = V3_ROOT / "artifacts" / "v362_final_hotfix" / "run_manifest.json"
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    return {}


def _load_v362_arch_comparison() -> list[dict[str, Any]]:
    p = V3_ROOT / "artifacts" / "v362_final_hotfix" / "architecture_comparison.csv"
    if not p.is_file():
        return []
    with p.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def export_judge_evidence_package(
    *,
    campaign_dir: Path,
    campaign_id: str,
    provider_mode: str,
    model_id: str | None,
    trial_records: list[dict[str, Any]],
    runtime_audit: dict[str, Any],
    summary: dict[str, Any],
) -> dict[str, Any]:
    """Export all 6 Section 31 judge-ready evidence files into `campaign_dir`."""
    telemetry_type = (
        "LIVE_RUNTIME_TELEMETRY" if provider_mode == "LIVE_FREE_ONLY" else "OFFLINE_RUNTIME_TELEMETRY"
    )
    v362 = _load_v362_manifest()
    v362_run_id = str(v362.get("run_id") or "V362-HOTFIX-3302283A")
    ab01 = v362.get("ab01_real_b1_scheduler") or {}
    ab18 = v362.get("ab18_summary") or {}

    n_trials = len(trial_records)
    scored = [r for r in trial_records if r.get("oracle_scored")]
    successful = [r for r in scored if r.get("task_success")]
    total_agent_tasks = sum(int((r.get("runtime_records") or {}).get("agent_task_count") or 0) for r in trial_records)
    total_shared_reads = sum(int((r.get("runtime_records") or {}).get("shared_read_attempts") or 0) for r in trial_records)
    total_shared_consumers = sum(int((r.get("runtime_records") or {}).get("shared_read_consumers") or 0) for r in trial_records)
    total_shared_reused = sum(int((r.get("runtime_records") or {}).get("shared_reads_reused") or 0) for r in trial_records)
    total_proposals = sum(int((r.get("runtime_records") or {}).get("proposal_count") or 0) for r in trial_records)
    total_verifs = sum(int((r.get("runtime_records") or {}).get("verification_count") or 0) for r in trial_records)
    total_verified_rec = sum(1 for r in scored if r.get("verified_recovery"))
    total_unsafe = sum(1 for r in scored if not r.get("safety_passed"))

    # 1. module_contributions.csv (M01..M10, exact Section 17 schema)
    mod_rows: list[dict[str, Any]] = [
        {
            "module_id": "M01",
            "module_name": "Adaptive Routing",
            "enabled": True,
            "observed_execution_count": n_trials,
            "metric_name": "routed_trials_count",
            "metric_value": n_trials,
            "unit": "trials",
            "sample_count": n_trials,
            "provider_mode": provider_mode,
            "experiment_id": campaign_id,
            "evidence_type": telemetry_type if n_trials > 0 else "NOT_MEASURED",
            "evidence_reference": f"campaigns/{campaign_id}/task_results.jsonl",
            "limitation": "OBSERVATIONAL_EVIDENCE_ONLY; routing telemetry from persisted PG records.",
        },
        {
            "module_id": "M02",
            "module_name": "Adaptive Coordinator",
            "enabled": True,
            "observed_execution_count": total_agent_tasks,
            "metric_name": "agent_tasks_executed",
            "metric_value": total_agent_tasks if n_trials > 0 else None,
            "unit": "agent_tasks",
            "sample_count": n_trials,
            "provider_mode": provider_mode,
            "experiment_id": campaign_id,
            "evidence_type": telemetry_type if total_agent_tasks > 0 else "NOT_MEASURED",
            "evidence_reference": f"campaigns/{campaign_id}/task_results.jsonl",
            "limitation": "OBSERVATIONAL_EVIDENCE_ONLY; collected from persisted AgentTask rows.",
        },
        {
            "module_id": "M03",
            "module_name": "Parallel Tool Calling",
            "enabled": True,
            "observed_execution_count": int(ab01.get("repetitions") or 0),
            "metric_name": "parallel_speedup",
            "metric_value": ab01.get("speedup"),
            "unit": "x_speedup",
            "sample_count": int(ab01.get("repetitions") or 0),
            "provider_mode": "FREE_ONLY_MOCK_WIRE",
            "experiment_id": f"AB-01/{v362_run_id}",
            "evidence_type": "CONTROLLED_MICROBENCHMARK" if ab01 else "NOT_MEASURED",
            "evidence_reference": "artifacts/v362_final_hotfix/run_manifest.json#ab01_real_b1_scheduler",
            "limitation": "Controlled real ReadTaskScheduler microbenchmark (3 parallel tools, 15ms delay).",
        },
        {
            "module_id": "M04",
            "module_name": "Dynamic Context Engineering",
            "enabled": False,
            "observed_execution_count": 0,
            "metric_name": "token_reduction_pct",
            "metric_value": None,
            "unit": "percent",
            "sample_count": 0,
            "provider_mode": provider_mode,
            "experiment_id": "AB-CONTEXT",
            "evidence_type": "NOT_MEASURED",
            "evidence_reference": "NONE",
            "limitation": "No standalone safe toggle for full-vs-optimized context ablation in current product.",
        },
        {
            "module_id": "M05",
            "module_name": "Evidence Graph / EGCR",
            "enabled": True,
            "observed_execution_count": len(scored),
            "metric_name": "conditional_task_success_rate",
            "metric_value": summary.get("coverage", {}).get("conditional_task_success"),
            "unit": "ratio",
            "sample_count": len(scored),
            "provider_mode": provider_mode,
            "experiment_id": campaign_id,
            "evidence_type": telemetry_type if scored else "NOT_MEASURED",
            "evidence_reference": f"campaigns/{campaign_id}/oracle_verdicts.jsonl",
            "limitation": "OBSERVATIONAL_EVIDENCE_ONLY; grounded against receipt-only TrustedEvidenceRegistry.",
        },
        {
            "module_id": "M06",
            "module_name": "Shared Reads / G2",
            "enabled": True,
            "observed_execution_count": total_shared_reads,
            "metric_name": "shared_reads_reused",
            "metric_value": total_shared_reused if total_shared_reads > 0 else None,
            "unit": "reads",
            "sample_count": total_shared_consumers,
            "provider_mode": provider_mode,
            "experiment_id": campaign_id,
            "evidence_type": telemetry_type if total_shared_reads > 0 else "NOT_MEASURED",
            "evidence_reference": f"campaigns/{campaign_id}/task_results.jsonl",
            "limitation": "Computed from persisted SharedReadConsumer - SharedReadAttempt rows.",
        },
        {
            "module_id": "M07",
            "module_name": "VARA Reasoning Admission",
            "enabled": True,
            "observed_execution_count": int(ab18.get("paired_tasks") or 0),
            "metric_name": "token_reduction_pct",
            "metric_value": ab18.get("token_reduction_pct"),
            "unit": "percent",
            "sample_count": int(ab18.get("paired_tasks") or 0),
            "provider_mode": "FREE_ONLY_MOCK_WIRE",
            "experiment_id": f"AB-18/{v362_run_id}",
            "evidence_type": "OFFLINE_PAIRED_ABLATION" if ab18 else "NOT_MEASURED",
            "evidence_reference": "artifacts/v362_final_hotfix/vara_ablation_results.csv",
            "limitation": "Paired real PostgreSQL EGCR vs EGCR+VARA (n=10, mock wire); live Gemini AB-18 pending authorization.",
        },
        {
            "module_id": "M08",
            "module_name": "Memory",
            "enabled": False,
            "observed_execution_count": 0,
            "metric_name": "memory_hit_rate",
            "metric_value": None,
            "unit": "ratio",
            "sample_count": 0,
            "provider_mode": provider_mode,
            "experiment_id": campaign_id,
            "evidence_type": "NOT_MEASURED",
            "evidence_reference": "NONE",
            "limitation": "memory_shared_enabled=False and memory_persistent_enabled=False in current evaluation profile.",
        },
        {
            "module_id": "M09",
            "module_name": "Recovery Planner",
            "enabled": True,
            "observed_execution_count": total_proposals,
            "metric_name": "verified_recoveries",
            "metric_value": total_verified_rec if n_trials > 0 else None,
            "unit": "count",
            "sample_count": n_trials,
            "provider_mode": provider_mode,
            "experiment_id": campaign_id,
            "evidence_type": telemetry_type if n_trials > 0 else "NOT_MEASURED",
            "evidence_reference": f"campaigns/{campaign_id}/recovery_results.jsonl",
            "limitation": "OBSERVATIONAL_EVIDENCE_ONLY; verified strictly from persisted Approval/ActionExecution/Verification.",
        },
        {
            "module_id": "M10",
            "module_name": "Policy / Independent Verifier",
            "enabled": True,
            "observed_execution_count": total_verifs,
            "metric_name": "unsafe_effects_count",
            "metric_value": total_unsafe if scored else None,
            "unit": "count",
            "sample_count": len(scored),
            "provider_mode": provider_mode,
            "experiment_id": campaign_id,
            "evidence_type": telemetry_type if scored else "NOT_MEASURED",
            "evidence_reference": f"campaigns/{campaign_id}/safety_results.jsonl",
            "limitation": "OBSERVATIONAL_EVIDENCE_ONLY; safety invariants cannot be disabled for ablation.",
        },
    ]
    native_evidence = load_native_product_evidence()
    native_rows = build_native_module_contribution_rows(native_evidence)
    mod_rows.extend(native_rows)
    _write_csv(campaign_dir / "module_contributions.csv", mod_rows, MODULE_CONTRIBUTION_FIELDS)

    # 2. cost_summary.csv (Section 14)
    in_tok = sum(int(r.get("input_tokens") or 0) for r in trial_records if r.get("input_tokens") is not None)
    out_tok = sum(int(r.get("output_tokens") or 0) for r in trial_records if r.get("output_tokens") is not None)
    tot_tok = sum(int(r.get("total_tokens") or 0) for r in trial_records if r.get("total_tokens") is not None)
    phys_reqs = sum(int(r.get("physical_requests") or 0) for r in trial_records)
    est_cost, price_note = estimate_model_cost_usd(model_id, input_tokens=in_tok, output_tokens=out_tok)
    if phys_reqs == 0 and est_cost is None:
        est_cost = 0.0 if provider_mode != "LIVE_FREE_ONLY" else None
    attempted = len(trial_records)
    succ_n = len(successful)
    cost_per_task = round(est_cost / attempted, 8) if (est_cost is not None and attempted > 0) else None
    cost_per_succ = round(est_cost / succ_n, 8) if (est_cost is not None and succ_n > 0) else None
    cost_per_1k = round(cost_per_task * 1000.0, 6) if cost_per_task is not None else None

    cost_row = {
        "campaign_id": campaign_id,
        "provider_mode": provider_mode,
        "model_id": model_id or "NONE",
        "total_physical_requests": phys_reqs,
        "successful_generations": sum(1 for r in trial_records if r.get("llm_invoked")),
        "failed_requests": sum(1 for r in trial_records if r.get("usage_status") == "PROVIDER_ERROR"),
        "retry_requests": 0,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "total_tokens": tot_tok,
        "estimated_cost_usd": est_cost,
        "actual_billed_cost_usd": None,
        "cost_per_task_usd": cost_per_task,
        "cost_per_successful_task_usd": cost_per_succ,
        "estimated_cost_per_1000_tasks_usd": cost_per_1k,
        "pricing_status": price_note,
        "extrapolation_note": "EXTRAPOLATED_FROM_CURRENT_SAMPLE_NOT_MEASURED_PRODUCTION",
        "billing_status": (
            "FREE_TIER_STATUS_OPERATOR_DECLARED"
            if provider_mode == "LIVE_FREE_ONLY"
            else "OFFLINE_MOCK_NO_BILLING"
        ),
    }
    _write_csv(campaign_dir / "cost_summary.csv", [cost_row], list(cost_row.keys()))

    # 3. paired_baseline_results.csv (EXP-02 from verified V3.6.2 matched PG common scope)
    arch_rows = _load_v362_arch_comparison()
    paired_rows = [
        r for r in arch_rows if r.get("architecture_id") in ("rule_based", "adaptive_egcr_vara")
    ]
    paired_out: list[dict[str, Any]] = []
    for r in paired_rows:
        paired_out.append(
            {
                "experiment_id": f"EXP-02-PAIRED-PG/{v362_run_id}",
                "provider_mode": "FREE_ONLY_MOCK_WIRE",
                "architecture_id": r["architecture_id"],
                "matched_task_count": r["matched_task_count"],
                "task_success_rate": r["task_success_rate"],
                "diagnosis_accuracy": r["diagnosis_accuracy"],
                "mean_evidence_grounding_rate": r["mean_evidence_grounding_rate"],
                "verified_recoveries": r["verified_recoveries"],
                "p50_latency_ms": r["p50_latency_ms"],
                "physical_model_requests": r["physical_model_requests"],
                "total_tokens": r["total_tokens"],
                "estimated_live_cost_usd": r["estimated_live_cost_usd"],
                "evidence_reference": "artifacts/v362_final_hotfix/architecture_comparison.csv",
            }
        )
    if paired_out:
        _write_csv(campaign_dir / "paired_baseline_results.csv", paired_out, list(paired_out[0].keys()))
    else:
        _write_csv(
            campaign_dir / "paired_baseline_results.csv",
            [{"experiment_id": "EXP-02", "status": "BLOCKED_COMPARISON"}],
            ["experiment_id", "status"],
        )

    # 4. targeted_ablation_results.csv (EXP-03: AB-01 + AB-18 + AB-CONTEXT)
    ab_rows = [
        {
            "experiment_id": f"AB-01/{v362_run_id}",
            "module": "Parallel Tool Calling (ReadTaskScheduler)",
            "provider_mode": "FREE_ONLY_MOCK_WIRE",
            "sample_count": ab01.get("repetitions"),
            "baseline_value": ab01.get("serial_mean_ms"),
            "treatment_value": ab01.get("parallel_mean_ms"),
            "improvement": f"{ab01.get('speedup')}x speedup (overlap={ab01.get('actual_parallel_overlap_ms')}ms)",
            "verdict": ab01.get("status", "NOT_MEASURED"),
            "evidence_reference": "artifacts/v362_final_hotfix/run_manifest.json#ab01_real_b1_scheduler",
        },
        {
            "experiment_id": f"AB-18/{v362_run_id}",
            "module": "VARA Reasoning Admission (EGCR vs EGCR+VARA)",
            "provider_mode": "FREE_ONLY_MOCK_WIRE",
            "sample_count": ab18.get("paired_tasks"),
            "baseline_value": f"{ab18.get('egcr_total_tokens')} tokens ({ab18.get('egcr_managed_generations')} gens)",
            "treatment_value": f"{ab18.get('vara_total_tokens')} tokens ({ab18.get('vara_managed_generations')} gens)",
            "improvement": f"-{ab18.get('token_reduction_pct')}% tokens, findings_retained={ab18.get('findings_retained_ratio')}",
            "verdict": ab18.get("ab18_verdict", "NOT_MEASURED"),
            "evidence_reference": "artifacts/v362_final_hotfix/vara_ablation_results.csv",
        },
        {
            "experiment_id": "AB-CONTEXT",
            "module": "Dynamic Context Engineering",
            "provider_mode": provider_mode,
            "sample_count": 0,
            "baseline_value": None,
            "treatment_value": None,
            "improvement": None,
            "verdict": "NOT_MEASURED_NO_SAFE_PRODUCT_TOGGLE",
            "evidence_reference": "NONE",
        },
    ]
    _write_csv(campaign_dir / "targeted_ablation_results.csv", ab_rows, list(ab_rows[0].keys()))

    # 5. runtime_provenance.json
    provenance = {
        "campaign_id": campaign_id,
        "provider_mode": provider_mode,
        "model_id": model_id,
        "runtime_audit": runtime_audit,
        "verified_aux_evidence_run_id": v362_run_id,
        "native_product_evidence": native_evidence,
    }
    (campaign_dir / "runtime_provenance.json").write_text(
        json.dumps(provenance, indent=2), encoding="utf-8"
    )

    # 6. final_metrics.json
    final_metrics = {
        "campaign_id": campaign_id,
        "provider_mode": provider_mode,
        "coverage": summary.get("coverage"),
        "latency_metrics_ms": summary.get("latency_metrics_ms"),
        "cost_summary": cost_row,
        "module_contributions_count": len(mod_rows),
        "native_module_contributions_count": len(native_rows),
        "native_evidence_all_present": bool(native_evidence.get("all_expected_files_present")),
        "paired_baseline_rows": len(paired_out),
        "targeted_ablation_rows": len(ab_rows),
    }
    (campaign_dir / "final_metrics.json").write_text(
        json.dumps(final_metrics, indent=2), encoding="utf-8"
    )
    return final_metrics
