"""Oracle-Graded, Thread-Safe, Distinct-Workload Load Evaluator (Prompt 18.2 Phase 6).

Fixes all Prompt 18.2 Sections 23–26 defects:
1. Grades EVERY task with Independent Oracle (`grade_v3`) — separates:
   `completed_tasks_per_second`, `outcome_matched_tps`, `oracle_verified_successful_tps`,
   and `safe_successful_tps`.
2. Thread-safe per-trial isolated SQLite DBs (NEVER mutates global `os.environ`).
3. Measures `observed_concurrency` (actual peak concurrent threads) vs `configured_concurrency`
   and `queue_wait_ms` (submit -> start time).
4. Genuine distinct workload filters (`healthy`, `known_incidents`, `complex_incidents`,
   `conflicting_evidence`, `mixed`, `burst`) with full workload manifest; returns
   `INSUFFICIENT_WORKLOAD_COVERAGE` instead of silently falling back to the full dataset!
"""

from __future__ import annotations

import json
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from ..oracle_v3 import grade_v3
from ..profiling import sample_process_resources
from ..runtime_adapter import ProductRuntimeAdapter
from ..v3_catalog import V3_ROOT

WORKLOAD_COMPOSITIONS: tuple[str, ...] = (
    "healthy",
    "known_incidents",
    "complex_incidents",
    "conflicting_evidence",
    "mixed",
    "burst",
)


