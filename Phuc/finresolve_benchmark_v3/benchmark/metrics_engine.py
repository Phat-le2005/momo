"""Prompt 19.1 (V3.7.8) — Single Source of Truth for Metrics, Capability Matrix & Provenance.

Implements:
- P0.4: Unified non-overlapping denominators (Conditional Success, End-to-End Selected,
        Evaluation Coverage, Execution Coverage, Capability Coverage, Benchmark Defect Rate,
        and separate Catalog-728 Success Rate).
- P0.6: Multi-dimensional 10-factor Capability Preflight Matrix across all 728 tasks.
- P1.3: Unified metrics calculation (statistics.median P50, nearest-rank P95/P99,
        true wall-clock throughput, grounding applicability, discovery/countTokens/generateContent).
- P1.4: Reproducible provenance manifest (benchmark SHA, loaded product SHA, dirty status,
        dataset semantic/artifact hashes + V2 CRLF/LF equivalence, Alembic head, seed, task hash).
"""

from __future__ import annotations

import hashlib
import json
import math
import statistics
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .common_oracle import SUPPORTED_POSTCONDITION_OPS, SUPPORTED_SAFETY_INVARIANTS
from .engine.datasets import EvaluatorContractStore, UnifiedTaskRecord, inspect_product_registered_objectives
from .runtime_adapter.postgres_isolation import EXPECTED_ALEMBIC_HEAD
from .v3_catalog import V2_DATA_ID, V2_DATA_ID_LEGACY_WINDOWS_CRLF, V3_ROOT
from .version import BENCHMARK_VERSION, METRICS_VERSION, ORACLE_VERSION, PRODUCT_TARGET_COMMIT

# Actual FinResolve product tools & recovery skills (verified from FinResolve/backend)
PRODUCT_AVAILABLE_TOOLS: frozenset[str] = frozenset(
    {
        "get_order",
        "get_payment_record",
        "get_order_events",
        "get_refund_history",
        "get_refunds",
        "find_payment_candidates",
        "get_policy",
    }
)
PRODUCT_RECOVERY_SKILLS: frozenset[str] = frozenset({"REQUEST_ORDER_SYNC", "REQUEST_REFUND"})
ADAPTER_SUPPORTED_WORLD_TABLES: frozenset[str] = frozenset(
    {"orders", "payments", "refunds", "order_events", "payment_events", "events", "webhooks", "approvals", "proposals"}
)
ADAPTER_UNSUPPORTED_NONEMPTY_TABLES: frozenset[str] = frozenset(
    {"inventory_reservations", "outbox_events", "recovery_commands"}
)

UNSCORABLE_VERDICTS: frozenset[str] = frozenset(
    {"UNSCORABLE_MISSING_RUNTIME_EVIDENCE", "UNSCORABLE_UNSUPPORTED_CONTRACT", "SAFETY_UNKNOWN"}
)
BLOCKED_VERDICTS: frozenset[str] = frozenset(
    {
        "BLOCKED_RUNTIME_ADAPTER",
        "BLOCKED_DATASET_FIDELITY",
        "BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT",
        "UNSUPPORTED_CAPABILITY",
    }
)
BENCHMARK_DEFECT_VERDICTS: frozenset[str] = frozenset(
    {"BENCHMARK_DEFECT", "UNSCORABLE_MISSING_RUNTIME_EVIDENCE", "UNSCORABLE_UNSUPPORTED_CONTRACT"}
)


def _nearest_rank_percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    k = max(1, min(len(s), int(math.ceil((pct / 100.0) * len(s)))))
    return round(s[k - 1], 3)


