"""B1.1 regression evidence: real PostgreSQL plus controlled HTTP/worker failures."""

from __future__ import annotations

import concurrent.futures
import threading
import time
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.ai_core.schemas import NextStep, ReadTaskSpec, TaskOutputRef
from app.ai_core.task_graph import (
    ScopeExpectation,
    make_tool_signature,
    normalize_tool_output,
    validate_read_task_graph,
)
from app.ai_core.task_scheduler import CancellationToken, GlobalReadGovernor, ReadTaskScheduler
from app.ai_core.telemetry import JobSupersededError
from app.connectors.commerce import CommerceReadConnector
from app.connectors.read_tools import ReadToolRegistry, ToolResult
from app.db.session import get_engine, get_sessionmaker
from tests.test_b1_parallel_tool_calling import _seed_case_with_order_and_payment


def result(tool: str, data: dict[str, Any]) -> ToolResult:
    return ToolResult(
        tool_name=tool,
        status="OK",
        source="MINI_STORE_COMMERCE_HTTP",
        source_ref="/api/v1/service/test",
        source_mode="COMMERCE_HTTP",
        observed_at=datetime.now(UTC),
        data=data,
    )


def graph() -> Any:
    return validate_read_task_graph(
        [
            ReadTaskSpec(task_id="a", tool_name="get_order", args={"order_id": "ORD-1"}),
            ReadTaskSpec(task_id="b", tool_name="get_payment_record", args={"payment_id": "PAY-1"}),
            ReadTaskSpec(
                task_id="c",
                tool_name="get_order_events",
                depends_on=["a"],
                args={"order_id": "ORD-1"},
            ),
        ]
    )


@pytest.mark.parametrize(
    ("tool", "data", "field", "expected"),
    [
        ("get_order", {"order": {"id": "ORD-1", "version": 2}}, "order_id", "ORD-1"),
        (
            "get_payment_record",
            {"payment": {"id": "PAY-1", "order_id": "ORD-1"}},
            "payment_id",
            "PAY-1",
        ),
        ("find_payment_candidates", {"candidates": [{"id": "PAY-1"}]}, "payment_id", "PAY-1"),
        (
            "find_payment_candidates",
            {"candidates": [{"id": "P1"}, {"id": "P2"}]},
            "payment_id",
            None,
        ),
        (
            "find_payment_candidates",
            {"candidates": [{"id": "P1"}], "truncated": True},
            "payment_id",
            None,
        ),
        ("get_order", {"order_id": "ECHO"}, "order_id", None),
        ("get_refund_history", {"payment_id": "ECHO", "refunds": []}, "payment_id", None),
        ("get_order_events", {"order_id": "ECHO", "events": []}, "order_id", None),
        ("find_payment_candidates", {"candidates": [{"id": "P1"}, None]}, "payment_id", None),
    ],
)
def test_authoritative_envelopes(
    tool: str, data: dict[str, Any], field: str, expected: Any
) -> None:
    raw = result(tool, data)
    refs = normalize_tool_output(tool, raw)
    assert refs.get_field(field) == expected
    assert raw.data == data
    assert refs.to_provenance_dict()["source_ref"] == raw.source_ref


@pytest.mark.parametrize(
    "tool,key",
    [
        ("get_inventory", "inventory"),
        ("get_refund_history", "refunds"),
        ("get_order_events", "events"),
    ],
)
def test_collection_scope_cannot_override_binding(tool: str, key: str) -> None:
    refs = normalize_tool_output(
        tool,
        result(
            tool,
            {
                "merchant_id": "M1",
                "commerce_session_id": "S1",
                "world_epoch": 2,
                key: [{"merchant_id": "M2", "payment_id": "PAY-OTHER", "variant_id": "V1"}],
            },
        ),
        scope=ScopeExpectation(merchant_id="M1", commerce_session_id="S1", world_epoch=2),
    )
    assert refs.scope_mismatch
    assert refs.payment_id is None
    assert refs.variant_id is None


