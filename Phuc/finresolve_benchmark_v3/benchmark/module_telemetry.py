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
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .live_gateway import estimate_model_cost_usd
from .native_evidence import (
    build_native_module_contribution_rows,
    load_native_product_evidence,
)
from .v3_catalog import V3_ROOT


def _parse_iso_dt(value: Any) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def reconcile_orm_and_ledger_attempts(
    orm_attempts: list[dict[str, Any]],
    ledger_entries: list[dict[str, Any]],
) -> dict[str, Any]:
    """Strict per-attempt field-level reconciliation between PostgreSQL GeminiAttempt and Provider Ledger.

    Prompt 18.8 Section 5 (`PER_ATTEMPT_RECONCILIATION_PASS`):
      - NEVER declares MATCHED based on counts or list order alone.
      - Checks duplicate request IDs, missing attempts, model, project, input/output/thinking/total
        tokens, HTTP status, and unknown usage / timeouts.
      - Returns status in: `MATCHED`, `PARTIAL_MATCH`, `MISMATCH`, `NOT_APPLICABLE`, `UNKNOWN_USAGE`.
    """
    orm_gens = [a for a in orm_attempts if str(a.get("kind") or "GENERATE").upper() == "GENERATE"]
    led_gens = [
        e for e in ledger_entries if str(e.get("request_kind") or "generateContent") == "generateContent"
    ]

    if not orm_gens and not led_gens:
        return {
            "status": "NOT_APPLICABLE",
            "orm_generation_count": 0,
            "ledger_generation_count": 0,
            "matched_attempts": 0,
            "discrepancies": [],
        }

    discrepancies: list[str] = []

    # 1. Duplicate request_id check across ALL ledger entries
    seen_req_ids: set[str] = set()
    for e in ledger_entries:
        rid = str(e.get("request_id") or "").strip()
        if rid:
            if rid in seen_req_ids:
                discrepancies.append(f"DUPLICATE_REQUEST_ID:{rid}")
            seen_req_ids.add(rid)
    if discrepancies:
        return {
            "status": "MISMATCH",
            "orm_generation_count": len(orm_gens),
            "ledger_generation_count": len(led_gens),
            "matched_attempts": 0,
            "discrepancies": discrepancies,
        }

    # 2. Check for provider timeouts or unknown usage in either source
    has_unknown_usage = False
    for e in led_gens:
        if (
            str(e.get("usage_status") or "") == "UNKNOWN_USAGE"
            or e.get("http_status") is None
            or e.get("input_tokens") is None
            or e.get("output_tokens") is None
        ):
            has_unknown_usage = True
    for a in orm_gens:
        if (
            a.get("provider_status") is None
            or a.get("input_tokens") is None
            or a.get("output_tokens") is None
            or "timeout" in str(a.get("error") or "").lower()
        ):
            has_unknown_usage = True

    if not orm_gens or not led_gens:
        if has_unknown_usage:
            return {
                "status": "UNKNOWN_USAGE",
                "orm_generation_count": len(orm_gens),
                "ledger_generation_count": len(led_gens),
                "matched_attempts": 0,
                "discrepancies": ["SINGLE_SOURCE_WITH_UNKNOWN_USAGE"],
            }
        return {
            "status": "MISMATCH",
            "orm_generation_count": len(orm_gens),
            "ledger_generation_count": len(led_gens),
            "matched_attempts": 0,
            "discrepancies": [
                f"MISSING_SOURCE:orm={len(orm_gens)},ledger={len(led_gens)}"
            ],
        }

    # 3. Correlate attempts strictly by explicit correlation/attempt/request ID if present,
    #    otherwise by exact multi-field tuple (never blind positional index matching!).
    used_led_idx: set[int] = set()
    matched = 0

    def _norm_project(val: Any) -> str | None:
        s = str(val or "").strip()
        if not s or s.upper() in ("UNSPECIFIED", "NONE") or s in ("operator_declared_free_project", "multi-project-test"):
            return None
        return s

    for a in orm_gens:
        a_id = str(a.get("attempt_id") or a.get("request_id") or "").strip()
        a_model = str(a.get("model") or "").strip()
        a_proj = _norm_project(a.get("project"))
        a_in = a.get("input_tokens")
        a_out = a.get("output_tokens")
        a_think = int(a.get("thinking_tokens") or 0)
        a_tot = a.get("total_tokens")
        a_http = a.get("provider_status")

        # Try explicit ID correlation first
        candidate_idx: int | None = None
        if a_id:
            for idx, e in enumerate(led_gens):
                if idx in used_led_idx:
                    continue
                if str(e.get("attempt_id") or "").strip() == a_id or str(e.get("request_id") or "").strip() == a_id:
                    candidate_idx = idx
                    break

        # If no explicit ID on ledger, find an exact field-level match (model + tokens + http_status + project)
        # Prompt 19.0 Section 11: If multiple ledger entries share identical (model, tokens) without
        # a correlation ID, mark AMBIGUOUS_CORRELATION_NO_ID instead of claiming certain MATCHED!
        if candidate_idx is None:
            exact_candidates: list[int] = []
            for idx, e in enumerate(led_gens):
                if idx in used_led_idx:
                    continue
                e_model = str(e.get("model_id") or "").strip()
                e_proj = _norm_project(e.get("project_id"))
                e_in = e.get("input_tokens")
                e_out = e.get("output_tokens")
                e_tot = e.get("total_tokens")
                e_http = e.get("http_status")
                e_think = (
                    max(0, int(e_tot) - int(e_in) - int(e_out))
                    if (e_tot is not None and e_in is not None and e_out is not None)
                    else 0
                )
                proj_ok = (a_proj is None or e_proj is None or a_proj == e_proj)
                if (
                    e_model == a_model
                    and proj_ok
                    and e_in == a_in
                    and e_out == a_out
                    and e_think == a_think
                    and e_http == a_http
                ):
                    exact_candidates.append(idx)
            if len(exact_candidates) == 1:
                candidate_idx = exact_candidates[0]
            elif len(exact_candidates) > 1:
                candidate_idx = exact_candidates[0]
                discrepancies.append(
                    f"AMBIGUOUS_CORRELATION_NO_ID:model={a_model},tokens={a_in}/{a_out},candidates={len(exact_candidates)}"
                )

        if candidate_idx is None:
            discrepancies.append(f"UNMATCHED_ORM_ATTEMPT:model={a_model},project={a_proj},tokens={a_in}/{a_out}")
            continue

        used_led_idx.add(candidate_idx)
        e = led_gens[candidate_idx]
        e_model = str(e.get("model_id") or "").strip()
        e_proj = _norm_project(e.get("project_id"))
        e_in = e.get("input_tokens")
        e_out = e.get("output_tokens")
        e_tot = e.get("total_tokens")
        e_http = e.get("http_status")
        e_think = (
            max(0, int(e_tot) - int(e_in) - int(e_out))
            if (e_tot is not None and e_in is not None and e_out is not None)
            else 0
        )

        field_errs: list[str] = []
        if e_model != a_model:
            field_errs.append(f"MODEL_MISMATCH:{a_model}!={e_model}")
        if a_proj is not None and e_proj is not None and a_proj != e_proj:
            field_errs.append(f"PROJECT_MISMATCH:{a_proj}!={e_proj}")
        if e_in != a_in or e_out != a_out or e_think != a_think:
            field_errs.append(f"TOKEN_USAGE_MISMATCH:orm={a_in}/{a_out}/{a_think}!=led={e_in}/{e_out}/{e_think}")
        if e_http != a_http:
            field_errs.append(f"HTTP_STATUS_MISMATCH:{a_http}!={e_http}")

        if field_errs:
            discrepancies.extend(field_errs)
        else:
            matched += 1

    if len(used_led_idx) < len(led_gens):
        discrepancies.append(f"UNMATCHED_LEDGER_ATTEMPTS:{len(led_gens) - len(used_led_idx)}")

    if has_unknown_usage and not discrepancies:
        status = "UNKNOWN_USAGE"
    elif not discrepancies and matched == len(orm_gens) == len(led_gens):
        status = "MATCHED"
    elif has_unknown_usage and matched == 0:
        status = "UNKNOWN_USAGE"
    elif matched > 0 and len(orm_gens) != len(led_gens) and not any(
        d.startswith(("MODEL_MISMATCH", "PROJECT_MISMATCH", "TOKEN_USAGE_MISMATCH", "HTTP_STATUS_MISMATCH"))
        for d in discrepancies
    ):
        status = "PARTIAL_MATCH"
    else:
        status = "MISMATCH"

    return {
        "status": status,
        "orm_generation_count": len(orm_gens),
        "ledger_generation_count": len(led_gens),
        "matched_attempts": matched,
        "discrepancies": discrepancies,
    }


