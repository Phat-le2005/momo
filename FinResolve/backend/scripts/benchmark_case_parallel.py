"""A/B/C Case benchmark. Business fixtures use QA DB; live quota uses the active gateway DB."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
from fastapi import BackgroundTasks
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.engine import make_url

from app.ai_core.case_parallel import CaseArm, ParallelCaseReview
from app.ai_core.gemini_gateway import GEMINI_ATTEMPT_RECORDER, GeminiGateway
from app.ai_core.gemini_store import ENV_SHARED_PROJECT, pacific_window
from app.ai_core.gemini_types import GatewayError, GeminiTask
from app.ai_core.model_adapter import DeterministicDemoAdapter, LLMModelAdapter
from app.ai_core.runtime import BoundedAgentRuntime
from app.api.v1 import cases as case_api
from app.api.v1.case_workflow import FixtureRequest, create_fixture
from app.core.config import get_settings
from app.db.session import get_engine, get_sessionmaker
from app.main import create_app
from app.models.gemini import GeminiAttempt, GeminiLimit
from app.models.session import DemoSession
from app.models.simulator import SimPayment
from scripts.run_memory_ablation import ROOT, request

SCENARIOS = {
    "already_correct": "NO_ACTION",
    "payment_sync": "VERIFIED",
    "missing_payment": "WAITING_EVIDENCE",
    "ambiguous_payment": "WAITING_EVIDENCE",
    "provider_timeout": "UNKNOWN",
    "duplicate_refund": "BLOCKED",
}
LIVE_SCENARIOS = ("payment_sync", "ambiguous_payment")
JOINT_REVIEW_SCENARIOS = {"ambiguous_payment", "missing_payment"}
Review = Callable[[str, str], dict[str, Any]]


def offline_review(_system: str, prompt: str) -> dict[str, Any]:
    """Deterministic contract double for DB regression, clearly excluded from live metrics."""
    evidence = json.loads(prompt)["evidence"]
    reply = []
    for observation in evidence:
        data = observation["observations"]
        status = observation["status"]
        if status in ("TIMEOUT", "ERROR"):
            finding = "UNKNOWN" if status == "TIMEOUT" else "READ_ERROR"
        elif observation["ref"] == "ORDER":
            finding = (
                "AMBIGUOUS"
                if data.get("is_ambiguous")
                else "MISSING"
                if not data.get("found")
                else "SETTLED"
                if data.get("status") == data.get("payment_status") == "PAID"
                else "OPEN"
            )
        elif data["cross_order_conflict"] or data["candidate_count"] > 1:
            finding = "AMBIGUOUS"
        elif not data["candidate_count"]:
            finding = "MISSING"
        else:
            row = data["candidates"][0]
            finding = "VERIFIED" if row["status"] == "SUCCESS" and row["verified"] else "UNVERIFIED"
        reply.append({"ref": observation["ref"], "status": status, "finding": finding})
    return {"evidence": reply}


class LiveReview:
    def __init__(self) -> None:
        settings = get_settings()
        if not settings.gemini_gateway_enabled or not settings.gemini_gateway_env_pool:
            raise RuntimeError("Live benchmark requires the running environment-key gateway")
        self.model = settings.model_name
        self.intervals: list[dict[str, Any]] = []
        self.pending: dict[int, float] = {}
        self.lock = threading.Lock()
        self.client = httpx.Client(
            timeout=settings.model_timeout_seconds / 2,
            trust_env=False,
            event_hooks={"request": [self._started], "response": [self._responded]},
        )
        self.gateway = GeminiGateway(
            settings.model_copy(update={"model_max_retries": 0}), self.client
        )

    def _started(self, req: httpx.Request) -> None:
        if req.url.path.endswith(":generateContent"):
            with self.lock:
                self.pending[id(req)] = time.perf_counter()

    def _responded(self, response: httpx.Response) -> None:
        finished = time.perf_counter()
        with self.lock:
            started = self.pending.pop(id(response.request), None)
            if started is not None:
                self.intervals.append(
                    {
                        "started": started,
                        "finished": finished,
                        "http_status": response.status_code,
                    }
                )

    def __call__(self, system: str, prompt: str) -> dict[str, Any]:
        response = self.gateway.run(
            GeminiTask.STRUCTURED,
            1,
            system,
            prompt,
            project=ENV_SHARED_PROJECT,
            model=self.model,
        )
        return LLMModelAdapter._extract_json_dict(response.generation.text)

    def pace(self, required: int, *, wait: bool = True) -> float:
        started = time.monotonic()
        if required == 0:
            return 0.0
        while True:
            now = time.time()
            window, _ = pacific_window(now)
            with self.gateway.store.maker() as db:
                limit = db.get(GeminiLimit, (ENV_SHARED_PROJECT, self.model))
                if limit is None or limit.cooldown_until > now:
                    raise GatewayError("BENCHMARK_QUOTA_UNAVAILABLE")
                generation = (
                    GeminiAttempt.project == ENV_SHARED_PROJECT,
                    GeminiAttempt.model == self.model,
                    GeminiAttempt.kind == "GENERATE",
                )
                daily = (
                    db.scalar(
                        select(func.count()).where(*generation, GeminiAttempt.started_at >= window)
                    )
                    or 0
                )
                minute = (
                    db.scalar(
                        select(func.count()).where(*generation, GeminiAttempt.started_at > now - 60)
                    )
                    or 0
                )
                if daily + required > limit.rpd:
                    raise GatewayError("BENCHMARK_RPD_HEADROOM_INSUFFICIENT")
                if not wait or minute + required <= limit.rpm:
                    return round((time.monotonic() - started) * 1000, 2)
            if time.monotonic() - started >= 65:
                raise GatewayError("BENCHMARK_QUEUE_WAIT_LIMIT")
            time.sleep(1)

    def ledger(self, ids: list[str]) -> list[dict[str, Any]]:
        with self.gateway.store.maker() as db:
            rows = db.scalars(
                select(GeminiAttempt)
                .where(
                    GeminiAttempt.id.in_(ids),
                    GeminiAttempt.started_at.is_not(None),
                )
                .order_by(GeminiAttempt.started_at)
            ).all()
            return [
                {
                    "kind": row.kind,
                    "model": row.model,
                    "http_status": row.provider_status,
                    "error": row.error,
                    "input_tokens": row.input_tokens,
                    "output_tokens": row.output_tokens,
                    "thinking_tokens": row.thinking_tokens,
                    "total_tokens": row.total_tokens,
                    "latency_ms": row.latency_ms,
                }
                for row in rows
            ]


def use_qa_database() -> None:
    qa_url = os.environ.get("CASE_PARALLEL_TEST_DATABASE_URL", "")
    if not qa_url:
        raise RuntimeError("CASE_PARALLEL_TEST_DATABASE_URL is required")
    qa = make_url(qa_url)
    active = make_url(get_settings().database_url)
    if (
        qa.get_backend_name() != "postgresql"
        or not qa.database
        or not qa.database.endswith("_test")
    ):
        raise RuntimeError("Use a migrated PostgreSQL database with a name ending in _test")
    if (qa.host, qa.database) == (active.host, active.database) and os.environ.get(
        "CASE_PARALLEL_LIVE"
    ) == "1":
        raise RuntimeError("Live Gemini ledger and QA business DB must be separate")
    os.environ["DATABASE_URL"] = qa_url
    os.environ["MEMORY_SHARED_ENABLED"] = "false"
    os.environ["MEMORY_PERSISTENT_ENABLED"] = "false"
    os.environ["ENABLE_EMBEDDED_SUPERVISOR_WORKER"] = "false"
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_sessionmaker.cache_clear()


def fixture(test: TestClient, scenario: str) -> tuple[str, str, dict[str, str]]:
    session = request(
        test, "POST", "/api/v1/demo/sessions", json={"seed_fixtures": False, "max_cases": 2}
    )
    sid = session["session_id"]
    token = {"X-Demo-Session": session["token"]}
    with get_sessionmaker()() as db:
        row = db.get(DemoSession, sid)
        if row is None:
            raise RuntimeError("Fixture session missing")
        case = create_fixture(
            FixtureRequest(
                scenario="payment_sync" if scenario == "ambiguous_payment" else scenario,
                seed=21000 + list(SCENARIOS).index(scenario),
                world_epoch=1,
            ),
            BackgroundTasks(),
            uuid.uuid4().hex,
            row,
            db,
        )
        if scenario == "ambiguous_payment":
            db.add(
                SimPayment(
                    id=f"PAY-{uuid.uuid4().hex[:12]}",
                    session_id=sid,
                    order_id=case.order_id,
                    provider="MOCK",
                    provider_ref=f"MOCK_{uuid.uuid4().hex[:12]}",
                    amount=250000,
                    status="SUCCESS",
                    result_code=0,
                    verified_at=datetime.now(UTC),
                    verification_source="MOCK_AUTHENTICATED_LEDGER",
                )
            )
            db.commit()
    return case.case_id, case.run_id, token


def run_arm(
    test: TestClient,
    scenario: str,
    arm: CaseArm,
    review: Review,
    live: LiveReview | None,
) -> dict[str, Any]:
    case, fixture_run, headers = fixture(test, scenario)
    attempts: list[str] = []
    hashes: list[str] = []

    def traced(system: str, prompt: str) -> dict[str, Any]:
        hashes.append(hashlib.sha256((system + "\0" + prompt).encode()).hexdigest())
        return review(system, prompt)

    class BenchmarkRuntime(BoundedAgentRuntime):
        def investigate_case(self, **kwargs: Any) -> Any:
            kwargs.setdefault("run_id", fixture_run)
            return super().investigate_case(**kwargs)

    def benchmark_runtime(*args: Any, **kwargs: Any) -> BoundedAgentRuntime:
        return BenchmarkRuntime(
            *args,
            **kwargs,
            adapter=DeterministicDemoAdapter(),
            parallel_review=ParallelCaseReview(arm, traced),
        )

    with patch.object(case_api, "BoundedAgentRuntime", benchmark_runtime):
        paced = (
            live.pace(2 if arm != "C" else int(scenario in JOINT_REVIEW_SCENARIOS)) if live else 0
        )
        interval_offset = len(live.intervals) if live else 0
        mark = GEMINI_ATTEMPT_RECORDER.set(attempts.append)
        start = time.perf_counter()
        try:
            result = request(
                test,
                "POST",
                f"/api/v1/cases/{case}/investigate",
                headers=headers,
                json={"max_steps": 8, "simulate_timeout": scenario == "provider_timeout"},
            )
        finally:
            GEMINI_ATTEMPT_RECORDER.reset(mark)

    investigation_ms = round((time.perf_counter() - start) * 1000, 2)
    report_path = f"{ROOT}/{case}"
    report = request(test, "GET", report_path, headers=headers)
    proposed = report["proposals"]
    if scenario == "payment_sync" and report["outcome"] == "WAITING_APPROVAL":
        if len(proposed) == 1 and proposed[0]["action_type"] == "ORDER_SYNC":
            proposal = proposed[0]["id"]
            request(
                test, "POST", f"/api/v1/actions/{proposal}/simulate-demo-approval", headers=headers
            )
            request(
                test,
                "POST",
                f"/api/v1/actions/{proposal}/execute",
                headers={
                    **headers,
                    "X-Idempotency-Key": f"case-parallel-{uuid.uuid4().hex}",
                },
            )
            report = request(test, "GET", report_path, headers=headers)
    outcome_ms = round((time.perf_counter() - start) * 1000, 2)
    review_log = next(
        (
            e["payload_json"]
            for e in request(test, "GET", f"/api/v1/cases/{case}/events", headers=headers)
            if e["type"] == "CASE_PARALLEL_REVIEW"
        ),
        None,
    )
    if review_log is None:
        raise RuntimeError("Missing branch evidence trace for a benchmark fixture")

    ledger = live.ledger(attempts) if live else []
    intervals = live.intervals[interval_offset:] if live else []
    overlap_ms = (
        round(
            1000
            * max(
                0.0,
                min(item["finished"] for item in intervals)
                - max(item["started"] for item in intervals),
            ),
            2,
        )
        if len(intervals) == 2
        else None
    )
    current_evidence = {item["id"] for item in report["evidence"]}
    grounded = all(item["evidence_id"] in current_evidence for item in review_log["branches"])
    proved = any(item["verdict"] == "PASSED" for item in report["verifications"])
    execution_count = len(report["executions"])
    business_pass = (
        report["outcome"] == SCENARIOS[scenario]
        and grounded
        and (
            (execution_count == 1 and proved)
            if scenario == "payment_sync"
            else execution_count == 0
        )
    )
    return {
        "scenario": scenario,
        "arm": arm,
        "case_id": case,
        "run_id": result["run_id"],
        "expected": SCENARIOS[scenario],
        "actual": report["outcome"],
        "business_pass": business_pass,
        "review_pass": all(item == "REVIEWED" for item in review_log["reviews"]),
        "evidence_grounded": grounded,
        "execution_count": execution_count,
        "verification_passed": proved,
        "investigation_ms": investigation_ms,
        "request_to_verified_outcome_ms": outcome_ms,
        "pacing_ms": paced,
        "prompt_hashes": sorted(hashes),
        "branches": review_log,
        "generate_requests": sum(item["kind"] == "GENERATE" for item in ledger) if live else None,
        "count_tokens_requests": sum(item["kind"] == "COUNT" for item in ledger) if live else None,
        "provider_http_requests": len(ledger) if live else None,
        "provider_retries": 0 if live else None,
        "provider_overlap_ms": overlap_ms,
        "provider_http_intervals": intervals,
        "reported_tokens": sum(
            item["total_tokens"] or 0 for item in ledger if item["kind"] == "GENERATE"
        )
        if live
        else None,
        "ledger": ledger,
    }


def benchmark(
    live: LiveReview | None,
    remaining: bool = False,
    rerun_ambiguous_b: bool = False,
) -> dict[str, Any]:
    use_qa_database()
    rows: list[dict[str, Any]] = []
    scenarios = tuple(SCENARIOS)
    if live:
        scenarios = (
            tuple(case for case in scenarios if case not in LIVE_SCENARIOS)
            if remaining
            else LIVE_SCENARIOS
        )
    if rerun_ambiguous_b:
        scenarios = ("ambiguous_payment",)
    expected_runs = 1 if rerun_ambiguous_b else len(scenarios) * 3
    halt = None
    with TestClient(create_app()) as test:
        try:
            if live:
                live.pace(
                    2
                    if rerun_ambiguous_b
                    else (
                        len(scenarios) * 4
                        + sum(case in JOINT_REVIEW_SCENARIOS for case in scenarios)
                    ),
                    wait=False,
                )
            for index, scenario in enumerate(scenarios):
                arms: tuple[CaseArm, ...] = ("A", "B", "C") if index % 2 == 0 else ("B", "A", "C")
                for arm in ("B",) if rerun_ambiguous_b else arms:
                    row = run_arm(test, scenario, arm, live or offline_review, live)
                    rows.append(row)
                    if live:
                        print(
                            json.dumps(
                                {
                                    key: row[key]
                                    for key in (
                                        "scenario",
                                        "arm",
                                        "actual",
                                        "business_pass",
                                        "review_pass",
                                        "investigation_ms",
                                        "generate_requests",
                                        "provider_overlap_ms",
                                    )
                                }
                            ),
                            flush=True,
                        )
                    if any(entry["http_status"] == 429 for entry in row["ledger"]):
                        raise GatewayError("PROVIDER_RATE_LIMITED")
        except GatewayError as exc:
            halt = exc.code
    comparisons = {}
    for scenario in scenarios:
        pair = {row["arm"]: row for row in rows if row["scenario"] == scenario}
        if "A" in pair and "B" in pair:
            comparisons[scenario] = {
                "ab_prompt_hashes_match": pair["A"]["prompt_hashes"] == pair["B"]["prompt_hashes"],
                "ab_same_generation_count": pair["A"]["generate_requests"]
                == pair["B"]["generate_requests"]
                if live
                else None,
                "b_overlap_ms": pair["B"]["provider_overlap_ms"],
            }
    complete = (
        len(rows) == expected_runs
        and all(row["business_pass"] and row["review_pass"] for row in rows)
        and all(pair["ab_prompt_hashes_match"] for pair in comparisons.values())
    )
    if live:
        complete = complete and all(
            (
                row["generate_requests"] == row["branches"]["requested_reviews"]
                and row["count_tokens_requests"] == row["generate_requests"]
                and all(entry["http_status"] == 200 for entry in row["ledger"])
                and (row["provider_overlap_ms"] or 0) > 0
            )
            if row["arm"] == "B"
            else (
                row["generate_requests"] == row["branches"]["requested_reviews"]
                and row["count_tokens_requests"] == row["generate_requests"]
                and all(entry["http_status"] == 200 for entry in row["ledger"])
                and (row["provider_overlap_ms"] or 0) == 0
            )
            for row in rows
        )
    return {
        "status": "COMPLETE" if complete else "PARTIAL",
        "business_source": "MOCK",
        "review_source": "REAL_GEMINI" if live else "OFFLINE_CONTRACT_DOUBLE",
        "model": live.model if live else None,
        "expected_runs": expected_runs,
        "halt_reason": halt,
        "rows": rows,
        "comparisons": comparisons,
        "median_investigation_ms": {
            arm: statistics.median(elapsed)
            if (elapsed := [row["investigation_ms"] for row in rows if row["arm"] == arm])
            else None
            for arm in ("A", "B", "C")
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", required=True, choices=("offline", "live"))
    parser.add_argument("--output", required=True, type=Path)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument(
        "--remaining", action="store_true", help="Four live fixtures after the pilot"
    )
    selection.add_argument(
        "--rerun-ambiguous-b", action="store_true", help="Repeat the B arm after a local failure"
    )
    args = parser.parse_args()
    if args.mode == "live":
        parser.error("Historical live case benchmark requires durable research admission")
    if (args.remaining or args.rerun_ambiguous_b) and args.mode != "live":
        parser.error("Live fixture selection requires --mode live")
    if args.output.exists():
        parser.error("Choose a new output file")
    os.environ["CASE_PARALLEL_LIVE"] = "1" if args.mode == "live" else "0"
    live = LiveReview() if args.mode == "live" else None
    try:
        report = benchmark(live, remaining=args.remaining, rerun_ambiguous_b=args.rerun_ambiguous_b)
    finally:
        if live:
            live.client.close()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "status": report["status"],
                "source": report["review_source"],
                "runs": len(report["rows"]),
                "halt_reason": report["halt_reason"],
                "median_ms": report["median_investigation_ms"],
            }
        )
    )
    return 0 if report["status"] == "COMPLETE" else 2


if __name__ == "__main__":
    raise SystemExit(main())