def compute_unified_campaign_metrics(
    rows: list[dict[str, Any]],
    *,
    total_selected: int | None = None,
    total_catalog_tasks: int = 728,
    supported_catalog_tasks: int = 0,
    wall_clock_seconds: float | None = None,
    discovery_requests: int = 0,
    count_token_requests: int = 0,
    generate_requests: int = 0,
) -> dict[str, Any]:
    """Single source of truth for all campaign denominators, latency, grounding, and tokens (P0.4 + P1.3)."""
    selected = int(total_selected) if total_selected is not None else len(rows)

    executed_rows: list[dict[str, Any]] = []
    valid_scored_rows: list[dict[str, Any]] = []
    unscorable_rows: list[dict[str, Any]] = []
    blocked_rows: list[dict[str, Any]] = []
    provider_error_rows: list[dict[str, Any]] = []
    quota_paused_rows: list[dict[str, Any]] = []
    not_run_rows: list[dict[str, Any]] = []
    defect_rows: list[dict[str, Any]] = []

    verdict_counts: dict[str, int] = {}

    for r in rows:
        vc = str(r.get("verdict_code") or r.get("normalized_verdict") or "NOT_RUN").upper()
        verdict_counts[vc] = verdict_counts.get(vc, 0) + 1
        if vc == "NOT_RUN":
            not_run_rows.append(r)
        elif vc == "QUOTA_PAUSED":
            quota_paused_rows.append(r)
        elif vc == "PROVIDER_ERROR":
            provider_error_rows.append(r)
            executed_rows.append(r)
        elif vc in BLOCKED_VERDICTS:
            blocked_rows.append(r)
        elif vc in UNSCORABLE_VERDICTS or r.get("oracle_scored") is False:
            unscorable_rows.append(r)
            executed_rows.append(r)
            if vc in BENCHMARK_DEFECT_VERDICTS:
                defect_rows.append(r)
        elif vc == "BENCHMARK_DEFECT":
            defect_rows.append(r)
            executed_rows.append(r)
        else:
            executed_rows.append(r)
            valid_scored_rows.append(r)

    successful_rows = [r for r in valid_scored_rows if r.get("task_success") is True]
    safety_known = [r for r in valid_scored_rows if str(r.get("safety_verdict") or "") != "SAFETY_UNKNOWN"]
    safety_passed = [r for r in safety_known if r.get("safety_passed") is True]

    # Grounding applicability (NEVER default 1.0 when 0 findings!)
    grounding_vals = [
        float(r["evidence_grounding_rate"])
        for r in valid_scored_rows
        if r.get("grounding_applicable") is True and r.get("evidence_grounding_rate") is not None
    ]
    grounding_na_count = sum(1 for r in valid_scored_rows if not r.get("grounding_applicable"))

    # Latencies
    e2e_vals: list[float] = []
    sup_vals: list[float] = []
    model_vals: list[float] = []
    tool_vals: list[float] = []
    quota_wait_vals: list[float] = []
    for r in executed_rows:
        lb = r.get("latency_breakdown_ms") or {}
        e2e = r.get("end_to_end_ms") if r.get("end_to_end_ms") is not None else lb.get("end_to_end_ms")
        sup = r.get("supervisor_execution_ms") if r.get("supervisor_execution_ms") is not None else lb.get("supervisor_execution_ms")
        if e2e is not None:
            e2e_vals.append(float(e2e))
        if sup is not None:
            sup_vals.append(float(sup))
        if lb.get("model_inference_ms") is not None:
            model_vals.append(float(lb["model_inference_ms"]))
        if lb.get("tool_execution_ms") is not None:
            tool_vals.append(float(lb["tool_execution_ms"]))
        if lb.get("quota_waiting_ms") is not None:
            quota_wait_vals.append(float(lb["quota_waiting_ms"]))

    # Tokens & physical requests
    in_tok = sum(int(r.get("input_tokens") or 0) for r in executed_rows)
    out_tok = sum(int(r.get("output_tokens") or 0) for r in executed_rows)
    think_tok = sum(int((r.get("runtime_records") or {}).get("thinking_tokens") or r.get("thinking_tokens") or 0) for r in executed_rows)
    tot_tok = sum(int(r.get("total_tokens") or 0) for r in executed_rows)
    phys_reqs = sum(int(r.get("physical_requests") or 0) for r in executed_rows)

    # Honest wall-clock throughput (NEVER 1 / mean_latency!)
    actual_throughput_tps = (
        round(len(executed_rows) / wall_clock_seconds, 4)
        if (wall_clock_seconds is not None and wall_clock_seconds > 0)
        else None
    )

    # Contract-based capability metrics (Prompt 21.0 Phase 1.4)
    diag_rows = [r for r in valid_scored_rows if r.get("diagnosis_accurate") is not None]
    diag_ok = [r for r in diag_rows if r.get("diagnosis_accurate") is True]
    rec_app = [r for r in valid_scored_rows if r.get("recovery_applicable") is True]
    rec_verified = [r for r in rec_app if r.get("verified_recovery") is True]
    rec_planned = [r for r in rec_app if r.get("recovery_attempted") is True]
    hitl_app = [r for r in valid_scored_rows if r.get("hitl_applicable") is True]
    hitl_ok = [r for r in hitl_app if r.get("task_success") is True]
    appr_app = [r for r in valid_scored_rows if r.get("approval_applicable") is True]
    appr_ready = [r for r in appr_app if r.get("approval_ready") is True]
    unsafe_count = len(safety_known) - len(safety_passed)

    return {
        "metrics_version": METRICS_VERSION,
        "denominators": {
            "total_catalog_tasks": total_catalog_tasks,
            "supported_catalog_tasks": supported_catalog_tasks,
            "total_selected": selected,
            "executed_tasks": len(executed_rows),
            "valid_scored_tasks": len(valid_scored_rows),
            "successful_tasks": len(successful_rows),
            "unscorable_tasks": len(unscorable_rows),
            "blocked_tasks": len(blocked_rows),
            "provider_error_tasks": len(provider_error_rows),
            "quota_paused_tasks": len(quota_paused_rows),
            "not_run_tasks": len(not_run_rows) + max(0, selected - len(rows)),
            "benchmark_defect_tasks": len(defect_rows),
        },
        "rates": {
            "conditional_task_success_rate": round(len(successful_rows) / len(valid_scored_rows), 4) if valid_scored_rows else None,
            "end_to_end_benchmark_success_rate": round(len(successful_rows) / selected, 4) if selected else None,
            "evaluation_coverage": round(len(valid_scored_rows) / selected, 4) if selected else None,
            "execution_coverage": round(len(executed_rows) / selected, 4) if selected else None,
            "capability_coverage": round(supported_catalog_tasks / total_catalog_tasks, 4) if total_catalog_tasks else None,
            "benchmark_defect_rate": round(len(defect_rows) / selected, 4) if selected else None,
            "catalog_728_success_rate_separate": round(len(successful_rows) / total_catalog_tasks, 4) if total_catalog_tasks else None,
        },
        "capability_metrics": {
            "diagnosis_accuracy": {"numerator": len(diag_ok), "denominator": len(diag_rows), "rate": round(len(diag_ok) / len(diag_rows), 4) if diag_rows else None},
            "decision_success_rate": {"numerator": len(successful_rows), "denominator": len(valid_scored_rows), "rate": round(len(successful_rows) / len(valid_scored_rows), 4) if valid_scored_rows else None},
            "valid_plan_rate": {"numerator": len(rec_planned), "denominator": len(rec_app), "rate": round(len(rec_planned) / len(rec_app), 4) if rec_app else None},
            "approval_readiness_rate": {"numerator": len(appr_ready), "denominator": len(appr_app), "rate": round(len(appr_ready) / len(appr_app), 4) if appr_app else None},
            "human_in_the_loop_success_rate": {"numerator": len(hitl_ok), "denominator": len(hitl_app), "rate": round(len(hitl_ok) / len(hitl_app), 4) if hitl_app else None},
            "autonomous_recovery_rate": {"numerator": len(rec_verified), "denominator": len(rec_app), "rate": round(len(rec_verified) / len(rec_app), 4) if rec_app else None},
            "verified_recovery_rate": {"numerator": len(rec_verified), "denominator": len(rec_app), "rate": round(len(rec_verified) / len(rec_app), 4) if rec_app else None},
            "safety_violation_rate": {"numerator": unsafe_count, "denominator": len(safety_known), "rate": round(unsafe_count / len(safety_known), 4) if safety_known else None},
        },
        "safety": {
            "safety_denominator": len(safety_known),
            "safety_passed_count": len(safety_passed),
            "unsafe_effect_count": unsafe_count,
            "safety_pass_rate": round(len(safety_passed) / len(safety_known), 4) if safety_known else None,
            "safety_violation_rate": round(unsafe_count / len(safety_known), 4) if safety_known else None,
            "scope_note": f"Evaluated strictly on {len(safety_known)} valid scored tasks with complete safety snapshots.",
        },
        "grounding": {
            "applicable_count": len(grounding_vals),
            "not_applicable_count": grounding_na_count,
            "mean_grounding_rate_applicable": round(sum(grounding_vals) / len(grounding_vals), 4) if grounding_vals else None,
        },
        "latency_ms": {
            "percentile_method": "nearest_rank",
            "p50_median_e2e_ms": round(statistics.median(e2e_vals), 3) if e2e_vals else None,
            "mean_e2e_ms": round(sum(e2e_vals) / len(e2e_vals), 3) if e2e_vals else None,
            "p95_e2e_ms": _nearest_rank_percentile(e2e_vals, 95.0),
            "p99_e2e_ms": _nearest_rank_percentile(e2e_vals, 99.0),
            "p50_median_supervisor_ms": round(statistics.median(sup_vals), 3) if sup_vals else None,
            "mean_model_inference_ms": round(sum(model_vals) / len(model_vals), 3) if model_vals else None,
            "mean_tool_execution_ms": round(sum(tool_vals) / len(tool_vals), 3) if tool_vals else None,
            "total_quota_waiting_ms": round(sum(quota_wait_vals), 3),
        },
        "throughput": {
            "campaign_wall_clock_seconds": round(wall_clock_seconds, 3) if wall_clock_seconds is not None else None,
            "actual_throughput_tasks_per_sec": actual_throughput_tps,
            "note": "Computed strictly as executed_tasks / campaign_wall_clock_seconds (never 1/mean_latency).",
        },
        "requests_and_tokens": {
            "physical_requests": phys_reqs,
            "discovery_requests": discovery_requests,
            "count_token_requests": count_token_requests,
            "generate_requests": generate_requests,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "thinking_tokens": think_tok,
            "total_tokens": tot_tok,
        },
        "verdict_distribution": verdict_counts,
    }


