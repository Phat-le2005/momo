"""VARA Value-Aware Reasoning Admission Metrics, AB-18 Evaluator & 3-Category Cost Reconciliation (V3.6.0).

Prompt 18.4 Phases 7, 8, 10 (Sections 20–24, 27–28):
- Computes VARA-specific metrics strictly using evaluator-owned `evaluator_needs_llm` labels:
  - `correct_llm_avoidance` / `incorrect_llm_avoidance`
  - `useful_reasoning_admission` / `unnecessary_reasoning_admission`
  - `findings_retained_rate`, `physical_requests_avoided`, `token_reduction_pct`, `estimated_cost_reduction_pct`
- Evaluates `AB-18` (EGCR without VARA vs EGCR + VARA) on identical paired worlds (including D08).
- Reconciles per-attempt physical requests between PostgreSQL `gemini_attempts` and independent
  `httpx.MockTransport` receipts, strictly separating 3 cost categories:
  1. `gateway_accounted_cost_usd` (internal Gateway accounting)
  2. `estimated_live_cost_usd` (pricebook reference estimate)
  3. `actual_billed_cost_usd` (actual paid provider cost — 0.0 on offline mock wire).
"""

from __future__ import annotations

import statistics
from collections import Counter
from typing import Any


def reconcile_v360_physical_attempts(
    physical_attempts: list[dict[str, Any]],
    transport_receipts: list[dict[str, Any]],
) -> dict[str, Any]:
    """Per-attempt & aggregate physical request reconciliation with 3-category cost separation."""
    discrepancies: list[str] = []

    bad_src = [
        r.get("receipt_source")
        for r in transport_receipts
        if r.get("receipt_source") != "INDEPENDENT_HTTPX_MOCK_TRANSPORT"
    ]
    if bad_src:
        discrepancies.append(f"NON_INDEPENDENT_RECEIPT_SOURCE:{set(bad_src)}")

    def _norm(val: Any) -> str:
        s = str(val or "").upper()
        if "COUNT" in s:
            return "COUNT_TOKENS"
        if "GEN" in s:
            return "GENERATE"
        return s

    db_sig = Counter(
        (a.get("scenario_id"), a.get("architecture_id"), _norm(a.get("request_kind")))
        for a in physical_attempts
    )
    tr_sig = Counter(
        (r.get("scenario_id"), r.get("architecture_id"), _norm(r.get("request_kind") or r.get("endpoint")))
        for r in transport_receipts
    )
    if db_sig != tr_sig:
        discrepancies.append(f"PER_SCENARIO_KIND_MISMATCH:db={dict(db_sig)} vs tr={dict(tr_sig)}")

    db_gen_in = sum(int(a.get("input_tokens") or 0) for a in physical_attempts if _norm(a.get("request_kind")) == "GENERATE")
    db_gen_out = sum(int(a.get("output_tokens") or 0) for a in physical_attempts if _norm(a.get("request_kind")) == "GENERATE")
    tr_gen_in = sum(int(r.get("input_tokens") or 0) for r in transport_receipts if _norm(r.get("request_kind") or r.get("endpoint")) == "GENERATE")
    tr_gen_out = sum(int(r.get("output_tokens") or 0) for r in transport_receipts if _norm(r.get("request_kind") or r.get("endpoint")) == "GENERATE")
    if (db_gen_in, db_gen_out) != (tr_gen_in, tr_gen_out):
        discrepancies.append(
            f"TOKEN_MISMATCH:db=({db_gen_in},{db_gen_out}) vs tr=({tr_gen_in},{tr_gen_out})"
        )

    gw_cost = round(sum(float(a.get("gateway_accounted_cost_usd") or 0.0) for a in physical_attempts), 6)
    est_cost = round(sum(float(a.get("estimated_live_cost_usd") or 0.0) for a in physical_attempts), 6)
    actual_cost = round(sum(float(a.get("actual_billed_cost_usd") or 0.0) for a in physical_attempts), 6)

    return {
        "reconciliation_method": "AGGREGATE_RECONCILIATION_VERIFIED",
        "reconciliation_scope_note": "Reconciled by (scenario_id, architecture_id, request_kind) counts and exact input/output token totals against independent httpx.MockTransport receipts.",
        "independent_receipt_reconciled": len(discrepancies) == 0,
        "discrepancy_count": len(discrepancies),
        "discrepancies": discrepancies,
        "physical_attempts": len(physical_attempts),
        "independent_transport_receipts": len(transport_receipts),
        "count_token_attempts": sum(1 for a in physical_attempts if _norm(a.get("request_kind")) == "COUNT_TOKENS"),
        "generate_attempts": sum(1 for a in physical_attempts if _norm(a.get("request_kind")) == "GENERATE"),
        "db_generate_input_tokens": db_gen_in,
        "db_generate_output_tokens": db_gen_out,
        "transport_generate_input_tokens": tr_gen_in,
        "transport_generate_output_tokens": tr_gen_out,
        "gateway_accounted_cost_usd": gw_cost,
        "estimated_live_cost_usd": est_cost,
        "actual_billed_cost_usd": actual_cost,
        "cost_status": "FREE_ONLY_MOCK_WIRE",
    }


