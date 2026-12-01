"""G0 characterization of observed limits, separate from runtime safety acceptance."""

from __future__ import annotations

import json
import multiprocessing
import time
from dataclasses import replace
from datetime import UTC, datetime

import httpx
import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy import select

from app.ai_core.agents.budget import BudgetLimits, BudgetNode, DeadlineController
from app.ai_core.agents.registry import build_default_agent_registry
from app.ai_core.agents.runtime import ModelAgentPlannerAdapter
from app.ai_core.agents.schemas import ToolCallRequest
from app.ai_core.agents.scoped_tools import InMemoryEvidenceCache, ScopedAgentToolExecutor
from app.ai_core.gemini_types import GatewayError
from app.ai_core.model_adapter import LLMModelAdapter
from app.ai_core.telemetry import (
    BudgetExhaustedError,
    JobCancelledError,
    RuntimeExecutionContext,
    assert_execution_fencing_in_txn,
    get_execution_context,
    investigation_deadline_scope,
    reset_execution_context,
    set_execution_context,
)
from app.connectors.read_tools import ToolResult
from app.core.config import Settings
from app.db.session import get_sessionmaker
from app.models.gemini import GeminiAttempt
from app.models.supervisor import SupervisorActivity, SupervisorJob, SupervisorState
from app.supervisor.service import (
    _build_execution_context,
    ensure_supervisor_state,
    session_budget_context,
)


def gemini_fixture(content='{"action_kind":"STOP"}', *, usage=None, finish="STOP"):
    body = {"candidates": [{"content": {"parts": [{"text": content}]}, "finishReason": finish}]}
    if usage is not None:
        body["usageMetadata"] = usage
    return httpx.Response(200, json=body)


def adapter_for(client, *, retries=0, fallback=""):
    return LLMModelAdapter(
        Settings(
            model_provider="gemini",
            model_name="gemini-3.6-flash",
            model_fallback_name=fallback,
            model_api_key=SecretStr("g0-synthetic-fixture-key"),
            model_max_retries=retries,
            model_timeout_seconds=5,
        ),
        http_client=client,
    )


def test_nested_finance_preserves_job_fence_and_settles_cancelled_response(active_session):
    sid = active_session["id"]
    job_id = "G0-SYNTHETIC-JOB"
    claim = "g0-fixture-claim"
    maker = get_sessionmaker()
    with maker() as db:
        ensure_supervisor_state(db, sid)
        db.add(
            SupervisorJob(
                id=job_id,
                session_id=sid,
                world_epoch=1,
                job_type="INVESTIGATE_CASE",
                dedupe_key=job_id,
                status="RUNNING",
                claim_token=claim,
            )
        )
        db.commit()
    parent = _build_execution_context(
        job_id=job_id,
        session_id=sid,
        claim_token=claim,
        world_epoch=1,
        worker_id="g0-fixture",
        worker_mode="LOCAL",
        challenge_id=None,
        case_id=None,
    )
    parent.check_guard("g0_before")
    calls, parent_reservations, parent_settlements = [], [], []
    reserve = parent.before_llm_call
    settle = parent.record_llm_outcome

    def reserve_spy(descriptor):
        parent_reservations.append(descriptor)
        reserve(descriptor)

    def settle_spy(record):
        parent_settlements.append(record)
        settle(record)

    parent = replace(parent, before_llm_call=reserve_spy, record_llm_outcome=settle_spy)

    def handler(request):
        calls.append(request.method)
        context = get_execution_context()
        assert context is not None
        assert (context.job_id, context.claim_token, context.world_epoch) == (job_id, claim, 1)
        with maker() as db:
            db.get(SupervisorJob, job_id).cancel_requested_at = datetime.now(UTC)
            db.commit()
        return gemini_fixture(
            usage={
                "promptTokenCount": 30,
                "cachedContentTokenCount": 0,
                "candidatesTokenCount": 7,
                "thoughtsTokenCount": 0,
                "totalTokenCount": 37,
            }
        )

    registry = build_default_agent_registry()
    state = registry.create_isolated_state(
        "finance_agent",
        session_id=sid,
        merchant_id="fixture",
        world_epoch=1,
        assigned_objective="offline nesting probe",
    )
    budget = BudgetNode(scope_name="g0", limits=BudgetLimits())
    token = set_execution_context(parent)
    try:
        with (
            httpx.Client(transport=httpx.MockTransport(handler)) as http,
            pytest.raises(JobCancelledError),
        ):
            ModelAgentPlannerAdapter(adapter_for(http)).decide_next_step(
                system_prompt="fixture policy",
                user_message="fixture question",
                state=state,
                definition=registry.resolve("finance_agent"),
                budget=budget,
                deadline=DeadlineController(max_wall_time_seconds=5),
            )
        assert get_execution_context() is parent
        with pytest.raises(JobCancelledError):
            parent.check_guard("g0_after")
        with maker() as db, pytest.raises(JobCancelledError):
            assert_execution_fencing_in_txn(db, session_id=sid)
    finally:
        reset_execution_context(token)

    assert calls == ["POST"]
    assert parent_reservations == parent_settlements == []
    with maker() as db:
        accounting = db.get(SupervisorState, sid)
        attempt = db.scalar(select(GeminiAttempt).where(GeminiAttempt.budget_session_id == sid))
        assert accounting.llm_attempts_count == accounting.llm_dispatched_count == 1
        assert accounting.llm_reserved_calls == 0 and accounting.llm_tokens_used == 37
        assert attempt.job_id == job_id and attempt.total_tokens == 37
        activity = db.scalars(
            select(SupervisorActivity).where(SupervisorActivity.job_id == job_id)
        ).all()
        assert {row.kind for row in activity} >= {"LLM_CALL_STARTED", "LLM_CALL_SUCCEEDED"}
        assert all(row.metadata_json["attempt_id"] == attempt.id for row in activity)


