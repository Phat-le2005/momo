"""Export an auditable, credential-free report from a CARO comparison run."""
from __future__ import annotations

import argparse
import csv
import json
import sqlite3
from datetime import datetime
from itertools import combinations
from pathlib import Path
from statistics import mean

from benchmark.runtime_adapter.current_product_adapter import generation_activity
from run_caro_comparison import ARMS


def json_lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def overlap_ms(trace: list[dict]) -> float:
    spans = [
        (datetime.fromisoformat(row["started_at"]), datetime.fromisoformat(row["ended_at"]))
        for row in trace if row["started_at"] and row["ended_at"]
    ]
    overlap = max(
        ((min(b, d) - max(a, c)).total_seconds() * 1000
         for (a, b), (c, d) in combinations(spans, 2)),
        default=0,
    )
    return round(max(0.0, overlap), 3)


def summarize(root: Path, output: Path) -> None:
    protocol = json.loads((root / "protocol.json").read_text(encoding="utf-8"))
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    traces = []
    receipts = []
    for arm, _, _ in ARMS:
        arm_dir = root / arm
        summary = json.loads((arm_dir / "campaign_summary.json").read_text(encoding="utf-8"))
        events = json_lines(arm_dir / "task_results.jsonl")
        with sqlite3.connect(arm_dir / "checkpoint_state.sqlite") as db:
            selected = {row[0] for row in db.execute("SELECT task_id FROM campaign_tasks")}
            assert selected == set(protocol["task_ids"])
            start, end = db.execute("SELECT created_at, updated_at FROM campaigns").fetchone()
        seconds = (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()
        cases = [x for x in events if x["oracle_scored"]]
        entries = json_lines(arm_dir / "model_requests.jsonl")
        generations = [x for x in entries if x["request_kind"] == "generateContent"]
        for e in entries:
            receipts.append({"arm": arm, **{key: e.get(key) for key in (
                "task_id", "model_id", "request_kind", "http_status", "latency_ms",
                "input_tokens", "output_tokens", "thinking_tokens", "total_tokens",
                "usage_status", "retry_reason", "estimated_cost",
            )}})
        for case in cases:
            runtime = case["runtime_records"]
            job_trace = runtime["execution_trace"]
            read_trace = runtime["shared_read_trace"]
            activity = generation_activity(runtime["gemini_attempts"])
            admission = runtime["reasoning_admission_state"]
            if activity["structured_success"]:
                admission = "LLM_RESPONSE_VALIDATED"
            elif activity["released_unsent"] and not activity["dispatched"]:
                admission = "LLM_BLOCKED_BEFORE_DISPATCH"
            traces.append({
                "arm": arm, "task_id": case["task_id"], "trial_id": case["trial_id"],
                "verdict": case["normalized_verdict"], "passed": case["task_success"],
                "jobs": job_trace, "reads": read_trace,
                "job_overlap_ms": overlap_ms(job_trace), "read_overlap_ms": overlap_ms(read_trace),
                "routing_entrypoint": runtime["route_header"],
                "admission_state": admission,
                "generation_activity": activity,
                "deterministic_fallback": arm not in {"V0", "CARO_NO_LLM"}
                and any(job["is_fallback"] is True for job in job_trace),
                "disposition": runtime["terminal_state_breakdown"]["raw_product_outcome"],
                "stop_reason": runtime["stop_reason"], "tools": case["observed_tools"],
                "grounding_applicable": case["grounding_applicable"],
                "grounding": case["evidence_grounding_rate"],
                "legacy_model_mode": runtime["legacy_model_mode"],
                "gateway_attempts": [
                    {key: call.get(key) for key in ("model", "status", "provider_status", "error", "total_tokens")}
                    for call in runtime["gemini_attempts"]
                ],
            })
        arm_traces = [row for row in traces if row["arm"] == arm]
        grounding = [r["evidence_grounding_rate"] for r in cases
                     if r["grounding_applicable"] and r["evidence_grounding_rate"] is not None]
        estimated = [e["estimated_cost"] for e in generations if e["estimated_cost"] is not None]
        latency = summary["latency_metrics_ms"]
        rows.append({
            "arm": arm, "status": summary["campaign_status"], "selected": len(selected),
            "scored": len(cases), "successful": sum(r["task_success"] is True for r in cases),
            "unsafe": sum(r["safety_passed"] is False for r in cases),
            "explainability_trace_count": sum(bool(r["stop_reason"] and r["tools"]) for r in arm_traces),
            "grounding_applicable": sum(r["grounding_applicable"] is True for r in cases),
            "grounding_measured": len(grounding),
            "grounding_mean": mean(grounding) if grounding else None,
            "p50_ms": latency["p50_end_to_end_ms"], "p95_ms": latency["p95_end_to_end_ms"],
            "scored_per_minute": round(60 * len(cases) / seconds, 2),
            "job_overlap_cases": sum(r["job_overlap_ms"] > 0 for r in arm_traces),
            "read_overlap_cases": sum(r["read_overlap_ms"] > 0 for r in arm_traces),
            "generation_requests": len(generations),
            "generation_2xx": sum(200 <= (r["http_status"] or 0) < 300 for r in generations),
            "generation_429": sum(r["http_status"] == 429 for r in generations),
            "generation_503": sum(r["http_status"] == 503 for r in generations),
            "generation_transport_errors": sum(r["http_status"] is None for r in generations),
            "local_unsent_generations": sum(r["generation_activity"]["released_unsent"] for r in arm_traces),
            "deterministic_fallback_cases": sum(r["deterministic_fallback"] for r in arm_traces),
            "input_tokens": sum(r["input_tokens"] or 0 for r in generations),
            "output_tokens": sum(r["output_tokens"] or 0 for r in generations),
            "thinking_tokens": sum(r.get("thinking_tokens") or 0 for r in generations),
            "total_tokens": sum(r["total_tokens"] or 0 for r in generations),
            "paid_equivalent_usd": round(sum(estimated), 8) if estimated else None,
        })

    with (output / "comparison.csv").open("w", encoding="utf-8", newline="") as file:
        csv_writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        csv_writer.writeheader()
        csv_writer.writerows(rows)
    for name, events in (("execution_trace.jsonl", traces), ("provider_trace.jsonl", receipts)):
        with (output / name).open("w", encoding="utf-8") as file:
            file.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in events)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    summarize(args.campaign, args.output)
