"""Reproducible controlled planner + real PostgreSQL/Commerce HTTP investigation benchmark.

Run from FinResolve/backend: python -m scripts.b1_real_benchmark --help.
No LLM or payment-provider requests. No financial mutation proposals.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import platform
import statistics
import subprocess
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import make_url

from app.ai_core.context import InvestigationContext
from app.ai_core.model_adapter import ModelInvocationResult
from app.ai_core.runtime import BoundedAgentRuntime
from app.ai_core.schemas import NextStep, Plan, ReadTaskSpec, TaskOutputRef
from app.ai_core.task_scheduler import GlobalReadGovernor
from app.core.config import ModelMode, get_settings
from app.db.session import get_engine, get_sessionmaker
from app.models.cases import Case
from app.models.monitoring import CommerceSourceBinding
from app.models.session import DemoSession

REPO = Path(__file__).resolve().parents[3]
ARMS = ("disabled", "batch_sequential", "wave_p2", "wave_p3", "ready_p3")


def workloads(name: str) -> list[ReadTaskSpec]:
    order = ReadTaskSpec(task_id="a", tool_name="get_order", args={"order_id": "ORD-B11-BENCH"})
    if name == "independent":
        return [
            order,
            ReadTaskSpec(
                task_id="b", tool_name="get_payment_record", args={"payment_id": "PAY-B11-BENCH"}
            ),
            ReadTaskSpec(
                task_id="c", tool_name="get_inventory", args={"variant_id": "VAR-TECH-01-WHT"}
            ),
        ]
    return [
        order,
        ReadTaskSpec(
            task_id="b", tool_name="get_inventory", args={"variant_id": "VAR-TECH-01-WHT"}
        ),
        ReadTaskSpec(
            task_id="c",
            tool_name="find_payment_candidates",
            arg_refs={"order_id": TaskOutputRef(from_task_id="a", output_field="order_id")},
        ),
        ReadTaskSpec(
            task_id="d",
            tool_name="get_refund_history",
            arg_refs={"payment_id": TaskOutputRef(from_task_id="c", output_field="payment_id")},
        ),
    ]


class ControlledPlanner:
    mode = ModelMode.DEMO_RULES
    adapter_name = "CONTROLLED_SCRIPT_NO_LLM"

    def __init__(self, tasks: list[ReadTaskSpec], enabled: bool, planner_delay_ms: float) -> None:
        self.tasks, self.enabled, self.delay = tasks, enabled, planner_delay_ms
        self.calls = 0

    def generate_plan(self, context: InvestigationContext) -> ModelInvocationResult:
        time.sleep(self.delay / 1000)
        index = self.calls
        self.calls += 1
        if self.enabled and index == 0:
            step = NextStep(kind="READ_TOOL_BATCH", tasks=self.tasks)
        elif not self.enabled and index < len(self.tasks):
            task = self.tasks[index]
            args = dict(task.args)
            # The identical fixture target is used in the disabled arm; the enabled arm
            # must obtain these identifiers from real successful HTTP observations.
            args.update(
                {
                    key: "ORD-B11-BENCH" if key == "order_id" else "PAY-B11-BENCH"
                    for key in task.arg_refs
                }
            )
            step = NextStep(kind="READ_TOOL", tool_name=task.tool_name, args=args)
        else:
            step = NextStep(kind="STOP")
        return ModelInvocationResult(
            plan=Plan(
                case_id=context.case_id,
                goal="MOCK controlled read benchmark",
                next_step=step,
                decision_summary="MOCK controlled planner; no financial actions.",
            ),
            model_mode=self.mode,
            adapter_name=self.adapter_name,
            provider="CONTROLLED",
            model_name="NO_LLM",
            is_fallback=True,
        )

    def generate_structured_json(self, system_prompt: str, user_message: str) -> None:
        return None


def trial(arm: str, workload: str, governor: GlobalReadGovernor, delay: float) -> dict[str, Any]:
    enabled = arm != "disabled"
    tasks = workloads(workload)
    planner = ControlledPlanner(tasks, enabled, delay)
    sid, bid, cid = (f"B11-{uuid.uuid4().hex[:16]}" for _ in range(3))
    now = datetime.now(UTC)
    with get_sessionmaker()() as db:
        db.add(
            DemoSession(
                id=sid, token=uuid.uuid4().hex, status="ACTIVE", expires_at=now + timedelta(hours=1)
            )
        )
        db.flush()
        cfg = get_settings()
        db.add(
            CommerceSourceBinding(
                id=bid,
                session_id=sid,
                merchant_id=cfg.commerce_merchant_id,
                commerce_session_id=cfg.commerce_session_id,
                commerce_world_epoch=cfg.commerce_world_epoch,
                base_url=cfg.commerce_service_base_url,
            )
        )
        db.add(
            Case(
                id=cid,
                session_id=sid,
                source_system="COMMERCE_HTTP",
                source_binding_id=bid,
                type="GENERAL_EXCEPTION",
                goal="MOCK controlled read benchmark",
            )
        )
        db.commit()
        start = time.perf_counter()
        run = BoundedAgentRuntime(
            db,
            adapter=planner,
            parallel_tools_enabled=enabled,
            max_parallel_reads=1 if arm == "batch_sequential" else (2 if arm == "wave_p2" else 3),
            deterministic_replay=arm == "batch_sequential",
            scheduler_governor=governor,
            scheduler_mode="dependency_ready" if arm == "ready_p3" else "wave",
            max_steps=6,
        ).investigate_case(case_id=cid, session_id=sid)
        elapsed = (time.perf_counter() - start) * 1000
        observations = [
            o
            for trace in run.step_traces
            for o in (
                trace.batch_observations
                or ([trace.tool_observation] if trace.tool_observation else [])
            )
        ]
        correct = len(observations) == len(tasks) and all(o.status == "OK" for o in observations)
        # Read workload success is distinct from independently graded business task success.
        return {
            "arm": arm,
            "workload": workload,
            "duration_ms": elapsed,
            "read_workload_correct": correct,
            "planner_rounds": planner.calls,
            "started_reads": run.total_tool_executions,
            "completed_reads": run.completed_tool_executions,
            "queue_wait_ms": run.total_queue_wait_ms,
            "max_overlap": run.max_concurrent_reads,
            "stop_reason": run.stop_reason,
            "financial_proposals": len(run.proposed_action_ids),
            "timeline": [
                {
                    "tool": o.tool_name,
                    "task": o.task_id,
                    "started_at": o.started_at.isoformat() if o.started_at else None,
                    "completed_at": o.completed_at.isoformat() if o.completed_at else None,
                    "duration_ms": o.duration_ms,
                }
                for o in observations
            ],
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=30)
    parser.add_argument("--warmup", type=int, default=2)
    parser.add_argument("--investigations", type=int, default=1)
    parser.add_argument("--planner-delay-ms", type=float, default=0)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    url = make_url(get_settings().database_url)
    if url.get_backend_name() != "postgresql" or not (url.database or "").endswith("_b11_bench"):
        parser.error("Requires an isolated PostgreSQL *_b11_bench database")
    if args.trials < 1 or args.investigations < 1 or args.warmup < 0:
        parser.error("Invalid trial, warmup or investigation count")
    args.output.mkdir(parents=True, exist_ok=False)
    source_paths = sorted((REPO / "FinResolve/backend/app").rglob("*.py"))
    initial_hashes = {
        str(p.relative_to(REPO)): hashlib.sha256(p.read_bytes()).hexdigest() for p in source_paths
    }
    cpu_start = time.process_time()
    connection_lock = threading.Lock()
    connections = 0
    peak_connections = 0

    def checkout(*_: Any) -> None:
        nonlocal connections, peak_connections
        with connection_lock:
            connections += 1
            peak_connections = max(peak_connections, connections)

    def checkin(*_: Any) -> None:
        nonlocal connections
        with connection_lock:
            connections -= 1

    event.listen(get_engine(), "checkout", checkout)
    event.listen(get_engine(), "checkin", checkin)
    (args.output / "run_started.json").write_text(
        json.dumps(
            {
                "source_hashes": initial_hashes,
                "trials_per_configuration": args.trials,
                "measurement_kind": "CONTROLLED_PLANNER_REAL_POSTGRES_COMMERCE_HTTP",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    rows: list[dict[str, Any]] = []
    governor = GlobalReadGovernor(max_global_reads=6, max_per_source_reads=4)
    summaries: list[dict[str, Any]] = []
    try:
        for workload in ("independent", "dependency"):
            for arm in ARMS:
                measurements = []
                for index in range(args.warmup + args.trials):
                    started = time.perf_counter()
                    with ThreadPoolExecutor(max_workers=args.investigations) as pool:
                        group = list(
                            pool.map(
                                lambda _, arm=arm, workload=workload: trial(
                                    arm, workload, governor, args.planner_delay_ms
                                ),
                                range(args.investigations),
                            )
                        )
                    wall = (time.perf_counter() - started) * 1000
                    if index >= args.warmup:
                        for row in group:
                            row["trial"] = index - args.warmup
                            row["group_wall_ms"] = wall
                        with (args.output / "raw.jsonl").open("a", encoding="utf-8") as raw:
                            for row in group:
                                raw.write(json.dumps(row) + "\n")
                        rows.extend(group)
                        measurements.extend(group)
                times = sorted(row["duration_ms"] for row in measurements)
                summary = {
                    "arm": arm,
                    "workload": workload,
                    "trials": len(times),
                    "median_ms": statistics.median(times),
                    "p95_ms": times[max(0, int(len(times) * 0.95 + 0.999) - 1)],
                    "read_workload_correct": sum(
                        row["read_workload_correct"] for row in measurements
                    ),
                    "mean_planner_rounds": statistics.mean(
                        row["planner_rounds"] for row in measurements
                    ),
                    "max_overlap": max(row["max_overlap"] for row in measurements),
                    "mean_queue_ms": statistics.mean(row["queue_wait_ms"] for row in measurements),
                    "throughput_per_second": len(measurements)
                    / (
                        sum(
                            measurements[i]["group_wall_ms"]
                            for i in range(0, len(measurements), args.investigations)
                        )
                        / 1000
                    ),
                }
                summaries.append(summary)
                print(json.dumps(summary), flush=True)
    finally:
        governor.shutdown(wait=True)
        event.remove(get_engine(), "checkout", checkout)
        event.remove(get_engine(), "checkin", checkin)
    source_paths = sorted((REPO / "FinResolve/backend/app").rglob("*.py"))
    sha = subprocess.check_output(  # noqa: S603 (fixed git command, no user arguments)
        ["git", "-c", f"safe.directory={REPO.as_posix()}", "rev-parse", "HEAD"],  # noqa: S607
        cwd=REPO,
        text=True,
    ).strip()
    report = {
        "run_id": args.output.name,
        "measurement_kind": "CONTROLLED_PLANNER_REAL_POSTGRES_COMMERCE_HTTP",
        "git_sha": sha,
        "database_backend": "postgresql",
        "python": platform.python_version(),
        "platform": platform.platform(),
        "cpu_count": os.cpu_count(),
        "process_cpu_seconds": time.process_time() - cpu_start,
        "finresolve_peak_checked_out_connections": peak_connections,
        "finresolve_connections_checked_out_at_end": connections,
        "source_service_connection_usage": None,
        "source_changed_during_run": initial_hashes
        != {
            str(p.relative_to(REPO)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in source_paths
        },
        "warmup": args.warmup,
        "investigations": args.investigations,
        "planner_delay_ms": args.planner_delay_ms,
        "global_cap_process_local": 6,
        "source_cap_process_local": 4,
        "live_gemini_calls": 0,
        "tokens": None,
        "api_cost_usd": None,
        "business_task_success": None,
        "summaries": summaries,
        "source_hashes": {
            str(p.relative_to(REPO)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in source_paths
        },
    }
    (args.output / "raw.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    report["raw_sha256"] = hashlib.sha256((args.output / "raw.json").read_bytes()).hexdigest()
    (args.output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    with (args.output / "summary.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(summaries[0]))
        writer.writeheader()
        writer.writerows(summaries)


if __name__ == "__main__":
    main()
