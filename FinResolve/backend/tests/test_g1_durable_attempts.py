"""Durable lifecycle assertions against PostgreSQL using injected transport only."""

import multiprocessing
import os
from dataclasses import replace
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
    ModelTaskBudget,
    get_execution_context,
    reset_execution_context,
    set_execution_context,
)
from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.models.gemini import GeminiAttempt
from app.supervisor.service import session_budget_context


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
        assert row.status == "DISPATCH_INTENT" and row.outcome_metadata is None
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
