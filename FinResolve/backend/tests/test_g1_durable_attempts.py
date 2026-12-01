"""Durable lifecycle assertions against PostgreSQL using injected transport only."""

import multiprocessing
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.sql import text

from app.ai_core.gemini_gateway import GeminiGateway
from app.ai_core.gemini_provider import generation_payload
from app.ai_core.gemini_store import LEGACY_PROJECT, GeminiStore
from app.ai_core.gemini_types import GatewayError, Route, Usage
from app.ai_core.telemetry import (
    BudgetExhaustedError,
    JobCancelledError,
    JobSupersededError,
    ModelTaskBudget,
    get_execution_context,
    reset_execution_context,
    set_execution_context,
)
from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.models.gemini import GeminiAttempt
from app.models.supervisor import SupervisorJob
from app.supervisor.service import (
    _build_execution_context,
    ensure_supervisor_state,
    session_budget_context,
)


@pytest.fixture
def store():
    with get_sessionmaker().begin() as db:
        db.execute(text("TRUNCATE gemini_attempts"))
    yield GeminiStore(get_settings())
    with get_sessionmaker().begin() as db:
        db.execute(text("TRUNCATE gemini_attempts"))


def _route():
    return Route("legacy", LEGACY_PROJECT, "gemini-3.6-flash", False, None, None, None)


def _crash_at_dispatch_boundary(intent, pipe):
    store = GeminiStore(get_settings())
    route = _route()
    attempt_id = store.reserve_legacy(route, 100, 200, "synthetic-crash")
    if intent:
        store.dispatch(route, attempt_id)
    pipe.send(attempt_id)
    pipe.close()
    os._exit(74)


def test_crash_recovery_preserves_only_intent_exposure(store):
    route = _route()
    ctx = multiprocessing.get_context("spawn")
    attempts = []
    for intent in (False, True):
        reader, writer = ctx.Pipe(duplex=False)
        process = ctx.Process(target=_crash_at_dispatch_boundary, args=(intent, writer))
        process.start()
        writer.close()
        try:
            assert reader.poll(15), "Child did not persist attempt before termination"
            attempts.append(reader.recv())
            process.join(10)
            assert process.exitcode == 74
        finally:
            if process.is_alive():
                process.terminate()
                process.join(10)
            reader.close()
    reserved, dispatched = attempts
    with get_sessionmaker().begin() as db:
        for attempt in (reserved, dispatched):
            db.get(GeminiAttempt, attempt).deadline = 1
    assert GeminiStore(store.settings).recover_expired(route) == (1, 1)
    assert GeminiStore(store.settings).recover_expired(route) == (0, 0)
    with get_sessionmaker()() as db:
        no_send = db.get(GeminiAttempt, reserved)
        unknown = db.get(GeminiAttempt, dispatched)
        assert no_send.status == "RELEASED_UNSENT" and no_send.started_at is None
        assert no_send.accounted_cost_usd == Decimal(0)
        assert unknown.status == "UNKNOWN" and unknown.started_at is not None
        assert unknown.error == "DISPATCH_UNKNOWN"
        assert unknown.accounted_cost_usd > 0 and unknown.paid_estimate_usd is None
        assert (unknown.accounted_input, unknown.accounted_output) == (100, 200)
    with pytest.raises(GatewayError, match="RESERVATION_EXPIRED"):
        store.dispatch(route, reserved)


def test_out_of_order_and_duplicate_receipts_match_only_their_attempt(store):
    route = _route()
    first = store.reserve_legacy(route, 100, 300, "synthetic-turn")
    second = store.reserve_legacy(route, 120, 300, "synthetic-turn")
    store.dispatch(route, first)
    store.dispatch(route, second)
    receipt = Usage(input=100, output=22, cached=0, thinking=3, total=125)
    store.finish(route, second, usage=receipt)
    store.finish(route, first, error=GatewayError("PROVIDER_TIMEOUT"))
    store.finish(route, second, usage=replace(receipt, input=900))
    with get_sessionmaker()() as db:
        done = db.get(GeminiAttempt, second)
        failed = db.get(GeminiAttempt, first)
        assert (done.status, done.input_tokens, done.accounted_output) == ("SUCCESS", 100, 25)
        assert (failed.status, failed.input_tokens, failed.accounted_output) == (
            "UNKNOWN",
            None,
            300,
        )
        assert done.logical_turn_id == failed.logical_turn_id == "synthetic-turn"
        assert done.price_snapshot
        assert done.outcome_metadata["coverage"] == "COMPLETE"
        assert done.outcome_metadata["conflicting_receipt"] is True


