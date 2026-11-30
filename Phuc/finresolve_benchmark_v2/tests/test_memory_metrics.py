"""Protect the measured denominators and metadata-only export."""

import json

import pytest

from benchmark.memory_ablation import measure_events, read_events


def event(kind, *, run="RUN-A", offset=0, **fields):
    return {"timestamp": f"2026-11-30T00:00:{offset:02}Z", "service": "finresolve",
            "agent_id": "PLANNER", "trace_id": run, "run_id": run, "case_id": "CASE-A",
            "event": kind, **fields}


def test_measure_events_separates_run_summary_and_billable_model_usage():
    rows = [event("CASE_STARTED"), event("CASE_STARTED", run="RUN-B"),
            event("CASE_COMPLETED", offset=2, total_tokens=999, duration_ms=123),
            event("CASE_FAILED", run="RUN-B", offset=4),
            event("MEMORY_HIT", duration_ms=2), event("MEMORY_MISS", duration_ms=4),
            event("LLM_RESPONSE", input_tokens=100, output_tokens=20, total_tokens=130),
            event("LLM_RESPONSE", input_tokens=None, output_tokens=None, total_tokens=None)]
    result = measure_events(rows, input_rate=2, output_rate=10)
    assert result["runs_completed"] == result["runs_failed"] == 1
    assert result["terminal_error_rate"] == result["memory_hit_rate"] == .5
    assert result["attempt_error_rate"] == .5
    assert result["logged_completions_per_second"] == .25
    assert result["latency"]["retrieval"] == {"count": 2, "p50_ms": 3, "p95_ms": 4}
    assert result["llm_response_count"] == 2 and result["llm_responses_with_usage"] == 1
    assert result["measured_tokens"] == {"input_tokens": 100, "output_tokens": 30,
                                         "total_tokens": 130}
    assert result["estimated_usage_cost_usd"] == pytest.approx(.0005)
    assert measure_events([])["terminal_error_rate"] is None


def test_checkpoint_retry_preserves_failed_attempt_in_metrics():
    rows = [event("CASE_STARTED"), event("CASE_FAILED"), event("CASE_STARTED"),
            event("CASE_COMPLETED", offset=1)]
    result = measure_events(rows)
    assert result["runs_completed"] == 1 and result["runs_failed"] == 0
    assert result["failed_attempts"] == 1 and result["attempt_error_rate"] == .5


def test_read_events_drops_unexpected_fields_and_stops_on_credential_patterns():
    raw = json.dumps(event("MEMORY_READ", raw_prompt="customer PII"))
    rows = list(read_events(["INFO: HTTP ok", "[]", raw]))
    assert len(rows) == 1 and "raw_prompt" not in rows[0]
    leaked = json.dumps(event("LLM_ERROR", error_code="Bearer " + "x" * 32))
    with pytest.raises(ValueError, match="Credential pattern"):
        list(read_events([leaked]))