def test_http_registry_filters_provider_ref_and_resolves_nested_dependency() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("x-commerce-service-key") or request.headers.get("authorization")
        path = request.url.path
        if path.endswith("/payments/PAY-1"):
            return httpx.Response(
                200, json={"id": "PAY-1", "order_id": "ORD-1", "provider_ref": "TX1"}
            )
        if path.endswith("/orders/ORD-1"):
            return httpx.Response(200, json={"id": "ORD-1", "version": 2, "items": []})
        return httpx.Response(
            200, json=[{"id": "PAY-1", "order_id": "ORD-1", "provider_ref": "TX1"}]
        )

    connector = CommerceReadConnector(
        base_url="http://127.0.0.1:8100",
        service_key="test-service-key",
        merchant_id="M1",
        commerce_session_id="S1",
        world_epoch=1,
        transport=httpx.MockTransport(handler),
    )
    with Session() as db:
        registry = ReadToolRegistry(
            db, "LOCAL", source_system="COMMERCE_HTTP", commerce_connector=connector
        )
        wrong = registry.execute(
            "get_payment_record", {"payment_id": "PAY-1", "provider_ref": "WRONG"}
        )
        assert wrong.status == "NOT_FOUND"
        payment = registry.execute("get_payment_record", {"provider_ref": "TX1"})
        assert normalize_tool_output("get_payment_record", payment).payment_id == "PAY-1"
        g = validate_read_task_graph(
            [
                ReadTaskSpec(task_id="order", tool_name="get_order", args={"order_id": "ORD-1"}),
                ReadTaskSpec(
                    task_id="payment",
                    tool_name="find_payment_candidates",
                    arg_refs={
                        "order_id": TaskOutputRef(from_task_id="order", output_field="order_id")
                    },
                ),
            ],
            source_system="COMMERCE_HTTP",
        )
        governor = GlobalReadGovernor(max_global_reads=2)
        try:
            out = ReadTaskScheduler(
                session_id="LOCAL",
                source_system="COMMERCE_HTTP",
                deterministic_replay=True,
                governor=governor,
            ).execute_graph(g, sequential_registry=registry)
            assert out.started_count == 2
            assert all(o.tool_result and o.tool_result.status == "OK" for o in out.task_outcomes)
        finally:
            governor.shutdown(wait=True)


def test_batch_level_arguments_rejected_before_dispatch() -> None:
    with pytest.raises(ValidationError):
        NextStep(
            kind="READ_TOOL_BATCH",
            args={"order_id": "ORD-1"},
            tasks=[ReadTaskSpec(task_id="a", tool_name="get_order", args={"order_id": "ORD-1"})],
        )


def test_dependency_ready_does_not_wait_for_unrelated_slow_read() -> None:
    child_started = threading.Event()
    peer_started = threading.Event()

    def execute(tool: str, args: dict[str, Any]) -> ToolResult:
        if tool == "get_payment_record":
            peer_started.set()
            assert child_started.wait(2), "Independent slow peer blocked an eligible dependent"
        if tool == "get_order_events":
            assert peer_started.wait(2)
            child_started.set()
        return result(tool, {"found": True, **args})

    governor = GlobalReadGovernor(max_global_reads=2)
    try:
        out = ReadTaskScheduler(
            session_id="S",
            max_concurrency=2,
            governor=governor,
            tool_executor_factory=lambda: execute,
        ).execute_graph(graph())
        assert out.started_count == 3
        assert all(o.lifecycle_state == "COMPLETED" for o in out.task_outcomes)
    finally:
        governor.shutdown(wait=True)


def test_deadline_queue_does_not_consume_budget_or_release_foreign_permit() -> None:
    governor = GlobalReadGovernor(max_global_reads=1)
    assert governor.acquire("SIMULATOR:S")[0]
    try:
        out = ReadTaskScheduler(
            session_id="S",
            governor=governor,
            tool_executor_factory=lambda: lambda tool, args: result(tool, {}),
        ).execute_graph(graph(), deadline_monotonic=time.monotonic() + 0.04)
        assert out.deadline_exceeded
        assert out.started_count == 0
        assert len(out.task_outcomes) == 3
        assert governor.active_global == 1
        assert not governor.acquire("OTHER", deadline_monotonic=time.monotonic() - 1)[0]
    finally:
        governor.release("SIMULATOR:S")
        governor.shutdown(wait=True)