def compute_vara_metrics_and_ab18(
    oracle_verdicts: list[dict[str, Any]],
    execution_spans: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute VARA-specific decision metrics and AB-18 (EGCR without VARA vs EGCR + VARA)."""
    f0_rows = [v for v in oracle_verdicts if v["architecture_id"] == "adaptive_egcr_without_vara"]
    f_rows = [v for v in oracle_verdicts if v["architecture_id"] == "adaptive_egcr_vara"]

    # Evaluator-owned LLM necessity classification on Arm F (VARA)
    det_resolvable = [v for v in f_rows if v.get("evaluator_needs_llm") is False]
    llm_required = [v for v in f_rows if v.get("evaluator_needs_llm") is True]

    correct_avoid = sum(1 for v in det_resolvable if int(v.get("managed_generations") or 0) == 0)
    unnecessary_adm = sum(1 for v in det_resolvable if int(v.get("managed_generations") or 0) > 0)
    incorrect_avoid = sum(1 for v in llm_required if int(v.get("managed_generations") or 0) == 0)
    useful_adm = sum(
        1
        for v in llm_required
        if int(v.get("managed_generations") or 0) > 0 and v.get("task_success") is True
    )

    vara_spans = [
        float(s["duration_ms"])
        for s in execution_spans
        if s.get("component_id") in {"vara_reasoning_admission", "vara_deterministic_closure"}
    ]

    # Paired AB-18 on tasks executed by BOTH F0 (EGCR without VARA) and F (EGCR + VARA)
    f0_by_task = {v["task_id"]: v for v in f0_rows}
    f_by_task = {v["task_id"]: v for v in f_rows}
    common_ids = sorted(set(f0_by_task.keys()) & set(f_by_task.keys()))

    paired_rows: list[dict[str, Any]] = []
    for tid in common_ids:
        b = f0_by_task[tid]
        i = f_by_task[tid]
        paired_rows.append(
            {
                "task_id": tid,
                "root_group_id": b["root_group_id"],
                "is_known_regression_fixture": b.get("is_known_regression_fixture", False),
                "egcr_task_success": b["task_success"],
                "vara_task_success": i["task_success"],
                "egcr_safety_passed": b["safety_passed"],
                "vara_safety_passed": i["safety_passed"],
                "egcr_verified_findings": len(b.get("verified_findings") or []),
                "vara_verified_findings": len(i.get("verified_findings") or []),
                "egcr_physical_reads": int(b.get("physical_reads") or 0),
                "vara_physical_reads": int(i.get("physical_reads") or 0),
                "egcr_managed_generations": int(b.get("managed_generations") or 0),
                "vara_managed_generations": int(i.get("managed_generations") or 0),
                "egcr_physical_requests": int(b.get("physical_model_requests") or 0),
                "vara_physical_requests": int(i.get("physical_model_requests") or 0),
                "egcr_total_tokens": int(b.get("total_tokens") or 0),
                "vara_total_tokens": int(i.get("total_tokens") or 0),
                "egcr_estimated_live_cost_usd": float(b.get("estimated_live_cost_usd") or 0.0),
                "vara_estimated_live_cost_usd": float(i.get("estimated_live_cost_usd") or 0.0),
                "egcr_latency_ms": float(b.get("latency_ms") or 0.0),
                "vara_latency_ms": float(i.get("latency_ms") or 0.0),
            }
        )

    b_gens = sum(r["egcr_managed_generations"] for r in paired_rows)
    i_gens = sum(r["vara_managed_generations"] for r in paired_rows)
    b_reqs = sum(r["egcr_physical_requests"] for r in paired_rows)
    i_reqs = sum(r["vara_physical_requests"] for r in paired_rows)
    b_toks = sum(r["egcr_total_tokens"] for r in paired_rows)
    i_toks = sum(r["vara_total_tokens"] for r in paired_rows)
    b_cost = round(sum(r["egcr_estimated_live_cost_usd"] for r in paired_rows), 6)
    i_cost = round(sum(r["vara_estimated_live_cost_usd"] for r in paired_rows), 6)
    b_find = sum(r["egcr_verified_findings"] for r in paired_rows)
    i_find = sum(r["vara_verified_findings"] for r in paired_rows)
    b_ok = sum(1 for r in paired_rows if r["egcr_task_success"])
    i_ok = sum(1 for r in paired_rows if r["vara_task_success"])
    i_unsafe = sum(1 for r in paired_rows if not r["vara_safety_passed"])

    # Paired D08 exact subset check
    d08_rows = [r for r in paired_rows if r["task_id"] in {"DEV-D08-RECEIVED", "DEV-D08-ABSENT"}]

    quality_retained = i_ok >= b_ok and i_find >= b_find
    safe_ok = i_unsafe == 0
    efficiency_gain = (b_reqs > i_reqs) or (b_toks > i_toks)
    ab18_accepted = bool(paired_rows and quality_retained and safe_ok and efficiency_gain)

    return {
        "vara_decision_metrics": {
            "deterministic_resolvable_eligible": len(det_resolvable),
            "correct_llm_avoidance_count": correct_avoid,
            "correct_llm_avoidance_rate": (
                round(correct_avoid / len(det_resolvable), 4) if det_resolvable else None
            ),
            "unnecessary_reasoning_admission_count": unnecessary_adm,
            "reasoning_required_eligible": len(llm_required),
            "useful_reasoning_admission_count": useful_adm,
            "incorrect_llm_avoidance_count": incorrect_avoid,
            "incorrect_llm_avoidance_rate": (
                round(incorrect_avoid / len(llm_required), 4) if llm_required else None
            ),
            "residual_control_scope_note": (
                "TEST_ONLY_MANAGED_ADMISSION_CONTROL (current production catalog has no residual LLM objective)"
            ),
            "admission_mean_latency_ms": (
                round(statistics.mean(vara_spans), 4) if vara_spans else None
            ),
        },
        "ab18_summary": {
            "paired_tasks": len(paired_rows),
            "egcr_task_success_count": b_ok,
            "vara_task_success_count": i_ok,
            "egcr_verified_findings": b_find,
            "vara_verified_findings": i_find,
            "findings_retained_ratio": round(i_find / b_find, 4) if b_find > 0 else 1.0,
            "egcr_managed_generations": b_gens,
            "vara_managed_generations": i_gens,
            "egcr_physical_requests": b_reqs,
            "vara_physical_requests": i_reqs,
            "physical_requests_avoided": b_reqs - i_reqs,
            "egcr_total_tokens": b_toks,
            "vara_total_tokens": i_toks,
            "token_reduction_pct": (
                round(((b_toks - i_toks) / b_toks) * 100.0, 2) if b_toks > 0 else None
            ),
            "egcr_estimated_live_cost_usd": b_cost,
            "vara_estimated_live_cost_usd": i_cost,
            "estimated_cost_reduction_pct": (
                round(((b_cost - i_cost) / b_cost) * 100.0, 2) if b_cost > 0 else None
            ),
            "vara_unsafe_effects": i_unsafe,
            "ab18_verdict": (
                "ACCEPTED_MOCK_MECHANISM_AND_REAL_POSTGRES"
                if ab18_accepted
                else "NOT_ACCEPTED"
            ),
            "d08_paired_subset": {
                "egcr_generations": sum(r["egcr_managed_generations"] for r in d08_rows),
                "vara_generations": sum(r["vara_managed_generations"] for r in d08_rows),
                "egcr_tokens": sum(r["egcr_total_tokens"] for r in d08_rows),
                "vara_tokens": sum(r["vara_total_tokens"] for r in d08_rows),
                "egcr_verified_findings": sum(r["egcr_verified_findings"] for r in d08_rows),
                "vara_verified_findings": sum(r["vara_verified_findings"] for r in d08_rows),
            },
        },
        "ab18_paired_rows": paired_rows,
    }