def _run_budget_process(sid, use_pg, barrier, denied, results, job_id=None):
    node = BudgetNode(scope_name="same-logical-incident", limits=BudgetLimits(max_llm_requests=1))
    calls = []

    def handler(request):
        calls.append(request.method)
        if use_pg and not denied.wait(15):
            raise AssertionError("second process never reached concurrent denial")
        return gemini_fixture(
            usage={"promptTokenCount": 40, "candidatesTokenCount": 10, "totalTokenCount": 50}
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        adapter = adapter_for(http)
        barrier.wait(15)
        if use_pg:
            try:
                if job_id is None:
                    with session_budget_context(sid, subject="synthetic-case"):
                        adapter.generate_structured_json("fixture", "fixture")
                else:
                    context = _build_execution_context(
                        job_id=job_id,
                        session_id=sid,
                        claim_token="synthetic-claim",
                        world_epoch=1,
                        worker_id="offline-test",
                        worker_mode="LOCAL",
                        challenge_id=None,
                        case_id="synthetic-case",
                    )
                    token = set_execution_context(context)
                    try:
                        adapter.generate_structured_json("fixture", "fixture")
                    finally:
                        reset_execution_context(token)
            except BudgetExhaustedError:
                denied.set()
                results.put(("denied", len(calls)))
                return
        else:
            reservation = node.reserve_provider_invocation(
                estimated_input_tokens=40, estimated_output_tokens=10
            )
            adapter.generate_structured_json("fixture", "fixture")
            node.release_reservation(reservation)
        results.put(("admitted", len(calls)))


@pytest.mark.parametrize("use_pg", [True, False])
def test_g0_cross_process_last_cap(active_session, use_pg):
    sid = active_session["id"]
    with get_sessionmaker()() as db:
        if db.get_bind().dialect.name != "postgresql":
            pytest.skip("needs isolated PostgreSQL")
        row = ensure_supervisor_state(db, sid)
        row.llm_budget_calls = 1
        job_id = "G1-FIXTURE-RACE"
        db.add(
            SupervisorJob(
                id=job_id,
                session_id=sid,
                world_epoch=1,
                job_type="CASE_INVESTIGATION",
                dedupe_key="g1-worker-direct-race",
                status="RUNNING",
                claim_token="synthetic-claim",
            )
        )
        db.commit()
    mp = multiprocessing.get_context("spawn")
    barrier, denied, results = mp.Barrier(2), mp.Event(), mp.Queue()
    children = [
        mp.Process(
            target=_run_budget_process,
            args=(sid, use_pg, barrier, denied, results, job_id if worker and use_pg else None),
        )
        for worker in (False, True)
    ]
    for child in children:
        child.start()
    try:
        observed = sorted(results.get(timeout=30) for _ in children)
        for child in children:
            child.join(10)
            assert child.exitcode == 0
    finally:
        for child in children:
            if child.is_alive():
                child.terminate()
                child.join(10)
    expected = [("admitted", 1), ("denied", 0)] if use_pg else [("admitted", 1)] * 2
    assert observed == expected
    with get_sessionmaker()() as db:
        row = db.get(SupervisorState, sid)
        assert row.llm_attempts_count == int(use_pg) and row.llm_reserved_calls == 0
        if use_pg:
            attempt = db.scalar(select(GeminiAttempt).where(GeminiAttempt.budget_session_id == sid))
            assert attempt.budget_subject == "synthetic-case"
    print(f"PG authority={use_pg}, separate direct and worker process results={observed}")


@pytest.mark.parametrize("case", ["full", "missing", "truncated", "invalid", "timeout"])
def test_gemini_usage_from_wire_to_accounting(case):
    records, descriptors, payloads = [], [], []
    known_usage = {
        "promptTokenCount": 110,
        "candidatesTokenCount": 40,
        "thoughtsTokenCount": 30,
        "cachedContentTokenCount": 20,
        "totalTokenCount": 180,
    }

    def handler(request):
        payloads.append(json.loads(request.content)["generationConfig"])
        if case == "timeout":
            raise httpx.ReadTimeout("fixture", request=request)
        return gemini_fixture(
            content="not-json" if case == "invalid" else '{"action_kind":"STOP"}',
            usage=None if case == "missing" else known_usage,
            finish="MAX_TOKENS" if case == "truncated" else "STOP",
        )

    context = RuntimeExecutionContext(
        job_id="",
        session_id="g0-fixture",
        claim_token="",
        world_epoch=1,
        check_guard=lambda _: None,
        before_llm_call=descriptors.append,
        record_llm_outcome=records.append,
        emit_activity=lambda *_: None,
    )
    token = set_execution_context(context)
    try:
        with httpx.Client(transport=httpx.MockTransport(handler)) as http:
            adapter = adapter_for(http)
            if case in {"full", "missing"}:
                result = adapter.generate_structured_json("fixture", "fixture")
                assert result.total_tokens == (180 if case == "full" else 0)
            else:
                with pytest.raises((ValueError, GatewayError)):
                    adapter.generate_structured_json("fixture", "fixture")
    finally:
        reset_execution_context(token)

    assert len(records) == len(descriptors) == len(payloads) == 1
    record = records[0]
    assert payloads[0]["maxOutputTokens"] == descriptors[0].output_token_limit == 1536
    assert payloads[0]["thinkingConfig"] == {"thinkingLevel": "LOW"}
    assert descriptors[0].thinking_token_allowance == 256
    if case in {"full", "invalid", "truncated"}:
        assert (record.prompt_tokens, record.completion_tokens, record.total_tokens) == (
            110,
            40,
            180,
        )
        assert record.thinking_tokens == 30
        assert record.usage is not None and record.usage.cached == 20
    if case == "invalid":
        assert not record.succeeded and record.structured_result == "JSON_INVALID"
    if case in {"missing", "timeout"}:
        assert record.tokens_unknown and record.total_tokens is None
    print(
        f"GAP-06/07 {case}: HTTPs=1, provider_success={record.succeeded}, "
        f"thinking={record.thinking_tokens}, total={record.total_tokens}, "
        f"unknown={record.tokens_unknown}, estimator_thinking=256, wire_thinking=low"
    )


def test_pricebook_refuses_exact_reference_with_missing_components():
    from app.ai_core.agents.pricing import DEFAULT_PRICING_REGISTRY

    result = DEFAULT_PRICING_REGISTRY.calculate_cost(
        provider="gemini",
        model_name="gemini-3.6-flash",
        prompt_tokens=110,
        completion_tokens=40,
        thinking_tokens=None,
    )
    assert result.completeness == "PARTIAL" and result.actual_billed_cost_usd is None
    assert result.calculated_cost_usd is None


def test_g0_earliest_deadline_and_denied_dispatch():
    counts = {"http": 0}

    def handler(request):
        counts["http"] += 1
        assert request.extensions["timeout"]["read"] <= 1
        return gemini_fixture()

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        adapter = adapter_for(http)
        with investigation_deadline_scope(time.monotonic() - 1), pytest.raises(TimeoutError):
            adapter.generate_structured_json(
                "fixture", "fixture", deadline_monotonic=time.monotonic() + 10
            )
        assert counts["http"] == 0
        with investigation_deadline_scope(time.monotonic() + 1):
            adapter.generate_structured_json(
                "fixture", "fixture", deadline_monotonic=time.monotonic() + 10
            )
        assert counts["http"] == 1


def test_g0_cache_is_run_local_and_flat_batch_stays_sequential():
    calls = []

    class Backend:
        def execute(self, tool_name, args, *, simulate_timeout=False):
            calls.append((tool_name, args["order_id"]))
            return ToolResult(
                tool_name=tool_name,
                status="OK",
                source="SIMULATOR",
                source_ref="fixture",
                observed_at=datetime.now(UTC),
                data={"order": {"id": args["order_id"]}},
            )

    cache = InMemoryEvidenceCache()
    registry = build_default_agent_registry()
    req = ToolCallRequest(tool_name="get_order", args={"order_id": "ORD-FIXTURE"})
    for role in ("finance_agent", "operations_agent"):
        state = registry.create_isolated_state(
            role,
            session_id="s",
            merchant_id="m",
            world_epoch=1,
            incident_id="same-incident",
            assigned_objective="read fixture",
        )
        tools = ScopedAgentToolExecutor(
            definition=registry.resolve(role),
            state=state,
            tool_backend=Backend(),
            budget=BudgetNode(scope_name="fixture", limits=BudgetLimits()),
            deadline=DeadlineController(max_wall_time_seconds=5),
            evidence_cache=cache,
        )
        results = tools.execute_batch(
            [req, req, req.model_copy(update={"args": {"order_id": "ORD-2"}})]
        )
        assert [item.status for item in results] == ["OK", "CACHED", "OK"]
    assert calls == [("get_order", "ORD-FIXTURE"), ("get_order", "ORD-2")] * 2
    with pytest.raises(ValidationError):
        ToolCallRequest.model_validate({"tool_name": "get_order", "depends_on": ["payment"]})
    print("GAP-03/04/09: 4 ordered reads for 2 roles, run-local hits, scope attrs optional")


def test_g0_shared_zalopay_stays_non_authoritative_across_b1_lookup_variants():
    from app.connectors.commerce import CommerceReadConnector
    from app.connectors.read_tools import ReadToolRegistry

    row = {
        "payment_id": "PAY-FIXTURE",
        "order_id": "ORD-FIXTURE",
        "provider_ref": "TEST-FIXTURE-REF",
        "provider": "ZALOPAY_SANDBOX",
        "provider_environment": "ZALOPAY_SANDBOX",
        "credential_scope": "SHARED_SANDBOX",
        "status": "SUCCEEDED",
        "verification_method": "SHARED_PROVIDER_API",
        "observation_source": "ZALOPAY_SHARED_QUERY",
        "demo_query_verified": True,
        "authority_verified": False,
        "signature_verified": False,
    }

    def handler(request):
        if request.url.path.endswith("/PAY-FIXTURE"):
            return httpx.Response(200, json=row)
        assert request.url.path.endswith("/payments")
        return httpx.Response(200, json=[row])

    connector = CommerceReadConnector(
        base_url="http://commerce-mock.local:8100",
        service_key="fixture",
        merchant_id="m",
        commerce_session_id="s",
        world_epoch=1,
        transport=httpx.MockTransport(handler),
    )
    with get_sessionmaker()() as db:
        registry = ReadToolRegistry(
            db, "s", source_system="COMMERCE_HTTP", commerce_connector=connector
        )
        for args in ({"payment_id": "PAY-FIXTURE"}, {"provider_ref": row["provider_ref"]}):
            result = registry.execute("get_payment_record", args)
            assert result.status == "OK"
            assert result.data["payment"]["authoritative_success"] is False
        different = registry.execute(
            "get_payment_record", {"payment_id": "PAY-FIXTURE", "provider_ref": "different"}
        )
        assert different.status == "NOT_FOUND" and different.data["provider_ref_mismatch"]
        candidates = registry.execute("find_payment_candidates", {"order_id": row["order_id"]})
        assert candidates.status == "OK"
        assert candidates.data["candidates"][0]["authoritative_success"] is False


def test_session_model_fallback_settles_each_physical_attempt(active_session):
    sid = active_session["id"]
    seen = []

    def handler(request):
        seen.append(request.url.path)
        if len(seen) == 1:
            return httpx.Response(503, json={"error": "synthetic transient"})
        return gemini_fixture(
            usage={
                "promptTokenCount": 40,
                "cachedContentTokenCount": 0,
                "candidatesTokenCount": 10,
                "thoughtsTokenCount": 0,
                "totalTokenCount": 50,
            }
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as http, session_budget_context(sid):
        result = adapter_for(http, fallback="gemini-fixture-fallback").generate_structured_json(
            "fixture", "fixture"
        )
    assert [path.rsplit("/", 1)[-1] for path in seen] == [
        "gemini-3.6-flash:generateContent",
        "gemini-fixture-fallback:generateContent",
    ]
    assert result.total_tokens == 50
    with get_sessionmaker()() as db:
        row = db.get(SupervisorState, sid)
        assert row.llm_dispatched_count == row.llm_attempts_count == 2
        assert row.llm_reserved_calls == row.llm_reserved_tokens == 0
        attempts = db.scalars(
            select(GeminiAttempt).where(GeminiAttempt.budget_session_id == sid)
        ).all()
        assert len(attempts) == 2 and len({row.logical_turn_id for row in attempts}) == 1
        unknown = next(attempt for attempt in attempts if attempt.status == "UNKNOWN")
        assert row.llm_tokens_used == 50 + unknown.accounted_input + unknown.accounted_output
        assert row.llm_fallback_count == 0  # No deterministic fallback.


@pytest.mark.parametrize("cancel_at", [None, "read", "model"])
def test_g2_b1_reads_keep_g1_job_claim_and_attempt_receipts(active_session, monkeypatch, cancel_at):
    from app.connectors.read_tools import ReadToolRegistry
    from app.core.config import get_settings
    from app.models import Case, SharedReadAttempt, SimOrder

    sid = active_session["id"]
    cid, oid, job_id = "G2-H-COMBINED", "ORD-G2-H", "G2-H-JOB"
    maker = get_sessionmaker()
    if maker.kw["bind"].dialect.name != "postgresql":
        pytest.skip("Requires PostgreSQL shared admission")
    with maker() as db, db.begin():
        ensure_supervisor_state(db, sid)
        db.add(Case(id=cid, session_id=sid, goal="Offline combined gate"))
        db.add(
            SimOrder(
                id=oid,
                session_id=sid,
                customer_name="Fixture",
                customer_phone="0",
                amount=1000,
                grand_total=1000,
            )
        )
        db.add(
            SupervisorJob(
                id=job_id,
                session_id=sid,
                world_epoch=1,
                job_type="INVESTIGATE_CASE",
                dedupe_key=job_id,
                status="RUNNING",
                claim_token="synthetic-claim",
            )
        )
    settings = get_settings()
    monkeypatch.setattr(settings, "agent_specialist_b1_enabled", True)
    monkeypatch.setattr(settings, "agent_shared_reads_enabled", True)
    parent = _build_execution_context(
        job_id=job_id,
        session_id=sid,
        claim_token="synthetic-claim",
        world_epoch=1,
        worker_id="offline-g2-fixture",
        worker_mode="LOCAL",
        challenge_id=None,
        case_id=cid,
    )

    def cancel():
        with maker() as db, db.begin():
            row = db.get(SupervisorJob, job_id)
            assert row is not None
            row.cancel_requested_at = datetime.now(UTC)

    wire_calls = []
    usage = {
        "promptTokenCount": 30,
        "cachedContentTokenCount": 5,
        "candidatesTokenCount": 7,
        "thoughtsTokenCount": 2,
        "totalTokenCount": 39,
    }

    def handler(request):
        assert request.method == "POST"
        ctx = get_execution_context()
        assert ctx is not None and ctx.job_id == job_id
        wire_calls.append(request.method)
        if len(wire_calls) == 1:
            plan = {
                "action_kind": "PARALLEL_READ_TOOLS",
                "read_tasks": [
                    {"task_id": "ord", "tool_name": "get_order", "args": {"order_id": oid}},
                    {
                        "task_id": "pay",
                        "tool_name": "find_payment_candidates",
                        "args": {"order_id": oid},
                    },
                ],
            }
        else:
            plan = {"action_kind": "STOP"}
            if cancel_at == "model":
                cancel()
        return gemini_fixture(json.dumps(plan), usage=usage)

    if cancel_at == "read":
        real_execute = ReadToolRegistry.execute

        def cancelling_read(backend, tool, args, **kwargs):
            response = real_execute(backend, tool, args, **kwargs)
            if tool == "get_order":
                cancel()
            return response

        monkeypatch.setattr(ReadToolRegistry, "execute", cancelling_read)

    backend = build_default_agent_registry()
    state = backend.create_isolated_state(
        "finance_agent",
        session_id=sid,
        merchant_id="MERCHANT_MOCK_01",
        world_epoch=1,
        case_id=cid,
        assigned_objective="Assess the simulator's payment evidence",
    )
    token = set_execution_context(parent)
    try:
        with maker() as db, httpx.Client(transport=httpx.MockTransport(handler)) as http:
            runtime = backend.create_runtime(
                "finance_agent",
                planner=ModelAgentPlannerAdapter(adapter_for(http)),
                tool_backend=ReadToolRegistry(db, sid, case_id=cid),
                allow_experimental=True,
            )
            result = runtime.run(state)
    finally:
        reset_execution_context(token)

    assert result.outcome.value == ("INCOMPLETE" if cancel_at is None else "CANCELLED")
    expected_attempts = 1 if cancel_at == "read" else 2
    assert len(wire_calls) == expected_attempts
    if cancel_at == "read":
        # Scheduler cancellation fences the result immediately. The physical
        # reader retains its permit and settles the audit after the controller returns.
        deadline = time.monotonic() + 5
        while True:
            with maker() as db:
                settled = db.scalar(
                    select(SharedReadAttempt.id)
                    .where(SharedReadAttempt.session_id == sid, SharedReadAttempt.state == "LATE")
                    .limit(1)
                )
            if settled is not None or time.monotonic() >= deadline:
                break
            time.sleep(0.02)
    with maker() as db:
        attempts = db.scalars(
            select(GeminiAttempt).where(GeminiAttempt.budget_session_id == sid)
        ).all()
        reads = db.scalars(
            select(SharedReadAttempt).where(SharedReadAttempt.session_id == sid)
        ).all()
        assert len(attempts) == expected_attempts
        assert all(row.job_id == job_id and row.total_tokens == 39 for row in attempts)
        assert all(row.cached_tokens == 5 and row.thinking_tokens == 2 for row in attempts)
        accounting = db.get(SupervisorState, sid)
        assert accounting.llm_reserved_calls == 0
        assert accounting.llm_tokens_used == 39 * expected_attempts
        if cancel_at == "read":
            assert any(row.state == "LATE" for row in reads)
            assert state.authoritative_observations == []
        else:
            assert len(reads) == 2 and all(row.state == "COMPLETE" for row in reads)