def test_late_read_keeps_permit_and_started_budget_until_actual_finish() -> None:
    started, release = threading.Event(), threading.Event()

    def execute(tool: str, args: dict[str, Any]) -> ToolResult:
        started.set()
        assert release.wait(2)
        return result(tool, {"order": {"id": "ORD-1"}})

    governor = GlobalReadGovernor(max_global_reads=1)
    try:
        out = ReadTaskScheduler(
            session_id="S", governor=governor, tool_executor_factory=lambda: execute
        ).execute_graph(graph(), deadline_monotonic=time.monotonic() + 0.1)
        assert started.is_set()
        assert out.started_count == 1
        assert out.discarded_late_count == 1
        assert len(out.task_outcomes) == 3
        assert all(o.tool_result is None for o in out.task_outcomes)
        assert governor.active_global == 1
    finally:
        release.set()
        governor.shutdown(wait=True)
    assert governor.active_global == 0


def test_revoked_guard_is_coordinator_only_and_exposes_all_lifecycles() -> None:
    started, release = threading.Event(), threading.Event()
    coordinator = threading.get_ident()

    def guard(stage: str) -> None:
        assert threading.get_ident() == coordinator
        if started.is_set():
            raise JobSupersededError("lease or world epoch revoked")

    def execute(tool: str, args: dict[str, Any]) -> ToolResult:
        started.set()
        assert release.wait(2)
        return result(tool, {})

    governor = GlobalReadGovernor(max_global_reads=1)
    try:
        with pytest.raises(JobSupersededError) as err:
            ReadTaskScheduler(
                session_id="S", governor=governor, tool_executor_factory=lambda: execute
            ).execute_graph(graph(), check_guard=guard)
        out = err.value.batch_result
        assert len(out.task_outcomes) == 3
        assert out.started_count == 1
        assert out.discarded_late_count == 1
    finally:
        release.set()
        governor.shutdown(wait=True)


def test_multiple_investigations_share_source_and_process_caps() -> None:
    governor = GlobalReadGovernor(max_global_reads=3, max_per_source_reads=1)
    lock = threading.Lock()
    active = 0
    peak = 0

    def execute(tool: str, args: dict[str, Any]) -> ToolResult:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(active, peak)
        time.sleep(0.015)
        with lock:
            active -= 1
        return result(tool, {"found": True, **args})

    def run(index: int) -> Any:
        return ReadTaskScheduler(
            session_id="S",
            source_binding_id="SHARED",
            governor=governor,
            tool_executor_factory=lambda: execute,
        ).execute_graph(graph())

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(run, range(4)))
        assert all(r.started_count == 3 for r in results)
        assert peak == 1
        assert governor.peak_global == 1
        assert governor.active_global == 0
    finally:
        governor.shutdown(wait=True)


def test_postgresql_operations_overlap_with_separate_connections() -> None:
    if get_engine().dialect.name != "postgresql":
        pytest.skip("Real PostgreSQL concurrency gate")
    barrier = threading.Barrier(2)
    pids: set[int] = set()
    lock = threading.Lock()

    def execute(tool: str, args: dict[str, Any]) -> ToolResult:
        with get_sessionmaker()() as db:
            pid = db.scalar(text("SELECT pg_backend_pid()"))
            with lock:
                pids.add(pid)
            barrier.wait(timeout=2)
            db.execute(text("SELECT pg_sleep(0.02)"))
        return result(tool, {"found": True, **args})

    governor = GlobalReadGovernor(max_global_reads=2)
    try:
        out = ReadTaskScheduler(
            session_id="S",
            governor=governor,
            max_concurrency=2,
            tool_executor_factory=lambda: execute,
        ).execute_graph(validate_read_task_graph(list(graph().tasks_by_id.values())[:2]))
        assert out.started_count == 2
        assert len(pids) == 2
        assert out.max_observed_concurrency == 2
        assert get_engine().pool.checkedout() == 0
    finally:
        governor.shutdown(wait=True)


