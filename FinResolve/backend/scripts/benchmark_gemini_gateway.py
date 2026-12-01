"""Measure paired real Gemini gateway runs using synthetic, read-only tasks."""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.ai_core.gemini_gateway import GEMINI_ATTEMPT_RECORDER, ManagedGeminiAdapter
from app.ai_core.gemini_types import GatewayError, GeminiTask
from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.models.gemini import GeminiAttempt

SYSTEM = "Return only a JSON object with a single key named result containing an integer."
TASKS = [
    (GeminiTask.ROLE_SYNTHESIS, 1, SYSTEM, "Calculate 7 + 5."),
    (GeminiTask.CORRELATION, 2, SYSTEM, "Calculate 9 - 4."),
]
EXPECTED = [{"result": 12}, {"result": 5}]


def _require_durable_research() -> None:
    raise RuntimeError("Historical Gemini benchmark requires durable research admission")


def run(project: str | None, pairs: int) -> dict[str, Any]:
    _require_durable_research()
    # No retry/failover for a benchmark. A provider rejection is a counted outcome.
    settings = get_settings().model_copy(update={"model_max_retries": 0})
    if not settings.gemini_gateway_enabled:
        return {"status": "BLOCKED", "reason": "GATEWAY_DISABLED", "runs": []}
    adapter = ManagedGeminiAdapter(settings)
    modes = {"sequential": 1, "parallel": 2}
    rows: list[dict[str, Any]] = []
    # Resolve and record both route selections before any request.
    routes = [adapter.gateway.store.routes(task, level, project) for task, level, *_ in TASKS]
    if not project and all(routes):
        project = routes[0][0].project
        routes = [adapter.gateway.store.routes(task, level, project) for task, level, *_ in TASKS]
    if not project or any(not route for route in routes):
        return {"status": "BLOCKED", "reason": "NO_VERIFIED_ROUTE", "runs": []}
    attempt_ids: list[str] = []
    for i in range(pairs):
        order = list(modes) if i % 2 == 0 else list(reversed(modes))
        for mode in order:
            start = time.monotonic()
            result: dict[str, Any] = {"pair": i + 1, "mode": mode}
            trace_token = GEMINI_ATTEMPT_RECORDER.set(attempt_ids.append)
            try:
                values = adapter.generate_independent(
                    TASKS,
                    project=project,
                    concurrency=modes[mode],
                )
                result.update(
                    correct=[
                        value.data == expected
                        for value, expected in zip(values, EXPECTED, strict=True)
                    ],
                    models=[value.model_name for value in values],
                    input_tokens=sum(value.prompt_tokens for value in values),
                    output_tokens=sum(value.completion_tokens for value in values),
                    gateway_latencies_ms=[value.latency_ms for value in values],
                )
            except GatewayError as exc:
                result.update(error=exc.code, provider_status=exc.status)
            finally:
                GEMINI_ATTEMPT_RECORDER.reset(trace_token)
            result["wall_ms"] = round((time.monotonic() - start) * 1000, 2)
            rows.append(result)
            if result.get("error", "").startswith("QUOTA"):
                break
        if rows[-1].get("error", "").startswith("QUOTA"):
            break
    with get_sessionmaker()() as db:
        attempts = db.scalars(
            select(GeminiAttempt)
            .where(
                GeminiAttempt.id.in_(attempt_ids),
            )
            .order_by(GeminiAttempt.queued_at)
        ).all()
        ledger = [
            {
                "kind": row.kind,
                "model": row.model,
                "status": row.status,
                "started_at": row.started_at,
                "latency_ms": row.latency_ms,
                "provider_status": row.provider_status,
                "input_tokens": row.input_tokens,
                "output_tokens": row.output_tokens,
                "thinking_tokens": row.thinking_tokens,
                "error": row.error,
                "paid_estimate_usd": (
                    str(row.paid_estimate_usd) if row.paid_estimate_usd is not None else None
                ),
            }
            for row in attempts
        ]
    return {
        "status": "COMPLETE"
        if len(rows) == pairs * 2 and all(row.get("correct") == [True, True] for row in rows)
        else "PARTIAL",
        "source": "REAL_GEMINI",
        "requested_pairs": pairs,
        "models_planned": [route[0].model for route in routes],
        "runs": rows,
        "provider_ledger": ledger,
        "median_success_ms": {
            mode: statistics.median(timings)
            if (
                timings := [
                    row["wall_ms"]
                    for row in rows
                    if row["mode"] == mode and row.get("correct") == [True, True]
                ]
            )
            else None
            for mode in modes
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", help="Verified numeric Google Cloud Project")
    parser.add_argument("--pairs", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output file")
    result = run(args.project, args.pairs)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": result["status"], "runs": len(result["runs"])}))
    return 0 if result["status"] == "COMPLETE" else 2


if __name__ == "__main__":
    raise SystemExit(main())