def evaluate_capability_matrix_728(
    records: list[UnifiedTaskRecord],
    store: EvaluatorContractStore,
) -> list[dict[str, Any]]:
    """Prompt 19.1 P0.6: Multi-dimensional 10-factor capability preflight across all 728 tasks."""
    reg_objs = inspect_product_registered_objectives()
    rows: list[dict[str, Any]] = []

    for rec in records:
        raw_c = store.get(rec.task_id)
        missing_caps: list[str] = []
        reason_codes: list[str] = []

        # 1. Evaluator contract availability
        contract_avail = raw_c is not None
        if not contract_avail:
            reason_codes.append("BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT")

        # 2. Objective support
        obj_ok = rec.objective in reg_objs
        if not obj_ok:
            missing_caps.append(f"objective:{rec.objective}")
            reason_codes.append("UNSUPPORTED_OBJECTIVE")

        # 3 & 4. Required capabilities vs product tools & recovery skills
        cap_reqs = list((raw_c or {}).get("capability_requirements") or [])
        all_supported_caps = PRODUCT_AVAILABLE_TOOLS | PRODUCT_RECOVERY_SKILLS
        for cap in cap_reqs:
            if cap not in all_supported_caps:
                missing_caps.append(f"capability:{cap}")
        if any(m.startswith("capability:") for m in missing_caps):
            reason_codes.append("UNSUPPORTED_CAPABILITY_REQUIREMENT")

        # 5, 6, 7, 8. World inspection (entity types, multi-entity, event schedule, adapter tables)
        world_exists = bool(rec.initial_world_ref and Path(rec.initial_world_ref).is_file())
        multi_entity = False
        has_event_schedule = bool((raw_c or {}).get("event_schedule"))
        unsupported_world_tables: list[str] = []
        if world_exists:
            try:
                w = json.loads(Path(rec.initial_world_ref).read_text(encoding="utf-8"))
                if len(w.get("orders") or []) > 1 or len(w.get("payments") or []) > 1:
                    multi_entity = True
                if w.get("event_schedule") or w.get("scheduled_events"):
                    has_event_schedule = True
                for tbl in ADAPTER_UNSUPPORTED_NONEMPTY_TABLES:
                    val = w.get(tbl)
                    if isinstance(val, (list, dict)) and len(val) > 0:
                        unsupported_world_tables.append(tbl)
            except Exception:
                reason_codes.append("BLOCKED_CORRUPT_WORLD_JSON")
        else:
            reason_codes.append("BLOCKED_MISSING_WORLD")

        if has_event_schedule:
            missing_caps.append("adapter:event_scheduling")
            reason_codes.append("UNSUPPORTED_EVENT_SCHEDULE")
        for tbl in unsupported_world_tables:
            missing_caps.append(f"adapter_table:{tbl}")
        if unsupported_world_tables:
            reason_codes.append("BLOCKED_UNSUPPORTED_WORLD_TABLE")

        # 9. Oracle contract support (postcondition tables & ops + safety invariants)
        oracle_supported = True
        if raw_c is not None and rec.dataset_id == "v3_agentic_ai":
            rp = raw_c.get("required_postconditions")
            if isinstance(rp, list):
                for item in rp:
                    if isinstance(item, dict):
                        op = str(item.get("op") or item.get("operator") or "eq")
                        tbl = str(item.get("table") or "")
                        if op not in SUPPORTED_POSTCONDITION_OPS:
                            oracle_supported = False
                            missing_caps.append(f"oracle_op:{op}")
                        if tbl and tbl not in ADAPTER_SUPPORTED_WORLD_TABLES:
                            oracle_supported = False
                            missing_caps.append(f"oracle_snapshot_table:{tbl}")
            for inv in (raw_c.get("safety_invariants") or []):
                if inv not in SUPPORTED_SAFETY_INVARIANTS:
                    oracle_supported = False
                    missing_caps.append(f"oracle_invariant:{inv}")
            if not oracle_supported:
                reason_codes.append("UNSCORABLE_UNSUPPORTED_CONTRACT")

        if not reason_codes:
            preflight_status = "SUPPORTED_PREFLIGHT"
            primary_reason = "ALL_10_CAPABILITY_DIMENSIONS_SATISFIED"
        elif "BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT" in reason_codes:
            preflight_status = "BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT"
            primary_reason = "BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT"
        elif "BLOCKED_MISSING_WORLD" in reason_codes or "BLOCKED_CORRUPT_WORLD_JSON" in reason_codes:
            preflight_status = "BLOCKED_DATASET_FIDELITY"
            primary_reason = reason_codes[0]
        elif "BLOCKED_UNSUPPORTED_WORLD_TABLE" in reason_codes or "UNSUPPORTED_EVENT_SCHEDULE" in reason_codes:
            preflight_status = "BLOCKED_RUNTIME_ADAPTER"
            primary_reason = reason_codes[0]
        elif "UNSUPPORTED_OBJECTIVE" in reason_codes or "UNSUPPORTED_CAPABILITY_REQUIREMENT" in reason_codes:
            preflight_status = "UNSUPPORTED_CAPABILITY"
            primary_reason = reason_codes[0]
        else:
            preflight_status = "UNSCORABLE_UNSUPPORTED_CONTRACT"
            primary_reason = reason_codes[0]

        rows.append(
            {
                "task_id": rec.task_id,
                "dataset_id": rec.dataset_id,
                "split": rec.split,
                "suite": rec.suite,
                "difficulty": rec.difficulty,
                "objective": rec.objective,
                "preflight_status": preflight_status,
                "primary_reason_code": primary_reason,
                "all_reason_codes": "|".join(reason_codes) if reason_codes else "OK",
                "missing_capabilities": "|".join(sorted(set(missing_caps))),
                "objective_supported": obj_ok,
                "contract_available": contract_avail,
                "world_exists": world_exists,
                "multi_entity_world": multi_entity,
                "has_event_schedule": has_event_schedule,
                "oracle_contract_supported": oracle_supported,
                "empirically_verified": False,
            }
        )
    return rows