def test_cancelled_before_dispatch_has_no_started_reads() -> None:
    token = CancellationToken()
    token.cancel("revoked")
    governor = GlobalReadGovernor(max_global_reads=1)
    try:
        out = ReadTaskScheduler(session_id="S", governor=governor).execute_graph(
            graph(), cancel_token=token
        )
        assert out.started_count == 0
        assert all(o.lifecycle_state == "CANCELLED" for o in out.task_outcomes)
    finally:
        governor.shutdown(wait=True)


def test_expired_http_operation_discards_even_successful_late_response() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        time.sleep(0.03)
        return httpx.Response(200, json={"id": "ORD-1", "version": 1})

    connector = CommerceReadConnector(
        base_url="http://127.0.0.1:8100",
        service_key="mock-only",
        merchant_id="M",
        commerce_session_id="S",
        transport=httpx.MockTransport(handler),
    )
    with Session() as db:
        registry = ReadToolRegistry(
            db, "S", source_system="COMMERCE_HTTP", commerce_connector=connector
        )
        observed = registry.execute("get_order", {"order_id": "ORD-1"}, timeout_seconds=0.01)
        assert observed.status != "OK"
        assert normalize_tool_output("get_order", observed).order_id is None


def test_explicit_refresh_is_bounded_to_once_per_signature() -> None:
    signature = make_tool_signature("get_order", {"order_id": "ORD-1", "amount": None})
    assert signature == make_tool_signature("get_order", {"order_id": "ORD-1"})
    task = ReadTaskSpec(
        task_id="fresh",
        tool_name="get_order",
        args={"order_id": "ORD-1"},
        fresh_read_reason="Reconcile observed source version after state change.",
    )
    validated = validate_read_task_graph([task], already_executed_signatures={signature})
    refreshes: set[str] = set()
    governor = GlobalReadGovernor(max_global_reads=1)
    try:
        scheduler = ReadTaskScheduler(
            session_id="S",
            governor=governor,
            tool_executor_factory=lambda: lambda tool, args: result(tool, {"found": True, **args}),
        )
        first = scheduler.execute_graph(
            validated,
            already_executed_signatures={signature},
            already_refreshed_signatures=refreshes,
        )
        second = scheduler.execute_graph(
            validated,
            already_executed_signatures={signature},
            already_refreshed_signatures=refreshes,
        )
        assert first.started_count == 1
        assert second.started_count == 0
        assert second.task_outcomes[0].outcome_status == "SKIPPED_DUPLICATE"
    finally:
        governor.shutdown(wait=True)


def test_postgresql_statement_timeout_releases_session_and_permit() -> None:
    if get_engine().dialect.name != "postgresql":
        pytest.skip("Requires actual PostgreSQL statement timeout")

    def execute(tool: str, args: dict[str, Any]) -> ToolResult:
        with get_sessionmaker()() as db:
            db.execute(text("SET LOCAL statement_timeout = 20"))
            db.execute(text("SELECT pg_sleep(1)"))
        raise AssertionError("pg_sleep must be cancelled by PostgreSQL")

    governor = GlobalReadGovernor(max_global_reads=1)
    try:
        single = validate_read_task_graph(
            [ReadTaskSpec(task_id="read", tool_name="get_order", args={"order_id": "ORD-1"})]
        )
        out = ReadTaskScheduler(
            session_id="S", governor=governor, tool_executor_factory=lambda: execute
        ).execute_graph(single)
        assert out.started_count == 1
        assert out.task_outcomes[0].tool_result.status != "OK"
        assert governor.active_global == 0
        assert get_engine().pool.checkedout() == 0
    finally:
        governor.shutdown(wait=True)


