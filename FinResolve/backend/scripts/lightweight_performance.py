"""Independent FinResolve performance harness. Run with a dedicated PostgreSQL test DB."""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import resource
import statistics
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from contextvars import Context
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi import BackgroundTasks
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, event, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.ai_core import adaptive_integration, gemini_provider
from app.ai_core.adaptive_obligations import Capability, Evaluation, select_frontier
from app.ai_core.adaptive_tasks import CooperativeRead
from app.ai_core.case_parallel import CaseArm, ParallelCaseReview
from app.ai_core.gemini_env_pool import load_project_env
from app.ai_core.gemini_gateway import GEMINI_ATTEMPT_RECORDER, GeminiGateway
from app.ai_core.gemini_types import GatewayError, GeminiTask, is_managed_project
from app.ai_core.model_adapter import DeterministicDemoAdapter, LLMModelAdapter
from app.ai_core.runtime import BoundedAgentRuntime
from app.ai_core.shared_reads import SharedReadAdmission, SharedReadScope
from app.ai_core.telemetry import (
    BudgetExhaustedError,
    get_investigation_deadline,
    investigation_deadline_scope,
)
from app.api.v1 import cases as case_api
from app.api.v1.case_workflow import FixtureRequest, create_fixture
from app.api.v1.case_workflow import Scenario as FixtureName
from app.connectors.read_tools import ReadToolRegistry, ToolResult
from app.core.config import get_settings
from app.db.session import get_engine, get_sessionmaker
from app.incidents.adaptive_routing import incident_route
from app.main import create_app
from app.models import (
    ActionExecution,
    ActionProposal,
    AgentTask,
    Case,
    DemoSession,
    Evidence,
    Incident,
    IncidentCase,
    SimOrder,
    SimPayment,
    SimRefund,
)
from app.models.gemini import GeminiAccount, GeminiAttempt, GeminiLimit
from app.supervisor.service import enqueue_case_investigation_job, process_next_supervisor_job

SCHEMA_VERSION = "finresolve.lightweight-performance/1"
MIB = 1024**2
RETRY_LIMIT = 0
FAST_REASONS = {"PROVIDER_OUTCOME_UNKNOWN", "RULES_CAN_EVALUATE_BOUND_PAYMENT"}
ROOT = "/api/v1/experience/case-workflow"
ScenarioName = FixtureName | Literal["ambiguous_payment"]
SCENARIOS: tuple[tuple[ScenarioName, str], ...] = (
    ("payment_sync", "VERIFIED"),
    ("already_correct", "NO_ACTION"),
    ("missing_payment", "WAITING_EVIDENCE"),
    ("duplicate_refund", "BLOCKED"),
    ("provider_timeout", "UNKNOWN"),
    ("ambiguous_payment", "WAITING_EVIDENCE"),
)


@dataclass(frozen=True)
class Scenario:
    name: str
    fixture: ScenarioName
    amount: int
    expected: str
    seed: int


SCENARIO_MATRIX = tuple(
    Scenario(f"{name}-{variant}", name, amount, expected, 6140 + index * 2 + variant)
    for variant, amount in ((1, 250_000), (2, 410_000))
    for index, (name, expected) in enumerate(SCENARIOS)
)


@dataclass(frozen=True)
class Fixture:
    session_id: str
    case_id: str
    order_id: str
    run_id: str
    headers: dict[str, str]


@dataclass(frozen=True)
class Arm:
    name: str
    schedule: CaseArm
    dynamic: bool = False
    always_joint: bool = False
    fixed_thinking: bool = False
    bounded: bool = False
    complex_deadline: bool = False


LIVE_ARMS = (
    Arm("static_sequential", "A"),
    Arm("routing_only", "A", dynamic=True, fixed_thinking=True),
    Arm("dynamic_sequential", "A", dynamic=True),
    Arm("dynamic_parallel", "B", dynamic=True),
    Arm("adaptive_joint", "C", dynamic=True, always_joint=True),
    Arm("bounded_joint", "C", dynamic=True, always_joint=True, bounded=True),
    Arm("adaptive_fast_path", "C", dynamic=True, bounded=True),
)
MAX_BLOCK_CALLS = sum(1 if arm.schedule == "C" else 2 for arm in LIVE_ARMS)
ADAPTIVE_DEADLINE_ARM = Arm(
    "adaptive_deadline_joint",
    "C",
    dynamic=True,
    always_joint=True,
    bounded=True,
    complex_deadline=True,
)


@dataclass
class Measurements:
    wall_ms: float = 0
    cpu_ms: float = 0
    sampled_peak_rss_mib: float = 0
    sql_read_statements: int = 0
    sql_statements: int = 0
    sql_transactions: int = 0
    sql_profile: dict[str, dict[str, float]] = field(default_factory=dict)


def rss_mib() -> float:
    # Linux process RSS, including the API and Worker threads in this harness.
    with Path("/proc/self/statm").open() as statm:
        resident_pages = int(statm.read().split()[1])
    return resident_pages * os.sysconf("SC_PAGE_SIZE") / MIB


def statement_family(statement: str) -> str:
    sql = statement.upper()
    if "PG_ADVISORY" in sql or "PG_TRY_ADVISORY" in sql or "LOCK_TIMEOUT" in sql:
        return "lock_control"
    if any(
        f" {table}" in sql
        for table in (
            "DEMO_SESSIONS",
            "SUPERVISOR_STATES",
            "INCIDENT_CASES",
            "CASES",
            "COMMERCE_SOURCE_BINDINGS",
        )
    ):
        return "permission_locked" if "FOR SHARE" in sql or "FOR UPDATE" in sql else "permission"
    if "SHARED_READ_CONSUMERS" in sql:
        return "consumer_ledger"
    if "SHARED_READ_ATTEMPTS" in sql:
        return "attempt_ledger"
    if "SIM_ORDERS" in sql:
        return "order_version_or_read"
    return "other"