def test_timeout_keeps_exposure_and_durable_cap_blocks_next_transport(store):
    import time

    cfg = store.settings.model_copy(update={"gemini_budget_global_generations": 1})
    calls = []

    def lost(request):
        calls.append(request.method)
        raise httpx.ReadTimeout("synthetic lost response", request=request)

    payload = generation_payload("gemini-3.6-flash", "synthetic system", "synthetic user")
    with httpx.Client(transport=httpx.MockTransport(lost)) as client:
        gateway = GeminiGateway(cfg)
        with pytest.raises(GatewayError, match="PROVIDER_TIMEOUT"):
            gateway.run_legacy_once(
                client,
                "dummy",
                "gemini-3.6-flash",
                payload,
                deadline=time.monotonic() + 10,
                logical_turn_id="synthetic-1",
            )
        with pytest.raises(BudgetExhaustedError):
            GeminiGateway(cfg).run_legacy_once(
                client,
                "dummy",
                "gemini-3.6-flash",
                payload,
                deadline=time.monotonic() + 10,
                logical_turn_id="synthetic-2",
            )
    assert calls == ["POST"]
    with get_sessionmaker()() as db:
        row = db.scalar(select(GeminiAttempt))
        assert row.status == "UNKNOWN"
        assert row.accounted_input > 0 and row.accounted_output > 0
        assert row.accounted_cost_usd > 0 and row.paid_estimate_usd is None


@pytest.mark.parametrize(
    ("max_input", "max_output", "max_cost"),
    [(99, 300, 2.0), (1000, 199, 2.0), (1000, 300, 0.0)],
)
def test_task_cap_denial_rolls_back_exact_dimension(
    store, active_session, max_input, max_output, max_cost
):
    with session_budget_context(active_session["id"], subject="synthetic-case"):
        current = get_execution_context()
        token = set_execution_context(
            replace(
                current,
                task_budget=ModelTaskBudget(
                    "synthetic-task", 5, max_input, max_output, 10_000, max_cost
                ),
            )
        )
        try:
            with pytest.raises(BudgetExhaustedError, match="task budget"):
                store.reserve_legacy(_route(), 100, 200, "synthetic-turn")
        finally:
            reset_execution_context(token)
    with get_sessionmaker()() as db:
        assert db.scalar(select(GeminiAttempt)) is None


def test_failed_receipt_transaction_keeps_dispatch_uncertain(store, monkeypatch):
    from app.ai_core import gemini_budget

    route = _route()
    attempt = store.reserve_legacy(route, 100, 200, "synthetic-transaction")
    store.dispatch(route, attempt)
    settlement = gemini_budget.settle

    def rollback(*args, **kwargs):
        settlement(*args, **kwargs)
        raise OSError("synthetic process interruption before receipt commit")

    with monkeypatch.context() as patch:
        patch.setattr(gemini_budget, "settle", rollback)
        with pytest.raises(OSError):
            store.finish(route, attempt, usage=Usage(input=50, output=20, thinking=0, cached=0))
    with get_sessionmaker().begin() as db:
        row = db.get(GeminiAttempt, attempt)
        assert row.status == "DISPATCH_INTENT" and "coverage" not in row.outcome_metadata
        row.deadline = 1
    assert store.recover_expired(route) == (0, 1)
    with get_sessionmaker()() as db:
        row = db.get(GeminiAttempt, attempt)
        assert row.status == "UNKNOWN" and row.accounted_input == 100
        assert row.input_tokens is None and row.paid_estimate_usd is None


def test_cancel_before_intent_releases_reservation(store, active_session):
    import time

    calls = []
    payload = generation_payload("gemini-3.6-flash", "synthetic system", "synthetic user")

    def forbidden(request):
        calls.append(request)
        pytest.fail("cancelled call reached the transport")

    def cancelled(stage):
        assert stage == "gemini_generation_dispatch"
        raise JobCancelledError("synthetic pre-dispatch cancellation")

    with session_budget_context(active_session["id"]):
        context = get_execution_context()
        handle = set_execution_context(replace(context, check_guard=cancelled))
        try:
            with httpx.Client(transport=httpx.MockTransport(forbidden)) as client:
                with pytest.raises(JobCancelledError):
                    GeminiGateway(store.settings).run_legacy_once(
                        client,
                        "fixture",
                        "gemini-3.6-flash",
                        payload,
                        deadline=time.monotonic() + 5,
                        logical_turn_id="synthetic-cancel",
                    )
        finally:
            reset_execution_context(handle)
    assert calls == []
    with get_sessionmaker()() as db:
        row = db.scalar(select(GeminiAttempt))
        assert row.status == "RELEASED_UNSENT" and row.started_at is None
        assert row.accounted_input == row.accounted_output == row.accounted_cost_usd == 0


