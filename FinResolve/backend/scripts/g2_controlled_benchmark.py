"""Measure deterministic G2 context projection and B1 scheduling offline."""

import json
import statistics
import time
from datetime import UTC, datetime

from app.ai_core.agents.context import compact_payload_preserving_financials
from app.ai_core.context_packet import ContextPacketOverflowError, compile_packet, packet_fact
from app.ai_core.gemini_provider import local_input_bound
from app.ai_core.schemas import ReadTaskSpec
from app.ai_core.task_graph import validate_read_task_graph
from app.ai_core.task_scheduler import ReadTaskScheduler
from app.connectors.read_tools import ToolResult

TASKS = [
    ReadTaskSpec(task_id="order", tool_name="get_order", args={"order_id": "ORD-G2"}),
    ReadTaskSpec(task_id="refund", tool_name="get_refund_history", args={"order_id": "ORD-G2"}),
]


def _source(tool: str, args: dict) -> ToolResult:
    time.sleep(0.04 if tool == "get_order" else 0.06)
    data = {"order_id": args["order_id"]}
    if tool == "get_order":
        data.update({"found": True, "version": 2})
    else:
        data.update({"refunds": []})
    return ToolResult(
        tool_name=tool,
        status="OK",
        source="SYNTHETIC_B1_FIXTURE",
        source_ref=tool,
        observed_at=datetime(2026, 12, 1, tzinfo=UTC),
        data=data,
    )


def controlled_reads() -> dict:
    graph = validate_read_task_graph(TASKS)
    rows = []
    for mode in ("B0r", "B1-S", "B1-P2", "B1-P3"):
        runs = []
        for index in range(6):
            start = time.perf_counter()
            if mode == "B0r":
                durations = []
                results = []
                for task in TASKS:
                    started = time.perf_counter()
                    results.append(_source(task.tool_name, task.args))
                    durations.append(round(1000 * (time.perf_counter() - started), 3))
                parallel, queue = 1, 0
            else:
                width = 1 if mode == "B1-S" else int(mode[-1])
                batch = ReadTaskScheduler(
                    session_id="SYNTHETIC_G2",
                    max_concurrency=width,
                    tool_executor_factory=lambda: _source,
                ).execute_graph(graph)
                results = [row.tool_result for row in batch.task_outcomes]
                durations = [row.duration_ms for row in batch.task_outcomes]
                parallel, queue = batch.max_observed_concurrency, batch.total_queue_wait_ms
            if [result.tool_name if result else None for result in results] != [
                task.tool_name for task in TASKS
            ] or any(result is None or result.status != "OK" for result in results):
                raise RuntimeError("B1 fixture result drift")
            runs.append(
                {
                    "sample": index,
                    "warmup": index == 0,
                    "wall_ms": round(1000 * (time.perf_counter() - start), 3),
                    "observed_source_duration_ms": durations,
                    "source_dag_critical_path_ms": max(durations),
                    "queue_ms": queue,
                    "peak_active": parallel,
                    "scripted_planner_rounds": 2 if mode == "B0r" else 1,
                    "logical": 2,
                    "physical": 2,
                }
            )
        sorted_ms = sorted(row["wall_ms"] for row in runs[1:])
        rows.append(
            {
                "mode": mode,
                "runs": runs,
                "median_wall_ms": statistics.median(sorted_ms),
                "nearest_rank_p95_wall_ms": sorted_ms[-1],
            }
        )
    return {"task_specs": [task.model_dump(mode="json") for task in TASKS], "arms": rows}


def _metrics(value: dict) -> dict:
    return {
        "bytes": len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()),
        "local_input_bound": local_input_bound(value),
    }


def compare_context() -> list[dict]:
    samples = [
        (
            "versioned_payment",
            {
                "payment_id": "PAY-G2",
                "order_id": "ORD-G2",
                "amount": 104000,
                "currency": "VND",
                "version": 2,
                "authority_class": "MOCK_LEDGER",
                "status": "SUCCESS",
            },
        ),
        (
            "ambiguous",
            {
                "candidate_count": 2,
                "is_ambiguous": True,
                "candidates": [
                    {"payment_id": "PAY-1", "amount": 1000},
                    {"payment_id": "PAY-2", "amount": 1000},
                ],
            },
        ),
        (
            "unknown_refund",
            {
                "refunds": [
                    {"refund_id": "REF-1", "currency": "VND", "amount": 1000, "status": "UNKNOWN"},
                ]
            },
        ),
        ("incomplete", {"payment_id": "PAY-G2", "currency": None, "version": None}),
        ("truncated", {"truncated": True, "requires_identifier": True}),
    ]
    comparisons = []
    for name, required in samples:
        raw = {**required, "customer_phone": "SYNTHETIC_PRIVATE", "notes": ["noise" * 100] * 12}
        observation = packet_fact(
            evidence_id=f"OBS-{name}",
            kind="OBSERVED_FACT",
            tool="get_payment_record",
            source="SYNTHETIC",
            observed_at="2026-12-01T00:00:00Z",
            payload=raw,
        )
        packet = compile_packet([observation])
        projected = packet["facts_and_gaps"][0]["data"]
        recall = sum(projected.get(key, object()) == value for key, value in required.items())
        if recall != len(required) or "SYNTHETIC_PRIVATE" in str(packet):
            raise RuntimeError(f"Mandatory projection or privacy regression in {name}")
        try:
            compile_packet([observation], input_limit=1)
        except ContextPacketOverflowError:
            overflow = "CONTEXT_PACKET_OVERFLOW"
        else:
            raise RuntimeError("Mandatory projection was silently shortened")
        comparisons.append(
            {
                "case": name,
                "expected_fields": len(required),
                "retained_fields": recall,
                "legacy": _metrics({"payload": compact_payload_preserving_financials(raw)}),
                "packet": _metrics(packet),
                "overflow_at_tiny_cap": overflow,
            }
        )
    return comparisons


if __name__ == "__main__":
    print(
        json.dumps(
            {
                "transport": "LOCAL_SYNTHETIC_FIXTURE",
                "provider_calls": 0,
                "context": compare_context(),
                "reads": controlled_reads(),
            },
            indent=2,
        )
    )