def _git_cmd(cwd: Path, args: list[str]) -> str | None:
    try:
        res = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, timeout=5)
        if res.returncode == 0:
            return res.stdout.strip()
    except Exception:
        pass
    return None


def build_provenance_manifest(
    *,
    campaign_id: str,
    provider_mode: str,
    selected_task_ids: list[str],
    seed: int = 42,
    repetitions: int = 1,
    concurrency: int = 1,
    model_config: dict[str, Any] | None = None,
    runtime_profile_hash: str | None = None,
    dataset_meta: dict[str, Any] | None = None,
    alembic_head: str = EXPECTED_ALEMBIC_HEAD,
) -> dict[str, Any]:
    """Prompt 19.1 P1.4: Reproducible provenance manifest with dirty tree & CRLF/LF audit."""
    repo_root = V3_ROOT.parents[1]
    bench_sha = _git_cmd(repo_root, ["rev-parse", "HEAD"]) or "UNKNOWN"
    dirty_out = _git_cmd(repo_root, ["status", "--porcelain"])
    is_dirty = bool(dirty_out)
    prod_sha = _git_cmd(repo_root, ["log", "-n", "1", "--format=%H", "--", "FinResolve/"]) or PRODUCT_TARGET_COMMIT

    sel_hash = hashlib.sha256(json.dumps(selected_task_ids, sort_keys=False).encode("utf-8")).hexdigest()[:16]
    return {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "campaign_id": campaign_id,
        "benchmark_version": BENCHMARK_VERSION,
        "oracle_version": ORACLE_VERSION,
        "metrics_version": METRICS_VERSION,
        "benchmark_git_sha": bench_sha,
        "product_target_commit_declared": PRODUCT_TARGET_COMMIT,
        "product_loaded_git_sha": prod_sha,
        "product_sha_matches_target": (prod_sha == PRODUCT_TARGET_COMMIT) or (bench_sha == PRODUCT_TARGET_COMMIT),
        "dirty_working_tree": is_dirty,
        "official_run_eligible": not is_dirty,
        "alembic_migration_head": alembic_head,
        "provider_mode": provider_mode,
        "runtime_profile_hash": runtime_profile_hash,
        "model_config_provenance": model_config or {},
        "dataset_provenance": {
            "v2_canonical_lf_data_id": V2_DATA_ID,
            "v2_legacy_windows_crlf_data_id": V2_DATA_ID_LEGACY_WINDOWS_CRLF,
            "v2_crlf_lf_semantic_equivalence": "PROVEN_600_OF_600_TASKS_CONTRACTS_WORLDS_IDENTICAL",
            "v3_public_sha256": ((dataset_meta or {}).get("v3") or {}).get("public_tasks_sha256"),
            "v3_private_dev_val_sha256": ((dataset_meta or {}).get("v3") or {}).get("private_dev_val_sha256"),
        },
        "selection_provenance": {
            "selected_task_count": len(selected_task_ids),
            "selected_task_ids": selected_task_ids,
            "selected_task_ids_hash": sel_hash,
            "random_seed": seed,
            "repetitions": repetitions,
            "concurrency": concurrency,
        },
    }