def test_dispatch_rejects_mismatched_attempt_route(store):
    route = _route()
    attempt = store.reserve_legacy(route, 100, 200, "synthetic-route")
    with pytest.raises(GatewayError, match="ATTEMPT_ROUTE_MISMATCH"):
        store.dispatch(replace(route, model="gemini-different"), attempt)
    with get_sessionmaker()() as db:
        assert db.get(GeminiAttempt, attempt).status == "RESERVED"


def test_receipt_after_recovery_refines_exposure_once(store):
    route = _route()
    attempt = store.reserve_legacy(route, 100, 200, "synthetic-late")
    store.dispatch(route, attempt)
    with get_sessionmaker().begin() as db:
        db.get(GeminiAttempt, attempt).deadline = 1
    assert store.recover_expired(route) == (0, 1)
    receipt = Usage(input=50, cached=0, output=10, thinking=2, total=62)
    store.finish(route, attempt, usage=receipt)
    store.finish(route, attempt, usage=receipt)
    with get_sessionmaker()() as db:
        row = db.get(GeminiAttempt, attempt)
        assert row.status == "SUCCESS"
        assert (row.accounted_input, row.accounted_output, row.total_tokens) == (50, 12, 62)


@pytest.mark.parametrize(("dispatch_delta", "expected"), [(0, "0.0003315"), (2, "0.0006630")])
def test_dispatch_pins_reference_across_new_year(store, dispatch_delta, expected):
    now = datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC).timestamp()
    timed = GeminiStore(store.settings, clock=lambda: now)
    route = _route()
    attempt = timed.reserve_legacy(route, 110, 70, "synthetic-clock")
    with get_sessionmaker()() as db:
        row = db.get(GeminiAttempt, attempt)
        assert row.price_snapshot is None and row.started_at is None
        assert row.accounted_cost_usd == Decimal("0.00069")
    now += dispatch_delta
    timed.dispatch(route, attempt)
    now += 10
    receipt = Usage(input=110, cached=20, output=40, thinking=30, total=180)
    for _ in range(2):
        timed.finish(route, attempt, usage=receipt)
    with get_sessionmaker()() as db:
        row = db.get(GeminiAttempt, attempt)
        assert row.paid_estimate_usd == Decimal(expected)
        assert row.outcome_metadata["reserved_cost_usd"] == "0.00069"


def test_world_reset_before_background_start_discards_queued_run(
    client, active_session, monkeypatch
):
    from app.api.v1 import cases
    from app.models.cases import CaseEvent

    pending = {}
    real_background = cases._execute_background_investigation
    monkeypatch.setattr(
        cases, "_execute_background_investigation", lambda **kwargs: pending.update(kwargs)
    )
    h = {"X-Demo-Session": active_session["token"]}
    created = client.post(
        "/api/v1/cases",
        headers=h,
        json={
            "text": "Synthetic payment investigation after reset",
            "type": "PAYMENT_DISPUTE",
        },
    )
    assert created.status_code == 201
    cid = created.json()["id"]
    queued = client.post(f"/api/v1/cases/{cid}/investigate", headers=h, json={"run_async": True})
    assert queued.status_code == 202 and pending["world_epoch"] == 1
    reset = client.post("/api/v1/demo/sessions/reset", headers=h)
    assert reset.status_code == 200 and reset.json()["deleted_counts"]["world_epoch"] == 2
    real_background(**pending)
    with get_sessionmaker()() as db:
        assert db.scalar(select(CaseEvent).where(CaseEvent.case_id == cid)) is None
        assert (
            db.scalar(
                select(GeminiAttempt).where(GeminiAttempt.budget_session_id == active_session["id"])
            )
            is None
        )


def _claimed_context(sid, *, case_id=None):
    with get_sessionmaker().begin() as db:
        ensure_supervisor_state(db, sid)
        job = SupervisorJob(
            id="G1-H-CLAIM",
            session_id=sid,
            world_epoch=1,
            status="RUNNING",
            job_type="CASE_INVESTIGATION",
            dedupe_key="fixture-claimed",
            claim_token="fixture-claim",
            target_case_id=case_id,
        )
        db.add(job)
    return _build_execution_context(
        job_id="G1-H-CLAIM",
        session_id=sid,
        claim_token="fixture-claim",
        world_epoch=1,
        worker_id="fixture-worker",
        worker_mode="LOCAL",
        challenge_id=None,
        case_id=case_id,
    )