def test_legacy_reference_alias_is_only_for_observed_mock_momo_records() -> None:
    with get_sessionmaker()() as db:
        sid, _, order, payment = _seed_case_with_order_and_payment(db, "B11-ALIAS")
        payment.provider = "MOCK_MOMO"
        payment.provider_ref = "MOMO_TXN_123456ABCDEF_888"
        payment.source_mode = "MOCK"
        db.commit()
        registry = ReadToolRegistry(db, sid)
        observed = registry.execute(
            "find_payment_candidates", {"order_id": order.id, "provider_ref": "MOMO_TXN_888"}
        )
        assert observed.status == "OK"
        assert observed.data["candidates"][0]["provider_ref"] == payment.provider_ref
        assert normalize_tool_output("find_payment_candidates", observed).payment_id == payment.id
        payment.provider = "VNPAY_SANDBOX"
        db.commit()
        unrelated = registry.execute(
            "find_payment_candidates", {"order_id": order.id, "provider_ref": "MOMO_TXN_888"}
        )
        assert unrelated.data["candidates"] == []
        mismatched = registry.execute(
            "get_payment_record", {"payment_id": payment.id, "provider_ref": "WRONG"}
        )
        assert mismatched.status == "NOT_FOUND"


def test_distinct_investigations_cannot_exceed_global_cap() -> None:
    governor = GlobalReadGovernor(max_global_reads=2, max_per_source_reads=2)
    barrier = threading.Barrier(2)
    single = validate_read_task_graph(
        [
            ReadTaskSpec(task_id="a", tool_name="get_order", args={"order_id": "ORD-1"}),
            ReadTaskSpec(task_id="b", tool_name="get_payment_record", args={"payment_id": "PAY-1"}),
        ]
    )

    def execute(tool: str, args: dict[str, Any]) -> ToolResult:
        barrier.wait(timeout=3)
        return result(tool, {"found": True, **args})

    def run(index: int) -> Any:
        return ReadTaskScheduler(
            session_id=f"SESSION-{index}",
            governor=governor,
            max_concurrency=2,
            tool_executor_factory=lambda: execute,
        ).execute_graph(single)

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(run, range(4)))
        assert all(r.started_count == 2 for r in results)
        assert all(
            o.tool_result and o.tool_result.status == "OK" for r in results for o in r.task_outcomes
        )
        assert governor.peak_global == 2
        assert governor.active_global == 0
    finally:
        governor.shutdown(wait=True)


@pytest.mark.parametrize("payload", [{}, {"id": "OTHER"}, {"id": "ORD-1", "merchant_id": "OTHER"}])
def test_http_rejects_malformed_or_unrelated_entity(payload: dict[str, Any]) -> None:
    connector = CommerceReadConnector(
        base_url="http://127.0.0.1:8100",
        service_key="mock-only",
        merchant_id="M",
        commerce_session_id="S",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload)),
    )
    with Session() as db:
        observed = ReadToolRegistry(
            db, "S", source_system="COMMERCE_HTTP", commerce_connector=connector
        ).execute("get_order", {"order_id": "ORD-1"})
        assert observed.status == "ERROR"
        assert normalize_tool_output("get_order", observed).order_id is None


def test_empty_refund_list_cannot_verify_an_echoed_order() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.endswith("/orders/MISSING"):
            return httpx.Response(404, json={"error": "not found"})
        return httpx.Response(200, json=[])

    connector = CommerceReadConnector(
        base_url="http://127.0.0.1:8100",
        service_key="mock-only",
        merchant_id="M",
        commerce_session_id="S",
        transport=httpx.MockTransport(handler),
    )
    with Session() as db:
        observed = ReadToolRegistry(
            db, "S", source_system="COMMERCE_HTTP", commerce_connector=connector
        ).execute("get_refund_history", {"order_id": "MISSING"})
        assert observed.status == "NOT_FOUND"
        assert normalize_tool_output("get_refund_history", observed).order_id is None
        assert calls == ["/api/v1/service/orders/MISSING"]


def test_payment_lookup_cannot_match_an_order_code_instead_of_payment_identity() -> None:
    connector = CommerceReadConnector(
        base_url="http://127.0.0.1:8100",
        service_key="mock-only",
        merchant_id="M",
        commerce_session_id="S",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"id": "PAY-OTHER", "order_code": "PAY-1"})
        ),
    )
    with Session() as db:
        observed = ReadToolRegistry(
            db, "S", source_system="COMMERCE_HTTP", commerce_connector=connector
        ).execute("get_payment_record", {"payment_id": "PAY-1"})
        assert observed.status == "ERROR"
        assert normalize_tool_output("get_payment_record", observed).payment_id is None