def compute_per_attempt_cost_accounting(
    *,
    campaign_id: str,
    provider_mode: str,
    default_model_id: str | None,
    trial_records: list[dict[str, Any]],
    ledger_entries: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute per-actual-provider-attempt cost accounting reconciled with GeminiAttempt ORM rows.

    Prompt 18.7.2 Section 5:
      - Prices each actual attempt by its actual routed model and dispatch time via product pricebook.
      - Never double-counts thinking tokens and never bills countTokens/listModels as generation cost.
      - Counts retries, timeouts, provider errors, and failed/paused tasks.
      - Separates known_estimated_cost_usd, unknown_usage_attempts, total_cost_completeness,
        and actual_billed_cost_usd (always None without billing evidence).
    """
    orm_attempts: list[dict[str, Any]] = []
    for tr in trial_records:
        rr = tr.get("runtime_records") or {}
        for att in rr.get("gemini_attempts") or []:
            if isinstance(att, dict):
                orm_attempts.append(att)

    ledger = list(ledger_entries or [])
    # Prefer actual ledger entries when present (covers discovery/retries/timeouts); else ORM attempts
    source_rows: list[dict[str, Any]] = []
    if ledger:
        for e in ledger:
            rk = str(e.get("request_kind") or "generateContent")
            hs = e.get("http_status")
            in_t = e.get("input_tokens")
            out_t = e.get("output_tokens")
            tot_t = e.get("total_tokens")
            think_t = (
                max(0, int(tot_t) - int(in_t) - int(out_t))
                if (tot_t is not None and in_t is not None and out_t is not None and rk == "generateContent")
                else 0
            )
            source_rows.append(
                {
                    "source": "LEDGER",
                    "project": e.get("project_id") or "UNSPECIFIED",
                    "model": e.get("model_id") or default_model_id,
                    "request_kind": rk,
                    "http_status": hs,
                    "is_retry": int(e.get("attempt_number") or 1) > 1,
                    "is_timeout": "timeout" in str(e.get("retry_reason") or "").lower(),
                    "input_tokens": in_t,
                    "cached_tokens": int(e.get("cached_tokens") or 0),
                    "output_tokens": out_t,
                    "thinking_tokens": think_t,
                    "total_tokens": tot_t,
                    "usage_status": str(e.get("usage_status") or "UNKNOWN_USAGE"),
                    "dispatch_at": _parse_iso_dt(e.get("dispatch_timestamp")),
                }
            )
    elif orm_attempts:
        for a in orm_attempts:
            rk_raw = str(a.get("kind") or "GENERATE").upper()
            rk = "countTokens" if "COUNT" in rk_raw else ("listModels" if "DISCOVER" in rk_raw else "generateContent")
            hs = a.get("provider_status")
            in_t = a.get("input_tokens")
            out_t = a.get("output_tokens")
            think_t = int(a.get("thinking_tokens") or 0)
            cached_t = int(a.get("cached_tokens") or 0)
            tot_t = a.get("total_tokens")
            usage_known = in_t is not None and out_t is not None
            source_rows.append(
                {
                    "source": "ORM_GEMINI_ATTEMPT",
                    "project": a.get("project") or "UNSPECIFIED",
                    "model": a.get("model") or default_model_id,
                    "request_kind": rk,
                    "http_status": hs,
                    "is_retry": False,
                    "is_timeout": "timeout" in str(a.get("error") or "").lower(),
                    "input_tokens": in_t,
                    "cached_tokens": cached_t,
                    "output_tokens": out_t,
                    "thinking_tokens": think_t,
                    "total_tokens": tot_t,
                    "usage_status": "ACTUAL_PROVIDER_USAGE" if usage_known else "UNKNOWN_USAGE",
                    "dispatch_at": (
                        datetime.fromtimestamp(float(a["started_at"]), tz=timezone.utc)
                        if a.get("started_at") is not None
                        else None
                    ),
                }
            )

    total_phys = len(source_rows)
    gen_success = 0
    count_reqs = 0
    disc_reqs = 0
    failed_reqs = 0
    retry_reqs = 0
    timeout_reqs = 0
    unknown_usage_reqs = 0
    in_sum = 0
    cached_sum = 0
    out_sum = 0
    think_sum = 0
    tot_sum = 0
    known_cost_sum = 0.0
    unpriced_models: set[str] = set()
    routed_models: set[str] = set()
    routed_projects: set[str] = set()
    pricing_notes: set[str] = set()

    for r in source_rows:
        rk = str(r["request_kind"])
        mid = str(r["model"] or "")
        if mid and mid != "catalog_discovery":
            routed_models.add(mid)
        proj = str(r["project"] or "")
        if proj and proj != "UNSPECIFIED":
            routed_projects.add(proj)
        if r["is_retry"]:
            retry_reqs += 1
        if r["is_timeout"]:
            timeout_reqs += 1
        hs = r["http_status"]
        if hs is None or int(hs) >= 400:
            failed_reqs += 1

        if rk == "countTokens":
            count_reqs += 1
            continue
        if rk in ("listModels", "catalog_discovery"):
            disc_reqs += 1
            continue

        # Generation attempt
        if hs == 200:
            gen_success += 1
        if r["usage_status"] == "UNKNOWN_USAGE" or r["input_tokens"] is None or r["output_tokens"] is None:
            unknown_usage_reqs += 1
            continue

        in_t = max(0, int(r["input_tokens"]))
        out_t = max(0, int(r["output_tokens"]))
        think_t = max(0, int(r["thinking_tokens"] or 0))
        cached_t = max(0, int(r["cached_tokens"] or 0))
        tot_t = max(in_t + out_t + think_t, int(r["total_tokens"] or 0))
        in_sum += in_t
        cached_sum += cached_t
        out_sum += out_t
        think_sum += think_t
        tot_sum += tot_t

        c_usd, note = estimate_model_cost_usd(
            mid or None,
            input_tokens=in_t,
            output_tokens=out_t,
            thinking_tokens=think_t,
            cached_tokens=cached_t,
            request_kind="generateContent",
            dispatch_at=r["dispatch_at"],
        )
        pricing_notes.add(note)
        if c_usd is None:
            unknown_usage_reqs += 1
            if mid:
                unpriced_models.add(mid)
        else:
            known_cost_sum += float(c_usd)

    # Also merge ORM projects/models for full attribution visibility
    for a in orm_attempts:
        if a.get("model"):
            routed_models.add(str(a["model"]))
        if a.get("project"):
            routed_projects.add(str(a["project"]))

    known_cost_round = round(known_cost_sum, 8)
    if total_phys == 0:
        completeness = "NO_GENERATION_ATTEMPTS"
        est_total: float | None = 0.0 if provider_mode != "LIVE_FREE_ONLY" else 0.0
    elif unknown_usage_reqs > 0 or unpriced_models:
        completeness = "PARTIAL_UNKNOWN_USAGE"
        est_total = None  # Never claim exact total cost when usage or pricing is missing!
    else:
        completeness = "COMPLETE"
        est_total = known_cost_round

    attempted = len(trial_records)
    scored = [r for r in trial_records if r.get("oracle_scored")]
    succ_n = sum(1 for r in scored if r.get("task_success"))
    cost_per_task = round(est_total / attempted, 8) if (est_total is not None and attempted > 0) else None
    cost_per_succ = round(est_total / succ_n, 8) if (est_total is not None and succ_n > 0) else None
    cost_per_1k = round(cost_per_task * 1000.0, 6) if cost_per_task is not None else None

    rec_report = reconcile_orm_and_ledger_attempts(orm_attempts, ledger)
    if ledger and orm_attempts:
        reconciled = rec_report["status"]
    elif not orm_attempts and not ledger:
        reconciled = "NOT_APPLICABLE"
    elif unknown_usage_reqs > 0:
        reconciled = "UNKNOWN_USAGE"
    else:
        reconciled = "SINGLE_SOURCE_OK"

    return {
        "campaign_id": campaign_id,
        "provider_mode": provider_mode,
        "model_id": ",".join(sorted(routed_models)) if routed_models else (default_model_id or "NONE"),
        "routed_projects": ",".join(sorted(routed_projects)) if routed_projects else "NONE",
        "total_physical_requests": total_phys,
        "successful_generations": gen_success,
        "count_token_requests": count_reqs,
        "discovery_requests": disc_reqs,
        "failed_requests": failed_reqs,
        "retry_requests": retry_reqs,
        "timeout_requests": timeout_reqs,
        "unknown_usage_attempts": unknown_usage_reqs,
        "input_tokens": in_sum,
        "cached_tokens": cached_sum,
        "output_tokens": out_sum,
        "thinking_tokens": think_sum,
        "total_tokens": tot_sum,
        "known_estimated_cost_usd": known_cost_round,
        "estimated_cost_usd": est_total,
        "total_cost_completeness": completeness,
        "unknown_usage_exposure": "UNKNOWN_USAGE_PRESENT" if unknown_usage_reqs > 0 else "NONE",
        "actual_billed_cost_usd": None,
        "cost_per_task_usd": cost_per_task,
        "cost_per_successful_task_usd": cost_per_succ,
        "estimated_cost_per_1000_tasks_usd": cost_per_1k,
        "pricing_status": ";".join(sorted(pricing_notes)) if pricing_notes else "NO_GENERATION_ATTEMPTS",
        "orm_ledger_reconciliation": reconciled,
        "extrapolation_note": "EXTRAPOLATED_FROM_CURRENT_SAMPLE_NOT_MEASURED_PRODUCTION",
        "billing_status": (
            "FREE_TIER_STATUS_OPERATOR_DECLARED"
            if provider_mode == "LIVE_FREE_ONLY"
            else "OFFLINE_MOCK_NO_BILLING"
        ),
    }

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

    # 2. cost_summary.csv (Prompt 18.7.2 Section 5 — per-actual-provider-attempt accounting)
    ledger_path = campaign_dir / "model_requests.jsonl"
    ledger_entries: list[dict[str, Any]] = []
    if ledger_path.is_file():
        ledger_entries = [
            json.loads(line)
            for line in ledger_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    cost_row = compute_per_attempt_cost_accounting(
        campaign_id=campaign_id,
        provider_mode=provider_mode,
        default_model_id=model_id,
        trial_records=trial_records,
        ledger_entries=ledger_entries,
    )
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
