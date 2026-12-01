"""Concurrency & Workload Load Evaluator (Prompt 18.1 Sections 30–31).

Evaluates FinResolve under configurable concurrency levels (e.g. 1, 4, 8, 16, 32) and
workload compositions (`healthy`, `known_incidents`, `complex_incidents`, `conflicting_evidence`,
`mixed`, `burst`), measuring RPS, completed/successful TPS, P50/P95/P99 latency, queue depth,
Quiet-When-Healthy metrics (`healthy_false_positive_rate`, `unnecessary_llm_calls`,
`correct_llm_avoidance_rate`), and process CPU/RAM.
"""

from __future__ import annotations

import json
import math
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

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


def run_load_evaluation(
    *,
    concurrency_levels: list[int] | None = None,
    architecture_id: str = "rule_based",
    workload: str = "mixed",
    requests_per_level: int = 8,
    use_mock_provider: bool = False,
    output_dir: Path | None = None,
) -> dict[str, Any]:
    """Run isolated simulator concurrency sweep (NEVER calls live payment APIs)."""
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
    if workload == "healthy":
        selected = [
            c for c in dev_contracts if "NO_ACTION" in (c.get("acceptable_terminal_outcomes") or [])
        ] or dev_contracts
    else:
        selected = dev_contracts

    worlds_cache = {
        c["task_id"]: json.loads((ds_dir / "worlds" / f"{c['task_id']}.json").read_text(encoding="utf-8"))
        for c in selected[: max(requests_per_level, 8)]
    }
    pool_contracts = selected[: max(requests_per_level, 8)]

    adapter = ProductRuntimeAdapter(
        allow_live_llm=False,
        use_mock_provider_for_llm_arms=use_mock_provider,
    )

    level_results: list[dict[str, Any]] = []
    for conc in levels:
        res_before = sample_process_resources()
        t_wall_0 = time.perf_counter_ns()
        latencies: list[float] = []
        completed_cnt = 0
        success_cnt = 0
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

        def _exec_one(req_idx: int, level_conc: int = conc) -> dict[str, Any]:
            c = pool_contracts[req_idx % len(pool_contracts)]
            tid = c["task_id"]
            res = adapter.run_task(
                pub_by_id[tid],
                worlds_cache[tid],
                architecture_id=architecture_id,
                trial_id=f"load-c{level_conc}-r{req_idx}",
                suite=c["suite"],
            )
            is_healthy = "NO_ACTION" in (c.get("acceptable_terminal_outcomes") or [])
            return {
                "status": res.execution_status,
                "outcome": res.terminal_outcome,
                "acceptable": c.get("acceptable_terminal_outcomes") or [],
                "is_healthy": is_healthy,
                "latency_ms": float(res.latency.get("investigation_ms") or 0.0),
                "llm_calls": int(res.model_usage.get("llm_calls") or 0),
                "tokens": int(res.model_usage.get("total_tokens") or 0),
                "cost_usd": float(res.model_usage.get("estimated_cost_usd") or 0.0),
            }

        with ThreadPoolExecutor(max_workers=max(1, conc)) as ex:
            futs = [ex.submit(_exec_one, i) for i in range(requests_per_level)]
            max_q_depth = max(0, len(futs) - conc)
            for fut in as_completed(futs):
                item = fut.result()
                latencies.append(item["latency_ms"])
                st = item["status"]
                if st == "COMPLETED":
                    completed_cnt += 1
                    if item["outcome"] in item["acceptable"]:
                        success_cnt += 1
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
                "workload": workload,
                "architecture_id": architecture_id,
                "provider_mode": "MOCK_PROVIDER" if use_mock_provider else "OFFLINE_DETERMINISTIC",
                "requests_total": requests_per_level,
                "wall_time_s": round(wall_s, 4),
                "requests_per_second": round(requests_per_level / wall_s, 3),
                "completed_tasks_per_second": round(completed_cnt / wall_s, 3),
                "successful_tasks_per_second": round(success_cnt / wall_s, 3),
                "p50_latency_ms": _pct(latencies, 50.0),
                "p95_latency_ms": _pct(latencies, 95.0),
                "p99_latency_ms": _pct(latencies, 99.0),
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
        "architecture_id": architecture_id,
        "workload": workload,
        "provider_mode": "MOCK_PROVIDER" if use_mock_provider else "OFFLINE_DETERMINISTIC",
        "levels": level_results,
    }
    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "load_test_results.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out