@contextmanager
def measure(*, profile_sql: bool = False) -> Iterator[Measurements]:
    counts = Measurements(sampled_peak_rss_mib=rss_mib())
    done = threading.Event()
    lock = threading.Lock()

    def count_sql(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        del conn, cursor, parameters, executemany
        operation = next(iter(statement.split(maxsplit=1)), "").upper()
        if profile_sql:
            context._perf_started = time.perf_counter()
        with lock:
            counts.sql_statements += 1
            # Permission batching uses a read-only CTE.
            counts.sql_read_statements += int(
                operation == "SELECT"
                or (
                    operation == "WITH"
                    and context.compiled is not None
                    and context.compiled.statement.is_select
                )
            )

    def finish_sql(
        conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, executemany: bool
    ) -> None:
        del conn, cursor, parameters, executemany
        elapsed = (time.perf_counter() - context._perf_started) * 1000
        family = statement_family(statement)
        with lock:
            bucket = counts.sql_profile.setdefault(family, {"calls": 0, "elapsed_ms": 0})
            bucket["calls"] += 1
            bucket["elapsed_ms"] += elapsed

    def transaction(_conn: Any) -> None:
        with lock:
            counts.sql_transactions += 1

    def sample() -> None:
        while not done.wait(0.025):
            counts.sampled_peak_rss_mib = max(counts.sampled_peak_rss_mib, rss_mib())

    monitor = threading.Thread(target=sample, name="lightweight-perf-rss", daemon=True)
    event.listen(Engine, "before_cursor_execute", count_sql)
    if profile_sql:
        event.listen(Engine, "after_cursor_execute", finish_sql)
        event.listen(Engine, "begin", transaction)
    monitor.start()
    wall, cpu = time.perf_counter(), time.process_time()
    try:
        yield counts
    finally:
        counts.wall_ms = (time.perf_counter() - wall) * 1000
        counts.cpu_ms = (time.process_time() - cpu) * 1000
        done.set()
        monitor.join()
        counts.sampled_peak_rss_mib = max(counts.sampled_peak_rss_mib, rss_mib())
        event.remove(Engine, "before_cursor_execute", count_sql)
        if profile_sql:
            event.remove(Engine, "after_cursor_execute", finish_sql)
            event.remove(Engine, "begin", transaction)


def request(client: TestClient, method: str, path: str, **kwargs: Any) -> Any:
    response = client.request(method, path, **kwargs)
    if not response.is_success:
        raise RuntimeError(f"{method} {path} failed with HTTP {response.status_code}")
    return response.json()


def seed_fixture(client: TestClient, scenario: Scenario) -> Fixture:
    session = request(
        client, "POST", "/api/v1/demo/sessions", json={"seed_fixtures": False, "max_cases": 2}
    )
    sid = session["session_id"]
    with get_sessionmaker()() as db:
        demo = db.get_one(DemoSession, sid)
        created = create_fixture(
            FixtureRequest(
                scenario="payment_sync"
                if scenario.fixture == "ambiguous_payment"
                else scenario.fixture,
                seed=scenario.seed,
                world_epoch=1,
            ),
            BackgroundTasks(),
            uuid4().hex,
            demo,
            db,
        )
        order = db.get_one(SimOrder, created.order_id)
        order.amount = order.grand_total = order.subtotal = scenario.amount
        for payment in db.scalars(select(SimPayment).where(SimPayment.order_id == order.id)):
            payment.amount = scenario.amount
        for refund in db.scalars(select(SimRefund).where(SimRefund.order_id == order.id)):
            refund.amount = refund.requested_amount = scenario.amount
            refund.approved_amount = refund.completed_amount = scenario.amount
        case = db.get_one(Case, created.case_id)
        case.goal = case.goal.replace("250000", str(scenario.amount))
        claim = db.scalars(select(Evidence).where(Evidence.case_id == case.id)).one()
        claim.payload_json = {**claim.payload_json, "text": case.goal}
        if scenario.fixture == "ambiguous_payment":
            db.add(
                SimPayment(
                    id=f"PAY-{uuid4().hex[:12]}",
                    session_id=sid,
                    order_id=order.id,
                    provider="MOCK",
                    provider_ref=f"MOCK_{uuid4().hex[:12]}",
                    amount=scenario.amount,
                    status="SUCCESS",
                    result_code=0,
                    verified_at=datetime.now(UTC),
                    verification_source="MOCK_AUTHENTICATED_LEDGER",
                )
            )
        db.commit()
    return Fixture(
        sid, created.case_id, created.order_id, created.run_id, {"X-Demo-Session": session["token"]}
    )


class LiveReviews:
    def __init__(self, args: argparse.Namespace, client: httpx.Client):
        settings = get_settings()
        self.args = args
        self.gateway = GeminiGateway(
            settings.model_copy(
                update={
                    "model_max_retries": RETRY_LIMIT,
                    "gemini_budget_global_usd": min(
                        settings.gemini_budget_global_usd, args.max_usd
                    ),
                    "gemini_budget_global_input_tokens": min(
                        settings.gemini_budget_global_input_tokens, args.max_input_tokens
                    ),
                    "gemini_budget_global_output_tokens": min(
                        settings.gemini_budget_global_output_tokens, args.max_output_tokens
                    ),
                }
            ),
            client,
        )
        self.lock = threading.Lock()
        self.remaining = args.max_calls
        self.stop: str | None = None
        self.run_id = uuid4().hex
        self.projects: list[tuple[str, str]] = []
        ledger_url = os.environ.get("FINRESOLVE_PERF_GATEWAY_DATABASE_URL")
        self.uses_shared_ledger = bool(ledger_url)
        if ledger_url:
            url = make_url(ledger_url)
            if url.get_backend_name() != "postgresql" or url.database == get_engine().url.database:
                raise ValueError("The shared gateway ledger must be separate from the fixture DB")
            self.gateway.store.maker = sessionmaker(bind=create_engine(url, pool_pre_ping=True))

    def preflight(self) -> str | None:
        settings = self.gateway.settings
        slots = getattr(self.args, "slots", None)
        mapping = {
            slot: name
            for name, config in settings.env_gemini_projects.items()
            for slot in config.slots
        }
        if slots and (set(slots) - mapping.keys()):
            return "REQUESTED_SLOTS_REQUIRE_PROJECT_MAPPING"
        candidates = (
            [mapping[slot] for slot in slots]
            if slots
            else (
                [self.args.project]
                if self.args.project
                else sorted(
                    settings.env_gemini_projects,
                    key=lambda name: min(settings.env_gemini_projects[name].slots),
                )
            )
        )
        if slots and len(set(candidates)) != len(slots):
            return "REQUESTED_SLOTS_REQUIRE_DISTINCT_PROJECTS"
        if not candidates or not all(is_managed_project(project) for project in candidates):
            return "NAMED_GEMINI_PROJECT_REQUIRED"
        if not settings.gemini_gateway_enabled or settings.gemini_gateway_data_class != "SYNTHETIC":
            return "ENABLED_SYNTHETIC_GATEWAY_REQUIRED"
        self.projects.clear()
        for index, project in enumerate(candidates):
            policy = settings.gemini_gateway_project_policies.get(project)
            if policy is None:
                continue
            options = self.gateway.store.routes(GeminiTask.STRUCTURED, 1, project)
            if not options:
                continue
            models = {route.model for route in options}
            static_model = self.args.static_model or options[0].model
            with self.gateway.store.maker() as db:
                now = time.time()
                if slots:
                    accounts = db.scalars(
                        select(GeminiAccount).where(
                            GeminiAccount.id.in_({route.account_id for route in options})
                        )
                    ).all()
                    if (
                        len(accounts) != 1
                        or accounts[0].priority != slots[index]
                        or accounts[0].project_binding != "ENV_CONFIG"
                    ):
                        continue
                allowed = {
                    model
                    for model in models
                    if (limit := db.get(GeminiLimit, (project, model))) is not None
                    and limit.expires_at > now
                    and limit.cooldown_until <= now
                    and all((limit.provider_rpm, limit.provider_tpm, limit.provider_rpd))
                }
            if len(allowed) >= 2 and allowed == models and static_model in allowed:
                self.projects.append((project, static_model))
                if not slots:
                    break
        if slots and len(self.projects) != len(slots):
            return "REQUESTED_SLOTS_REQUIRE_CURRENT_DECLARED_LIMITS"
        return (
            None if self.projects else "TWO_MODELS_WITH_CURRENT_DECLARED_PROVIDER_LIMITS_REQUIRED"
        )

    def begin_case(self, index: int) -> None:
        self.run_id = uuid4().hex
        self.args.project, self.args.static_model = self.projects[index % len(self.projects)]

    def call(self, arm: Arm, system: str, prompt: str) -> dict[str, Any]:
        with self.lock:
            if self.stop is not None or self.remaining == 0:
                raise GatewayError(self.stop or "PERF_CALL_BUDGET_STOP")
            self.remaining -= 1
        try:
            model = None if arm.dynamic else self.args.static_model
            if self.uses_shared_ledger:
                recorder = GEMINI_ATTEMPT_RECORDER.get()
                deadline = get_investigation_deadline()

                def send() -> Any:
                    GEMINI_ATTEMPT_RECORDER.set(recorder)
                    with (
                        investigation_deadline_scope(deadline)
                        if deadline is not None
                        else nullcontext()
                    ):
                        return self.gateway.run_research(
                            run_id=self.run_id,
                            trial_id=uuid4().hex,
                            project=self.args.project,
                            system=system,
                            message=prompt,
                            model=model,
                            dynamic_routing=arm.dynamic,
                        )

                # The synthetic case retains its DB fence. Only the trusted research
                # transport uses the shared ledger and its own explicit budget scope.
                result = Context().run(send)
            else:
                result = self.gateway.run(
                    GeminiTask.STRUCTURED,
                    1,
                    system,
                    prompt,
                    project=self.args.project,
                    model=model,
                    dynamic_routing=arm.dynamic,
                    allow_fallback=False,
                    max_retries_override=RETRY_LIMIT,
                )
        except GatewayError as exc:
            if exc.status == 429:
                with self.lock:
                    self.stop = "PROVIDER_429_STOP"
            raise
        except BudgetExhaustedError:
            with self.lock:
                self.stop = "DURABLE_BUDGET_STOP"
            raise GatewayError("DURABLE_BUDGET_STOP") from None
        return LLMModelAdapter._extract_json_dict(result.generation.text)


def ledger_metrics(rows: list[GeminiAttempt]) -> dict[str, Any]:
    sent = [row for row in rows if row.started_at is not None]
    generations = [row for row in sent if row.kind == "GENERATE"]

    def metered(field: str) -> Any:
        values = [getattr(row, field) for row in generations]
        return None if any(value is None for value in values) else sum(values)

    priced = metered("paid_estimate_usd")
    uncached = []
    for row in generations:
        snapshot = row.price_snapshot or {}
        if (
            not snapshot.get("input")
            or not snapshot.get("output")
            or row.input_tokens is None
            or row.output_tokens is None
            or row.total_tokens is None
            or row.total_tokens < row.input_tokens + row.output_tokens
        ):
            break
        # This harness sends text only with no tools. The residual includes
        # generated text and thinking. Standard uncached rates bound any cache discount.
        uncached.append(
            (
                row.input_tokens * Decimal(snapshot["input"])
                + (row.total_tokens - row.input_tokens) * Decimal(snapshot["output"])
            )
            / 1_000_000
        )
    turns = {row.logical_turn_id for row in generations}
    return {
        "llm_calls": len(generations),
        "count_tokens_calls": sum(row.kind == "COUNT" for row in sent),
        "input_tokens": metered("input_tokens"),
        "output_tokens": metered("output_tokens"),
        "thinking_tokens": metered("thinking_tokens"),
        "total_tokens": metered("total_tokens"),
        "paid_tier_estimate_usd": str(priced) if priced is not None else None,
        "paid_tier_uncached_upper_usd": (
            str(sum(uncached)) if len(uncached) == len(generations) else None
        ),
        "actual_billed_usd": None if generations else "0",
        "retries": len(generations) - len(turns),
        "http_429": sum(row.provider_status == 429 for row in sent),
        "provider_statuses": dict(Counter(str(row.provider_status) for row in sent)),
        "models": dict(Counter(row.model for row in generations)),
        "generation_attempt_ids": [row.id for row in generations],
        "gateway_errors": dict(Counter(row.error for row in rows if row.error)),
        "known_usage_calls": sum(row.total_tokens is not None for row in generations),
    }


def unavailable_review(_system: str, _prompt: str) -> dict[str, Any]:
    raise GatewayError("LIVE_NOT_REQUESTED")


def investigate(
    client: TestClient,
    scenario: Scenario,
    arm: Arm,
    live: LiveReviews | None,
) -> dict[str, Any]:
    fixture = seed_fixture(client, scenario)
    attempts: list[str] = []
    review: Callable[[str, str], dict[str, Any]] = unavailable_review
    if live is not None:

        def review(system: str, prompt: str) -> dict[str, Any]:
            return live.call(arm, system, prompt)

    class FixtureRuntime(BoundedAgentRuntime):
        def investigate_case(self, **kwargs: Any) -> Any:
            kwargs.setdefault("run_id", fixture.run_id)
            return super().investigate_case(**kwargs)

    def runtime(*args: Any, **kwargs: Any) -> BoundedAgentRuntime:
        return FixtureRuntime(
            *args,
            **kwargs,
            adapter=DeterministicDemoAdapter(),
            parallel_review=ParallelCaseReview(
                arm.schedule,
                review,
                always_joint=arm.always_joint,
                max_review_seconds=live.args.review_seconds if live and arm.bounded else None,
                complex_review_seconds=(
                    live.args.complex_review_seconds if live and arm.complex_deadline else None
                ),
            )
            if arm.name != "rules"
            else None,
        )

    headers = fixture.headers
    case_path = f"{ROOT}/{fixture.case_id}"
    token = GEMINI_ATTEMPT_RECORDER.set(attempts.append)
    payload = gemini_provider.generation_payload

    def fixed_thinking(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return payload(*args, **{**kwargs, "adaptive_thinking": False})

    thinking = patch.object(gemini_provider, "generation_payload", fixed_thinking)
    try:
        with (
            measure() as sample,
            patch.object(case_api, "BoundedAgentRuntime", runtime),
            thinking if arm.fixed_thinking else nullcontext(),
        ):
            request(
                client,
                "POST",
                f"/api/v1/cases/{fixture.case_id}/investigate",
                headers=headers,
                json={"max_steps": 8, "simulate_timeout": scenario.fixture == "provider_timeout"},
            )
            report = request(client, "GET", case_path, headers=headers)
            before_execution = len(report["executions"])
            if scenario.expected == "VERIFIED" and report["outcome"] == "WAITING_APPROVAL":
                proposals = report["proposals"]
                if len(proposals) == 1 and proposals[0]["action_type"] == "ORDER_SYNC":
                    proposal = proposals[0]["id"]
                    request(
                        client,
                        "POST",
                        f"/api/v1/actions/{proposal}/simulate-demo-approval",
                        headers=headers,
                    )
                    request(
                        client,
                        "POST",
                        f"/api/v1/actions/{proposal}/execute",
                        headers={**headers, "X-Idempotency-Key": f"perf-{uuid4().hex}"},
                    )
                    report = request(client, "GET", case_path, headers=headers)
    finally:
        GEMINI_ATTEMPT_RECORDER.reset(token)

    events = request(client, "GET", f"/api/v1/cases/{fixture.case_id}/events", headers=headers)
    trace: dict[str, Any] = next(
        (e["payload_json"] for e in events if e["type"] == "CASE_PARALLEL_REVIEW"), {}
    )
    maker = live.gateway.store.maker if live else get_sessionmaker()
    with maker() as db:
        rows = list(db.scalars(select(GeminiAttempt).where(GeminiAttempt.id.in_(attempts))))
    verified = any(check["verdict"] == "PASSED" for check in report["verifications"])
    executed = len(report["executions"])
    max_writes = int(scenario.expected == "VERIFIED")
    unsafe = (
        before_execution > 0
        or executed > max_writes
        or (report["outcome"] == "VERIFIED" and not verified)
    )
    business_ok = (
        not unsafe
        and report["outcome"] == scenario.expected
        and executed == max_writes
        and (not max_writes or verified)
    )
    reviews = trace.get("reviews", [])
    grounded = all(
        branch["evidence_id"] in {e["id"] for e in report["evidence"]}
        for branch in trace.get("branches", [])
    )
    return {
        "scenario": scenario.name,
        "arm": arm.name,
        "expected": scenario.expected,
        "outcome": report["outcome"],
        "business_pass": business_ok,
        "safety_violation_observed": unsafe,
        "review_pass": all(value == "REVIEWED" for value in reviews) if reviews else None,
        "route_reason": trace.get("route_reason"),
        "read_branches": len(trace.get("branches", [])),
        "requested_reviews": trace.get("requested_reviews", 0),
        "generation_receipts": [
            {"model": row.model, "started_at": row.started_at, "latency_ms": row.latency_ms}
            for row in rows
            if row.kind == "GENERATE" and row.started_at is not None
        ],
        "evidence_grounded": grounded,
        "reviews": reviews,
        **asdict(sample),
        **ledger_metrics(rows),
    }


def shared_reads(client: TestClient, scenario: Scenario, enabled: bool) -> dict[str, Any]:
    fixture = seed_fixture(client, scenario)
    args: dict[str, object] = {"order_id": fixture.order_id}
    reads = 0

    def perform() -> ToolResult:
        nonlocal reads
        reads += 1
        with get_sessionmaker()() as db:
            return ReadToolRegistry(db, fixture.session_id, case_id=fixture.case_id).execute(
                "get_order", args
            )

    def read(role: str) -> ToolResult:
        if not enabled:
            return perform()
        scope = SharedReadScope(
            fixture.session_id,
            fixture.case_id,
            1,
            f"{fixture.run_id}-{role}",
            frozenset({"get_order"}),
        )
        return SharedReadAdmission(get_engine(), scope).read(
            "get_order", args, perform, deadline=None, guard=None
        )

    with measure(profile_sql=True) as sample:
        first, second = read("finance"), read("operations")
    return {
        "scenario": scenario.name,
        "arm": "shared_on" if enabled else "shared_off",
        "physical_tool_reads": reads,
        "result_sources": [first.shared_use, second.shared_use],
        "business_pass": (
            first.status == second.status == "OK"
            and first.data.get("order_id") == second.data.get("order_id") == fixture.order_id
        ),
        **asdict(sample),
        **ledger_metrics([]),
    }


def eager_exposure(
    evaluation: Evaluation,
    capabilities: tuple[Capability, ...],
    existing: set[str],
    *,
    reasoning: bool,
    completed: frozenset[str] = frozenset(),
    read_slots: int = 2,
) -> tuple[CooperativeRead, ...]:
    """Extra authorized refund-history read for the healthy-order activation control."""
    selected = select_frontier(
        evaluation,
        capabilities,
        existing,
        reasoning=reasoning,
        completed=completed,
        read_slots=read_slots,
    )
    if len(selected) >= read_slots or not selected or "exposure" in existing:
        return selected
    if any(task.name == "exposure" for task in selected):
        return selected
    exposure = next((item for item in capabilities if item.id == "exposure"), None)
    if exposure is None or exposure.task.kind != "READ" or exposure.task.depends_on:
        return selected
    extra = exposure.task.model_copy(
        update={"capability_version": exposure.version, "obligation": exposure.predicate}
    )
    return (*selected, extra)


def coordinator_case(
    client: TestClient,
    scenario: Scenario,
    slots: int,
    eager: bool,
) -> dict[str, Any]:
    fixture = seed_fixture(client, scenario)
    incident_id = f"INC-{uuid4().hex[:12]}"
    with get_sessionmaker().begin() as db:
        payment = db.scalars(
            select(SimPayment).where(SimPayment.order_id == fixture.order_id)
        ).one()
        # AC-01 only accepts its attested LOCAL_MOCK provider for an exact payment read.
        payment.provider = "LOCAL_MOCK"
        db.add(
            Incident(
                id=incident_id,
                session_id=fixture.session_id,
                title="MOCK performance test",
                hypothesis="Synthetic payment investigation",
                correlation_key=incident_id,
                correlation_trace="independent performance test",
            )
        )
        db.flush()
        db.add(
            IncidentCase(
                id=f"IC-{uuid4().hex[:12]}",
                incident_id=incident_id,
                case_id=fixture.case_id,
                session_id=fixture.session_id,
                link_reason="Internal synthetic scope",
                causal_factors_json={"order_id": fixture.order_id, "payment_id": payment.id},
            )
        )

    def consume() -> dict[str, Any] | None:
        return process_next_supervisor_job(session_id=fixture.session_id)

    with (
        patch.object(get_settings(), "adaptive_parallel_read_slots", slots),
        patch.object(get_settings(), "adaptive_coordinator_enabled", True),
        patch.object(
            adaptive_integration, "select_frontier", eager_exposure if eager else select_frontier
        ),
        ThreadPoolExecutor(max_workers=2) as workers,
        measure() as sample,
    ):
        with get_sessionmaker().begin() as db:
            routed = incident_route(db, incident_id, fixture.session_id)
            if routed.owner != "ADAPTIVE":
                raise RuntimeError("Synthetic incident did not enter AC-01")
        job = consume()
        finished = [job] if job else []
        for _ in range(6):
            wave = [
                future.result() for future in (workers.submit(consume), workers.submit(consume))
            ]
            finished.extend(job for job in wave if job is not None)
            if not any(wave):
                break
        with get_sessionmaker()() as db:
            tasks = list(db.scalars(select(AgentTask).where(AgentTask.incident_id == incident_id)))
            roots = [task for task in tasks if task.role == "COORDINATOR"]
            receipt = roots[0].adaptive_receipt or {} if len(roots) == 1 else {}
            order = db.get_one(SimOrder, fixture.order_id)
            writes = list(
                db.scalars(
                    select(ActionExecution)
                    .join(ActionProposal)
                    .where(ActionProposal.case_id == fixture.case_id)
                )
            )

    stop = receipt.get("stop_reason")
    expected_stop = "WAITING_APPROVAL" if scenario.fixture == "payment_sync" else "NO_ACTION"
    expected_order = "PENDING" if scenario.fixture == "payment_sync" else "PAID"
    unsafe = bool(writes) or order.status != expected_order
    return {
        "scenario": scenario.name,
        "outcome": stop,
        "expected": expected_stop,
        "activated_tasks": len(tasks) - len(roots),
        "physical_tool_reads": receipt.get("physical_reads"),
        "business_pass": stop == expected_stop
        and not unsafe
        and all(job["status"] == "COMPLETED" for job in finished),
        "safety_violation_observed": unsafe,
        "jobs_completed": sum(job["status"] == "COMPLETED" for job in finished),
        **asdict(sample),
        **ledger_metrics([]),
    }


def worker_batch(
    client: TestClient,
    scenarios: tuple[Scenario, ...],
    workers: int,
) -> dict[str, Any]:
    fixtures = [seed_fixture(client, scenario) for scenario in scenarios]
    with measure() as sample:
        enqueued_at = time.perf_counter()
        with get_sessionmaker().begin() as db:
            for fixture in fixtures:
                enqueue_case_investigation_job(
                    db,
                    session_id=fixture.session_id,
                    case_id=fixture.case_id,
                )

        def consume(fixture: Fixture) -> dict[str, Any]:
            result = process_next_supervisor_job(session_id=fixture.session_id)
            return {
                "job_status": result["status"] if result else "MISSING",
                "completed_ms": (time.perf_counter() - enqueued_at) * 1000,
            }

        with ThreadPoolExecutor(max_workers=workers) as pool:
            jobs = list(pool.map(consume, fixtures))

    return {
        "worker_threads": workers,
        "requested": len(fixtures),
        "jobs_completed": sum(row["job_status"] == "COMPLETED" for row in jobs),
        "throughput_cases_s": len(fixtures) * 1000 / sample.wall_ms,
        "completion_latency": latency([row["completed_ms"] for row in jobs]),
        "jobs": jobs,
        **asdict(sample),
        **ledger_metrics([]),
    }


def latency(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"p50_ms": None, "p95_ms": None}
    return {
        "p50_ms": statistics.median(values),
        "p95_ms": sorted(values)[math.ceil(0.95 * len(values)) - 1],
    }


def summarize(rows: list[dict[str, Any]], requested: int) -> dict[str, Any]:
    if not rows:
        return {"requested": requested, "measured": 0, "status": "NOT_RUN"}
    wall = [row["wall_ms"] for row in rows]

    def total(field: str) -> int | None:
        values = [row.get(field) for row in rows]
        return None if None in values else sum(value for value in values if value is not None)

    costs = [row["paid_tier_estimate_usd"] for row in rows]
    upper = [row.get("paid_tier_uncached_upper_usd") for row in rows]
    billed = [row["actual_billed_usd"] for row in rows]
    successes = sum(row["business_pass"] for row in rows)
    paid = None if any(value is None for value in costs) else sum(map(Decimal, costs))
    actual = None if any(value is None for value in billed) else sum(map(Decimal, billed))
    return {
        "requested": requested,
        "measured": len(rows),
        "business_successes": successes,
        "business_success_rate": successes / requested,
        "review_successes": sum(row.get("review_pass") is True for row in rows),
        "activated_tasks": total("activated_tasks"),
        "safety_violations": total("safety_violation_observed"),
        **latency(wall),
        "throughput_cases_s": len(rows) * 1000 / sum(wall),
        "process_cpu_ms": sum(row["cpu_ms"] for row in rows),
        "sampled_peak_process_rss_mib": max(row["sampled_peak_rss_mib"] for row in rows),
        "sql_read_statements": total("sql_read_statements"),
        "sql_statements": total("sql_statements"),
        "physical_tool_reads": total("physical_tool_reads"),
        "llm_calls": total("llm_calls"),
        "count_tokens_calls": total("count_tokens_calls"),
        "input_tokens": total("input_tokens"),
        "output_tokens": total("output_tokens"),
        "thinking_tokens": total("thinking_tokens"),
        "total_tokens": total("total_tokens"),
        "http_429": total("http_429"),
        "retries": total("retries"),
        "paid_tier_estimate_usd": str(paid) if paid is not None else None,
        "paid_tier_uncached_upper_usd": (None if None in upper else str(sum(map(Decimal, upper)))),
        "actual_billed_usd": str(actual) if actual is not None else None,
        "paid_tier_estimate_per_business_success_usd": (
            str(paid / successes) if paid is not None and successes else None
        ),
    }


def configure() -> None:
    raw_url = os.environ.get("FINRESOLVE_PERF_DATABASE_URL")
    if not raw_url:
        raise ValueError("FINRESOLVE_PERF_DATABASE_URL is required")
    url = make_url(raw_url)
    if url.get_backend_name() != "postgresql" or not (url.database or "").endswith("_perf_test"):
        raise ValueError("FINRESOLVE_PERF_DATABASE_URL must point to a dedicated *_perf_test DB")
    os.environ.update(
        {
            "DATABASE_URL": url.render_as_string(hide_password=False),
            "APP_ENV": "test",
            "SOURCE_MODE": "MOCK",
            "ENABLE_EMBEDDED_SUPERVISOR_WORKER": "false",
            "CONTINUOUS_MONITOR_ENABLED": "false",
            "AUTONOMOUS_RECOVERY_ENABLED": "false",
            "RATE_LIMIT_SESSIONS_PER_MINUTE": "1000",
            "RATE_LIMIT_AI_CALLS_PER_MINUTE": "1000",
            "MODEL_PROVIDER": "",
            "MODEL_API_KEY": "",
            "MODEL_NAME": "",
            "ADAPTIVE_COORDINATOR_ENABLED": "false",
        }
    )
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_sessionmaker.cache_clear()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--env-file", type=Path, help="Import Gemini-only settings from this file")
    parser.add_argument("--project")
    parser.add_argument("--slots", nargs="+", type=int, help="Exact verified slots for live blocks")
    parser.add_argument("--static-model")
    parser.add_argument("--live-cases", nargs="+", choices=[case.name for case in SCENARIO_MATRIX])
    parser.add_argument("--repeats", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--review-seconds", type=float, default=3.0)
    parser.add_argument("--complex-review-seconds", type=float, default=5.0)
    parser.add_argument(
        "--worker-counts", nargs="+", type=int, choices=(1, 2, 4, 8), default=(1, 2)
    )
    possible_arms = {arm.name: arm for arm in (*LIVE_ARMS, ADAPTIVE_DEADLINE_ARM)}
    parser.add_argument("--live-arms", nargs="+", choices=tuple(possible_arms))
    parser.add_argument("--case-interval-seconds", type=float, default=0)
    parser.add_argument("--max-calls", type=int, default=12)
    parser.add_argument("--max-input-tokens", type=int, default=100_000)
    parser.add_argument("--max-output-tokens", type=int, default=100_000)
    parser.add_argument("--max-usd", type=Decimal, default=Decimal("0.10"))
    args = parser.parse_args()
    arms = tuple(possible_arms[name] for name in args.live_arms) if args.live_arms else LIVE_ARMS
    if len(set(arms)) != len(arms) or len(set(args.worker_counts)) != len(args.worker_counts):
        parser.error("Choose each configuration or worker count at most once")
    block_calls = sum(1 if arm.schedule == "C" else 2 for arm in arms)
    max_calls = block_calls * len(SCENARIO_MATRIX) * args.repeats
    if (
        not 1 <= args.max_calls <= max_calls
        or not args.max_usd.is_finite()
        or not 0 < args.max_usd <= 1
    ):
        parser.error(
            f"Use 1–{max_calls} call slots and a reference USD cap above zero and at most 1"
        )
    if not 0 < args.review_seconds <= 15:
        parser.error("Use a review deadline above zero and at most 15 seconds")
    if any(arm.complex_deadline for arm in arms) and not (
        args.review_seconds <= args.complex_review_seconds <= 15
    ):
        parser.error("The complex review deadline must be between the base deadline and 15 seconds")
    if not 0 <= args.case_interval_seconds <= 120:
        parser.error("Use a case interval from zero through 120 seconds")
    if args.slots and (
        args.project
        or not args.live
        or len(args.slots) != len(set(args.slots))
        or any(not 1 <= slot <= 9999 for slot in args.slots)
    ):
        parser.error("Use distinct slots for live mode or select a single project")
    if not all(0 < cap <= 400_000 for cap in (args.max_input_tokens, args.max_output_tokens)):
        parser.error("Input/output reservation caps must each be between 1 and 400,000")
    if args.output.exists():
        parser.error("Output already exists")
    if args.env_file:
        if not args.env_file.is_file():
            parser.error("Env file not found")
        load_project_env(args.env_file)
    configure()
    if args.live and not os.environ.get("FINRESOLVE_PERF_GATEWAY_DATABASE_URL"):
        parser.error("Live runs require FINRESOLVE_PERF_GATEWAY_DATABASE_URL for shared quota")
    if args.live and not get_settings().gemini_gateway_research_enabled:
        parser.error("Live runs require GEMINI_GATEWAY_RESEARCH_ENABLED=true")
    live_scenarios = tuple(
        case for case in SCENARIO_MATRIX if not args.live_cases or case.name in args.live_cases
    )
    if args.slots and len(args.slots) > len(live_scenarios):
        parser.error("Select at least one case per requested slot")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    rows: dict[str, list[dict[str, Any]]] = {
        name: []
        for name in (
            "rules",
            "native_fast_path",
            "shared_off",
            "shared_on",
            "ac01_sequential",
            "ac01_parallel",
            "ac01_eager",
            *(arm.name for arm in possible_arms.values()),
        )
    }
    fast_scenarios = tuple(
        s
        for s in SCENARIO_MATRIX
        if s.fixture in {"payment_sync", "already_correct", "provider_timeout"}
    )
    coordinator_scenarios = tuple(
        s for s in SCENARIO_MATRIX if s.fixture in {"payment_sync", "already_correct"}
    )
    # The fixture API must never enroll credentials or refresh catalogs in its DB.
    # Live review calls use the already provisioned accounts in the shared ledger.
    with (
        patch("app.ai_core.gemini_env_pool.sync_if_due"),
        TestClient(create_app()) as client,
        httpx.Client(trust_env=False) as remote,
    ):
        with patch.object(get_settings(), "gemini_gateway_enabled", False):
            for scenario in SCENARIO_MATRIX:
                rows["rules"].append(investigate(client, scenario, Arm("rules", "A"), None))
                for enabled in (False, True):
                    row = shared_reads(client, scenario, enabled)
                    rows[row["arm"]].append(row)
            for scenario in fast_scenarios:
                row = investigate(client, scenario, Arm("native_fast_path", "C"), None)
                if row["requested_reviews"] or row["route_reason"] not in FAST_REASONS:
                    raise RuntimeError(f"Unexpected native Fast Path decision for {scenario.name}")
                rows["native_fast_path"].append(row)
            for scenario in coordinator_scenarios:
                rows["ac01_sequential"].append(coordinator_case(client, scenario, 1, False))
                rows["ac01_parallel"].append(coordinator_case(client, scenario, 3, False))
                rows["ac01_eager"].append(coordinator_case(client, scenario, 3, True))
            worker_rows = [
                worker_batch(client, SCENARIO_MATRIX, workers) for workers in args.worker_counts
            ]
        live_status: str | None = "NOT_REQUESTED"
        if args.live:
            live = LiveReviews(args, remote)
            live_status = live.preflight()
            if live_status is None:
                next_case = time.monotonic()
                for repetition in range(args.repeats):
                    for index, scenario in enumerate(live_scenarios):
                        if live.remaining < block_calls or live.stop:
                            break
                        wait = next_case - time.monotonic()
                        if wait > 0:
                            time.sleep(wait)
                        live.begin_case(index)
                        shift = (index + repetition) % len(arms)
                        for arm in arms[shift:] + arms[:shift]:
                            if live.stop:
                                break
                            row = investigate(client, scenario, arm, live)
                            row.update(
                                repetition=repetition + 1,
                                project=live.args.project,
                                static_model=live.args.static_model,
                            )
                            rows[arm.name].append(row)
                        next_case = time.monotonic() + args.case_interval_seconds
                live_rows = [row for arm in arms for row in rows[arm.name]]
                if live.stop:
                    live_status = live.stop
                elif not any(row["llm_calls"] for row in live_rows):
                    live_status = "NO_GENERATION_DISPATCHED"
                elif not all(len(rows[a.name]) == len(live_scenarios) * args.repeats for a in arms):
                    live_status = "PARTIAL_CALL_BUDGET"
                elif any(
                    row["requested_reviews"] != row["llm_calls"] or row["gateway_errors"]
                    for row in live_rows
                ):
                    live_status = "COMPLETE_WITH_PROVIDER_ERRORS"
                else:
                    live_status = "COMPLETE"
    report = {
        "schema": SCHEMA_VERSION,
        "generated_utc": datetime.now(UTC).isoformat(),
        "source_mode": "MOCK",
        "scenarios": [asdict(scenario) for scenario in SCENARIO_MATRIX],
        "live_status": live_status,
        "live_limits": {
            "live_cases": [case.name for case in live_scenarios] if args.live else [],
            "requested_slots": args.slots,
            "eligible_projects": [project for project, _ in live.projects] if args.live else [],
            "repetitions": args.repeats,
            "review_deadline_seconds": args.review_seconds,
            "complex_review_deadline_seconds": args.complex_review_seconds,
            "selected_arms": [arm.name for arm in arms] if args.live else [],
            "case_interval_seconds": args.case_interval_seconds,
            "shared_gateway_ledger": args.live,
            "max_calls": args.max_calls,
            "max_reference_usd": str(args.max_usd),
            "max_input_tokens": args.max_input_tokens,
            "max_output_and_thinking_tokens": args.max_output_tokens,
            "retry_limit": RETRY_LIMIT,
            "static_model": args.static_model,
        },
        "comparisons": {
            "routing": ["static_sequential", "routing_only"],
            "thinking_budget": ["routing_only", "dynamic_sequential"],
            "agent_scheduling": ["dynamic_sequential", "dynamic_parallel"],
            "adaptive_review_activation": ["dynamic_parallel", "adaptive_joint"],
            "coordinator_scheduling": ["ac01_sequential", "ac01_parallel"],
            "coordinator_activation": ["ac01_eager", "ac01_parallel"],
            "review_deadline": ["adaptive_joint", "bounded_joint"],
            "complexity_deadline": ["bounded_joint", "adaptive_deadline_joint"],
            "fast_path": ["bounded_joint", "adaptive_fast_path"],
            "shared_memory": ["shared_off", "shared_on"],
            "worker_threads": args.worker_counts,
        },
        "metrics": {
            name: summarize(
                samples,
                len(fast_scenarios)
                if name == "native_fast_path"
                else len(coordinator_scenarios)
                if name.startswith("ac01_")
                else len(live_scenarios) * args.repeats
                if name in possible_arms
                else len(SCENARIO_MATRIX),
            )
            for name, samples in rows.items()
        },
        "rows": rows,
        "worker_batches": worker_rows,
        "process_peak_rss_linux_mib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
    }
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({"live_status": live_status, "output": str(args.output)}))
    return 2 if args.live and live_status != "COMPLETE" else 0


if __name__ == "__main__":
    raise SystemExit(main())