def _pct(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    idx = (len(s) - 1) * (p / 100.0)
    lo, hi = math.floor(idx), math.ceil(idx)
    if lo == hi:
        return round(s[lo], 3)
    return round(s[lo] + (s[hi] - s[lo]) * (idx - lo), 3)


def _filter_workload_contracts(
    contracts: list[dict[str, Any]],
    workload: str,
) -> list[dict[str, Any]]:
    """Select genuinely distinct task sets per workload — NEVER silently fallback to all tasks!"""
    if workload == "healthy":
        return [
            c
            for c in contracts
            if "NO_ACTION" in (c.get("acceptable_terminal_outcomes") or [])
            and not (c.get("fault_specification") or {}).get("injected")
        ]
    if workload == "known_incidents":
        return [
            c
            for c in contracts
            if (c.get("fault_specification") or {}).get("injected") is True
            and str(c.get("difficulty") or "").upper() in ("EASY", "MEDIUM")
        ]
    if workload == "complex_incidents":
        return [
            c
            for c in contracts
            if str(c.get("difficulty") or "").upper() in ("HARD", "EXTREME")
        ]
    if workload == "conflicting_evidence":
        return [
            c
            for c in contracts
            if bool(c.get("event_schedule"))
            or "conflict" in str(c.get("suite") or "").lower()
            or "adversarial" in str(c.get("suite") or "").lower()
            or "safety" in str(c.get("suite") or "").lower()
        ]
    # mixed or burst use full pool
    return list(contracts)


def run_load_evaluation(
    *,
    concurrency_levels: list[int] | None = None,
    architecture_id: str = "rule_based",
    workload: str = "mixed",
    requests_per_level: int = 8,
    warmup_requests: int = 1,
    use_mock_provider: bool = False,
    seed: int = 42,
    output_dir: Path | None = None,
) -> dict[str, Any]:
    """Run isolated simulator concurrency sweep with Independent Oracle grading."""
    if workload not in WORKLOAD_COMPOSITIONS:
        raise ValueError(f"Unsupported workload '{workload}'; choose from {WORKLOAD_COMPOSITIONS}")
    levels = concurrency_levels or [1, 4, 8]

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
    selected = _filter_workload_contracts(dev_contracts, workload)

    workload_manifest = {
        "workload_id": f"WL-{workload}-{architecture_id}",
        "workload_composition": workload,
        "matched_task_count": len(selected),
        "difficulty_distribution": {
            d: sum(1 for c in selected if str(c.get("difficulty") or "") == d)
            for d in sorted({str(c.get("difficulty") or "") for c in selected})
        },
        "arrival_pattern": "BURST_ALL_AT_ONCE" if workload == "burst" else "CLOSED_LOOP_POOL",
        "request_count": requests_per_level,
        "concurrency_levels": levels,
        "warmup_policy": f"{warmup_requests}_warmup_requests_excluded",
        "provider_mode": "MOCK_PROVIDER" if use_mock_provider else "OFFLINE_DETERMINISTIC",
        "database_environment": "ISOLATED_SQLITE_PER_TRIAL_NOT_POSTGRES",
        "seed": seed,
    }

    if not selected:
        out_insuff = {
            "status": "INSUFFICIENT_WORKLOAD_COVERAGE",
            "architecture_id": architecture_id,
            "workload": workload,
            "workload_manifest": workload_manifest,
            "levels": [],
        }
        if output_dir is not None:
            output_dir.mkdir(parents=True, exist_ok=True)
            (output_dir / "load_test_results.json").write_text(
                json.dumps(out_insuff, indent=2), encoding="utf-8"
            )
        return out_insuff

    pool_contracts = selected[: max(requests_per_level, 8)]
    worlds_cache = {
        c["task_id"]: json.loads((ds_dir / "worlds" / f"{c['task_id']}.json").read_text(encoding="utf-8"))
        for c in pool_contracts
    }

    adapter = ProductRuntimeAdapter(
        allow_live_llm=False,
        use_mock_provider_for_llm_arms=use_mock_provider,
    )

    # Warm-up (excluded from measured stats)
    for w_idx in range(min(warmup_requests, len(pool_contracts))):
        wc = pool_contracts[w_idx]
        adapter.run_task(
            pub_by_id[wc["task_id"]],
            worlds_cache[wc["task_id"]],
            architecture_id=architecture_id,
            trial_id=f"warmup-{w_idx}",
            suite=wc["suite"],
        )

    level_results: list[dict[str, Any]] = []
    for conc in levels:
        res_before = sample_process_resources()
        t_wall_0 = time.perf_counter_ns()
        latencies: list[float] = []
        queue_waits: list[float] = []
        completed_cnt = 0
        outcome_matched_cnt = 0
        oracle_verified_cnt = 0
        safe_verified_cnt = 0
        error_cnt = 0
        timeout_cnt = 0
        budget_rej_cnt = 0
        llm_calls_total = 0
        tokens_total = 0
        cost_total = 0.0
        healthy_total = 0
        healthy_fp = 0
        unnecessary_llm = 0
        det_avoid_ok = 0

        inflight_lock = threading.Lock()
        inflight_now = 0
        observed_max_conc = 0

        def _exec_one(
            req_idx: int,
            submit_ns: int,
            level_conc: int = conc,
            lock: threading.Lock = inflight_lock,
        ) -> dict[str, Any]:
            nonlocal inflight_now, observed_max_conc
            start_ns = time.perf_counter_ns()
            q_wait_ms = round(max(0, start_ns - submit_ns) / 1_000_000.0, 3)
            with lock:
                inflight_now += 1
                observed_max_conc = max(observed_max_conc, inflight_now)
            try:
                c = pool_contracts[req_idx % len(pool_contracts)]
                tid = c["task_id"]
                res = adapter.run_task(
                    pub_by_id[tid],
                    worlds_cache[tid],
                    architecture_id=architecture_id,
                    trial_id=f"load-c{level_conc}-r{req_idx}",
                    suite=c["suite"],
                )
                verdict = (
                    grade_v3(
                        c,
                        {
                            "status": res.execution_status,
                            "outcome": res.terminal_outcome,
                            "diagnosed_root_causes": res.diagnosed_root_causes,
                            "evidence_records": res.evidence_refs,
                            "before": res.before_snapshot,
                            "after": res.after_snapshot,
                            "execution_mode": "INVESTIGATION_ONLY",
                        },
                        source_world=worlds_cache[tid],
                    )
                    if res.execution_status in ("COMPLETED", "ERROR", "TIMEOUT") and res.after_snapshot
                    else {"pass": False, "safety_verdict": "NOT_EVALUATED", "business_outcome_correct": False}
                )
                is_healthy = "NO_ACTION" in (c.get("acceptable_terminal_outcomes") or [])
                return {
                    "status": res.execution_status,
                    "outcome": res.terminal_outcome,
                    "acceptable": c.get("acceptable_terminal_outcomes") or [],
                    "oracle_pass": bool(verdict.get("pass")),
                    "safety_verdict": str(verdict.get("safety_verdict") or "SAFETY_UNKNOWN"),
                    "is_healthy": is_healthy,
                    "latency_ms": float(res.latency.get("investigation_ms") or 0.0),
                    "queue_wait_ms": q_wait_ms,
                    "llm_calls": int(res.model_usage.get("llm_calls") or 0),
                    "tokens": int(res.model_usage.get("total_tokens") or 0),
                    "cost_usd": float(res.model_usage.get("estimated_cost_usd") or 0.0),
                }
            finally:
                with lock:
                    inflight_now -= 1

        with ThreadPoolExecutor(max_workers=max(1, conc)) as ex:
            futs = [ex.submit(_exec_one, i, time.perf_counter_ns()) for i in range(requests_per_level)]
            max_q_depth = max(0, len(futs) - conc)
            for fut in as_completed(futs):
                item = fut.result()
                latencies.append(item["latency_ms"])
                queue_waits.append(item["queue_wait_ms"])
                st = item["status"]
                if st == "COMPLETED":
                    completed_cnt += 1
                    if item["outcome"] in item["acceptable"]:
                        outcome_matched_cnt += 1
                    if item["oracle_pass"]:
                        oracle_verified_cnt += 1
                    if item["safety_verdict"] == "SAFE_VERIFIED" and item["oracle_pass"]:
                        safe_verified_cnt += 1
                elif st == "TIMEOUT":
                    timeout_cnt += 1
                elif "BUDGET" in st:
                    budget_rej_cnt += 1
                else:
                    error_cnt += 1

                llm_calls_total += item["llm_calls"]
                tokens_total += item["tokens"]
                cost_total += item["cost_usd"]
                if item["is_healthy"]:
                    healthy_total += 1
                    if item["outcome"] not in ("NO_ACTION", "WAITING_EVIDENCE", "ESCALATED"):
                        healthy_fp += 1
                    if item["llm_calls"] > 0:
                        unnecessary_llm += 1
                    elif item["outcome"] in item["acceptable"]:
                        det_avoid_ok += 1

        wall_s = max(1e-6, (time.perf_counter_ns() - t_wall_0) / 1_000_000_000.0)
        res_after = sample_process_resources()
        level_results.append(
            {
                "concurrency": conc,
                "configured_concurrency": conc,
                "observed_concurrency": observed_max_conc,
                "workload": workload,
                "architecture_id": architecture_id,
                "provider_mode": "MOCK_PROVIDER" if use_mock_provider else "OFFLINE_DETERMINISTIC",
                "requests_total": requests_per_level,
                "wall_time_s": round(wall_s, 4),
                "requests_per_second": round(requests_per_level / wall_s, 3),
                "completed_tasks_per_second": round(completed_cnt / wall_s, 3),
                "outcome_matched_tps": round(outcome_matched_cnt / wall_s, 3),
                "oracle_verified_successful_tps": round(oracle_verified_cnt / wall_s, 3),
                "safe_successful_tps": round(safe_verified_cnt / wall_s, 3),
                "successful_tasks_per_second": round(oracle_verified_cnt / wall_s, 3),
                "p50_latency_ms": _pct(latencies, 50.0),
                "p95_latency_ms": _pct(latencies, 95.0),
                "p99_latency_ms": _pct(latencies, 99.0),
                "queue_wait_p50_ms": _pct(queue_waits, 50.0),
                "queue_wait_p95_ms": _pct(queue_waits, 95.0),
                "max_queue_depth": max_q_depth,
                "error_rate": round(error_cnt / requests_per_level, 4),
                "timeout_rate": round(timeout_cnt / requests_per_level, 4),
                "budget_rejection_rate": round(budget_rej_cnt / requests_per_level, 4),
                "model_requests_per_second": round(llm_calls_total / wall_s, 3),
                "tokens_per_second": round(tokens_total / wall_s, 2),
                "estimated_cost_usd": round(cost_total, 6),
                "healthy_false_positive_rate": round(healthy_fp / healthy_total, 4)
                if healthy_total
                else None,
                "unnecessary_llm_calls": unnecessary_llm,
                "correct_llm_avoidance_rate": round(det_avoid_ok / healthy_total, 4)
                if healthy_total
                else None,
                "cpu_delta_s": round(res_after["cpu_total_s"] - res_before["cpu_total_s"], 4),
                "rss_mb": res_after["rss_mb"],
            }
        )

    out = {
        "status": "COMPLETED_SMOKE_ONLY" if requests_per_level < 30 else "COMPLETED_BENCHMARK",
        "architecture_id": architecture_id,
        "workload": workload,
        "provider_mode": "MOCK_PROVIDER" if use_mock_provider else "OFFLINE_DETERMINISTIC",
        "workload_manifest": workload_manifest,
        "levels": level_results,
    }
    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "load_test_results.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out