def _complete_receipt():
    return httpx.Response(
        200,
        json={
            "usageMetadata": {
                "promptTokenCount": 20,
                "cachedContentTokenCount": 0,
                "candidatesTokenCount": 5,
                "thoughtsTokenCount": 0,
                "totalTokenCount": 25,
            },
            "candidates": [{"content": {"parts": [{"text": '{"fixture":true}'}]}}],
        },
    )


@pytest.mark.parametrize("invalidate", ["reset", "steal", "expire"])
def test_stale_worker_reply_retains_metering(store, client, active_session, invalidate):
    from datetime import timedelta

    from app.models.cases import CaseEvent

    sid = active_session["id"]
    context = _claimed_context(sid)
    started, released = threading.Event(), threading.Event()

    def wire(_req):
        started.set()
        assert released.wait(10)
        return _complete_receipt()

    def worker(http):
        token = set_execution_context(context)
        try:
            return GeminiGateway(store.settings).run_legacy_once(
                http,
                "fixture",
                "gemini-3.6-flash",
                generation_payload("gemini-3.6-flash", "Synthetic", "Fixture"),
                deadline=time.monotonic() + 10,
                logical_turn_id="synthetic-stale",
            )
        finally:
            reset_execution_context(token)

    with (
        httpx.Client(transport=httpx.MockTransport(wire)) as http,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        result = pool.submit(worker, http)
        try:
            assert started.wait(6)
            if invalidate == "reset":
                response = client.post(
                    "/api/v1/demo/sessions/reset",
                    headers={
                        "X-Demo-Session": active_session["token"],
                    },
                )
                assert response.status_code == 200
                with get_sessionmaker().begin() as db:
                    held = db.scalar(
                        select(GeminiAttempt).where(GeminiAttempt.budget_session_id == sid)
                    )
                    held.deadline = 1
                assert store.recover_expired(_route()) == (0, 1)
            else:
                with get_sessionmaker().begin() as db:
                    job = db.get(SupervisorJob, "G1-H-CLAIM")
                    if invalidate == "steal":
                        job.claim_token = os.urandom(16).hex()
                    else:
                        job.locked_until = datetime.now(UTC) - timedelta(seconds=1)
        finally:
            released.set()
        with pytest.raises(JobSupersededError):
            result.result(timeout=10)
    with get_sessionmaker()() as db:
        row = db.scalar(select(GeminiAttempt).where(GeminiAttempt.budget_session_id == sid))
        assert row.total_tokens == 25 and row.budget_epoch == 1
        assert row.outcome_metadata["late_recovery_receipt"] is (invalidate == "reset")
        assert db.scalar(select(CaseEvent).where(CaseEvent.session_id == sid)) is None


@pytest.mark.parametrize("run_async", [False, True])
def test_authenticated_http_and_claimed_worker_share_incident_scope(
    store,
    client,
    active_session,
    monkeypatch,
    run_async,
):
    from app.ai_core import gemini_provider
    from app.models.incidents import Incident, IncidentCase

    sid = active_session["id"]
    headers = {"X-Demo-Session": active_session["token"]}

    def create(label):
        response = client.post(
            "/api/v1/cases",
            headers=headers,
            json={"text": f"Synthetic payment for {label}", "type": "PAYMENT_DISPUTE"},
        )
        assert response.status_code == 201
        return response.json()["id"]

    case_worker, case_direct = create("CASE-WORKER"), create("CASE-DIRECT")
    incident = "INC-G1-H-FIXTURE"
    with get_sessionmaker().begin() as db:
        db.add(
            Incident(
                id=incident,
                session_id=sid,
                title="Fixture",
                hypothesis="Fixture",
                correlation_key="fixture",
                correlation_trace="fixture",
            )
        )
        db.flush()
        for idx, case_id in enumerate((case_worker, case_direct)):
            db.add(
                IncidentCase(
                    id=f"LINK-{idx}",
                    incident_id=incident,
                    case_id=case_id,
                    session_id=sid,
                    link_reason="fixture",
                )
            )

    monkeypatch.setenv("MODEL_PROVIDER", "gemini")
    monkeypatch.setenv("MODEL_NAME", "gemini-3.6-flash")
    monkeypatch.setenv("MODEL_API_KEY", "synthetic-offline-fixture")
    monkeypatch.setenv("GEMINI_BUDGET_SUBJECT_GENERATIONS", "1")
    get_settings.cache_clear()
    settings = get_settings()
    context = _claimed_context(sid, case_id=case_worker)
    assert context.budget_subject == incident

    started, release = threading.Event(), threading.Event()
    calls = []

    def fake_generate(*_args, **_kwargs):
        caller = get_execution_context()
        calls.append(caller.job_id if caller else None)
        if caller is not None and caller.job_id:
            started.set()
            assert release.wait(10)
        return gemini_provider.parse_generation(_complete_receipt().json())

    monkeypatch.setattr(gemini_provider, "generate", fake_generate)

    def worker():
        token = set_execution_context(context)
        try:
            with httpx.Client(
                transport=httpx.MockTransport(lambda _: pytest.fail("network bypass"))
            ) as http:
                return GeminiGateway(settings).run_legacy_once(
                    http,
                    "synthetic-offline-fixture",
                    "gemini-3.6-flash",
                    generation_payload("gemini-3.6-flash", "Synthetic", "Fixture"),
                    deadline=time.monotonic() + 10,
                    logical_turn_id="synthetic-worker",
                )
        finally:
            reset_execution_context(token)

    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(worker)
        try:
            assert started.wait(6)
            response = client.post(
                f"/api/v1/cases/{case_direct}/investigate",
                headers=headers,
                json={"run_async": run_async},
            )
            assert response.status_code == (202 if run_async else 429)
        finally:
            release.set()
        assert result.result(timeout=10).usage.total == 25
    assert calls == ["G1-H-CLAIM"]
    with get_sessionmaker()() as db:
        rows = db.scalars(select(GeminiAttempt).where(GeminiAttempt.budget_session_id == sid)).all()
        assert len(rows) == 1 and rows[0].budget_subject == incident


def test_concurrent_unknown_exposure_persists_after_world_reset(store, client, active_session):
    sid = active_session["id"]
    cfg = store.settings.model_copy(update={"gemini_budget_global_generations": 2})
    start, release = threading.Barrier(3), threading.Event()
    calls = []
    model = "gemini-3.6-flash"
    payload = generation_payload(model, "Synthetic", "Fixture")

    def wire(request):
        calls.append(request.method)
        start.wait(8)
        assert release.wait(10)
        raise httpx.ReadTimeout("lost synthetic response", request=request)

    def invoke(http, index):
        with session_budget_context(sid):
            return GeminiGateway(cfg).run_legacy_once(
                http,
                "fixture",
                model,
                payload,
                deadline=time.monotonic() + 10,
                logical_turn_id=f"fixture-reset-{index}",
            )

    with (
        httpx.Client(transport=httpx.MockTransport(wire)) as http,
        ThreadPoolExecutor(max_workers=2) as pool,
    ):
        pending = [pool.submit(invoke, http, index) for index in range(2)]
        try:
            start.wait(8)
            response = client.post(
                "/api/v1/demo/sessions/reset", headers={"X-Demo-Session": active_session["token"]}
            )
            assert response.status_code == 200
        finally:
            release.set()
        for future in pending:
            with pytest.raises(GatewayError, match="PROVIDER_TIMEOUT"):
                future.result(timeout=10)
        with pytest.raises(BudgetExhaustedError):
            invoke(http, 3)
    assert calls == ["POST", "POST"]
    with get_sessionmaker()() as db:
        rows = db.scalars(select(GeminiAttempt).where(GeminiAttempt.budget_session_id == sid)).all()
        assert len(rows) == 2
        assert all(row.status == "UNKNOWN" and row.budget_epoch == 1 for row in rows)
        assert all(row.accounted_cost_usd > 0 and row.paid_estimate_usd is None for row in rows)


def test_dispatch_lock_wait_cannot_extend_provider_deadline(store):
    from app.ai_core.gemini_budget import RESOURCE_LOCK
    from app.ai_core.gemini_store import project_lock

    route = _route()
    attempt = store.reserve_legacy(route, 100, 200, "synthetic-lock")
    with get_sessionmaker().begin() as guard:
        project_lock(guard, RESOURCE_LOCK)
        with ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(
                store.dispatch,
                route,
                attempt,
                deadline_monotonic=time.monotonic() + 0.2,
            )
            with pytest.raises(GatewayError, match="GATEWAY_LOCK_TIMEOUT"):
                result.result(timeout=3)
    with get_sessionmaker()() as db:
        row = db.get(GeminiAttempt, attempt)
        assert row.status == "RESERVED" and row.started_at is None
