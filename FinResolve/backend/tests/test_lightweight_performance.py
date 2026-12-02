"""Contracts for the isolated performance harness. No live request is sent by pytest."""

from argparse import Namespace
from decimal import Decimal
from unittest.mock import Mock

import httpx
import pytest

from app.ai_core.gemini_types import GatewayError
from app.models.gemini import GeminiAttempt
from scripts.lightweight_performance import (
    LIVE_ARMS,
    MAX_BLOCK_CALLS,
    SCENARIO_MATRIX,
    LiveReviews,
    latency,
    ledger_metrics,
    summarize,
)


def test_keeps_requested_denominator_and_unknown_metering() -> None:
    assert len(SCENARIO_MATRIX) == len({case.name for case in SCENARIO_MATRIX}) == 12
    receipts = [
        GeminiAttempt(
            id="TEST-GENERATION",
            kind="GENERATE",
            model="gemini-test-model",
            started_at=1.0,
            logical_turn_id="turn",
            provider_status=429,
            input_tokens=None,
            error="QUOTA_PROJECT",
        )
    ]
    row = ledger_metrics(receipts)
    assert row["llm_calls"] == row["http_429"] == 1
    assert row["retries"] == 0
    assert row["input_tokens"] is row["actual_billed_usd"] is row["paid_tier_estimate_usd"] is None
    assert summarize([], 12) == {"requested": 12, "measured": 0, "status": "NOT_RUN"}
    assert latency([2.0, 9.0, 3.0, 5.0]) == {"p50_ms": 4.0, "p95_ms": 9.0}


def test_first_429_stops_run_without_fallback_or_rotation(monkeypatch: pytest.MonkeyPatch) -> None:
    args = Namespace(
        max_calls=12,
        max_usd=Decimal("0.10"),
        max_input_tokens=100_000,
        max_output_tokens=100_000,
        project="declared-project",
        static_model="gemini-test-model",
    )
    with httpx.Client() as client:
        live = LiveReviews(args, client)
        send = Mock(side_effect=GatewayError("QUOTA_PROJECT", 429))
        monkeypatch.setattr(live.gateway, "run", send)
        with pytest.raises(GatewayError, match="QUOTA_PROJECT"):
            live.call(LIVE_ARMS[0], "S", "M")
        with pytest.raises(GatewayError, match="PROVIDER_429_STOP"):
            live.call(LIVE_ARMS[1], "S", "M")
    assert send.call_count == 1
    assert send.call_args.kwargs == {
        "project": "declared-project",
        "model": "gemini-test-model",
        "allow_fallback": False,
        "dynamic_routing": False,
        "max_retries_override": 0,
    }


def test_paid_uncached_upper_uses_measured_total_including_thinking() -> None:
    result = ledger_metrics(
        [
            GeminiAttempt(
                id="MEASURED-TEXT",
                kind="GENERATE",
                model="gemini-3.1-flash-lite",
                started_at=1,
                logical_turn_id="turn",
                input_tokens=100,
                output_tokens=10,
                thinking_tokens=None,
                total_tokens=125,
                price_snapshot={"input": "0.25", "output": "1.50"},
            )
        ]
    )
    assert result["total_tokens"] == 125
    assert result["thinking_tokens"] is None and result["paid_tier_estimate_usd"] is None
    assert Decimal(result["paid_tier_uncached_upper_usd"]) == Decimal("0.0000625")


def test_requested_unmapped_slots_never_use_default_project() -> None:
    args = Namespace(
        max_calls=MAX_BLOCK_CALLS,
        max_usd=Decimal("0.10"),
        max_input_tokens=100_000,
        max_output_tokens=100_000,
        project=None,
        static_model=None,
        slots=[912],
    )
    with httpx.Client() as client:
        live = LiveReviews(args, client)
        assert live.preflight() == "REQUESTED_SLOTS_REQUIRE_PROJECT_MAPPING"
        assert live.projects == []
