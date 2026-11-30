"""Run the product memory matrix from the existing evaluator CLI."""

from __future__ import annotations

import json
import math
import re
import statistics
import subprocess
import uuid
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from .common import REPO, digest, file_hash, read, source_hashes, utc, write, write_lines

_TRACE_FIELDS = {
    "timestamp", "level", "event", "service", "trace_id", "run_id", "case_id", "agent_id",
    "execution_mode", "execution_status", "duration_ms", "retry_count", "error_code", "model_name",
    "input_tokens", "output_tokens", "total_tokens", "memory_operation", "memory_source",
    "memory_version", "retrieved_count", "retrieved_case_ids", "similarity_scores", "evidence_refs",
    "decision", "verification_status",
}
_SECRET = re.compile(r"AIza[\w-]{30,}|\bd[sm]k_[\w-]{12,}|Bearer\s+[\w-]{15,}", re.I)


def read_events(lines):
    """Filter non-memory output. Never copy arbitrary extra fields to evidence."""
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("service") != "finresolve":
            continue
        if not all(isinstance(event.get(k), str) and event[k] for k in (
            "timestamp", "event", "trace_id", "run_id", "case_id", "agent_id",
        )):
            continue
        bounded = {k: v for k, v in event.items() if k in _TRACE_FIELDS}
        if _SECRET.search(json.dumps(bounded)):
            raise ValueError("Credential pattern in structured trace. Evidence export stopped.")
        yield bounded


def _valid_number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def _stats(values):
    if not values:
        return {"count": 0, "p50_ms": None, "p95_ms": None}
    ordered = sorted(values)
    return {
        "count": len(ordered), "p50_ms": round(statistics.median(ordered), 3),
        "p95_ms": round(ordered[math.ceil(.95 * len(ordered)) - 1], 3),
    }


def measure_events(events, *, input_rate=None, output_rate=None):
    counts = Counter(e["event"] for e in events)
    duration = defaultdict(list)
    totals = defaultdict(int)
    starts, stops = set(), {}
    terminal_times = []
    token_rows = 0
    for event in events:
        kind = event["event"]
        trace = (event["case_id"], event["run_id"])
        if kind == "CASE_STARTED":
            starts.add(trace)
        if kind in {"CASE_COMPLETED", "CASE_FAILED"}:
            stops[trace] = kind
        if kind in {"CASE_STARTED", "CASE_COMPLETED", "CASE_FAILED"}:
            try:
                terminal_times.append(datetime.fromisoformat(event["timestamp"]).timestamp())
            except (ValueError, OverflowError):
                pass
        key = {
            "AGENT_COMPLETED": "agent/" + event["agent_id"],
            "CASE_COMPLETED": "case", "MEMORY_HIT": "retrieval", "MEMORY_MISS": "retrieval",
            "LLM_RESPONSE": "model/" + event["agent_id"],
        }.get(kind)
        elapsed = event.get("duration_ms")
        if key and _valid_number(elapsed):
            duration[key].append(elapsed)
        if kind == "LLM_RESPONSE":
            complete_usage = all(type(event.get(k)) is int and event[k] >= 0
                                 for k in ("input_tokens", "output_tokens", "total_tokens"))
            if complete_usage and event["total_tokens"] > 0:
                token_rows += 1
                for key in ("input_tokens", "output_tokens", "total_tokens"):
                    totals[key] += event[key]
                    if key == "output_tokens":
                        totals[key] += max(
                            0, event["total_tokens"] - event["input_tokens"] - event[key]
                        )
    measured_cost = None
    if input_rate is not None and output_rate is not None and token_rows:
        measured_cost = (
            totals["input_tokens"] * input_rate + totals["output_tokens"] * output_rate
        ) / 1_000_000
    hits, misses = counts["MEMORY_HIT"], counts["MEMORY_MISS"]
    completed = sum(value == "CASE_COMPLETED" for value in stops.values())
    failed = len(stops) - completed
    finished_attempts = counts["CASE_COMPLETED"] + counts["CASE_FAILED"]
    window = max(terminal_times) - min(terminal_times) if len(terminal_times) > 1 else 0
    return {
        "event_counts": dict(sorted(counts.items())), "runs_started": len(starts),
        "runs_completed": completed, "runs_failed": failed,
        "runs_without_terminal_event": len(starts - stops.keys()),
        "latency": {k: _stats(v) for k, v in sorted(duration.items())},
        "logged_completions_per_second": completed / window if window > 0 else None,
        "terminal_error_rate": failed / len(stops) if stops else None,
        "failed_attempts": counts["CASE_FAILED"],
        "attempt_error_rate": counts["CASE_FAILED"] / finished_attempts if finished_attempts else None,
        "memory_hit_rate": hits / (hits + misses) if hits + misses else None,
        "llm_response_count": counts["LLM_RESPONSE"],
        "llm_responses_with_usage": token_rows,
        "measured_tokens": dict(totals),
        "estimated_usage_cost_usd": measured_cost,
        "cost_covers_recorded_responses_only": True,
    }


def run_memory_matrix(container: str, output: Path, repeats: int):
    """Keep credentials and test DB URL inside the dedicated QA container."""
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}", container):
        raise ValueError("Invalid Docker QA container name")
    output.mkdir(parents=True, exist_ok=False)
    temporary = f"/tmp/finresolve-memory-{uuid.uuid4().hex}.json"
    script = (
        'export MEMORY_ABLATION_DATABASE_URL="${TEST_DATABASE_URL:?test database is required}"; '
        'python -m scripts.run_memory_ablation --repeats "$1" --output "$2"'
    )
    runner_path = "FinResolve/backend/scripts/run_memory_ablation.py"
    sources = source_hashes()
    sources[runner_path] = file_hash(REPO / runner_path)
    result = subprocess.run(
        ["docker", "exec", container, "sh", "-c", script, "run-memory-ablation", str(repeats),
         temporary],
        capture_output=True, encoding="utf-8", errors="replace", timeout=180, check=False,
    )
    if result.returncode:
        raise RuntimeError(f"Memory runner exited {result.returncode}. Check the QA container and migration.")
    matrix = output / "ablation.json"
    subprocess.run(["docker", "cp", f"{container}:{temporary}", str(matrix)], check=True,
                   timeout=20)
    events = list(read_events(result.stderr.splitlines()))
    if not events:
        raise RuntimeError("No correlated memory events captured")
    write_lines(output / "events.jsonl", events)
    product_result = read(matrix)
    measurements = {}
    for arm, condition in product_result["conditions"].items():
        test_ids = {row["case_id"] for row in condition["cases"]}
        measurements[arm] = measure_events([e for e in events if e["case_id"] in test_ids])
    write(output / "metrics.json", {
        "scope": "heldout_product_cases_with_memory_tracing", "arms": measurements,
    })
    write(output / "manifest.json", {
        "created_at": utc(), "runtime": "FinResolve Docker QA/PostgreSQL",
        "protocol": product_result["protocol"], "provider_mode": product_result["mode"],
        "repeats": repeats, "host_source_hash": digest(sources),
        "evidence": {name: file_hash(output / name)
                     for name in ("ablation.json", "events.jsonl", "metrics.json")},
    })
    return {"output": str(output), "evaluated_cases": sum(
        condition["n"] for condition in product_result["conditions"].values()
    ), "events": len(events)}
