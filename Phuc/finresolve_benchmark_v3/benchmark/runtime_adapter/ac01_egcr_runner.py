"""Real PostgreSQL Supervisor runtime runner for Arm E (AC-01) and Arm F (EGCR).

Executes the actual FinResolve backend Supervisor lifecycle on PostgreSQL 17
(Alembic head 0025_incident_routing):
  Incident -> Adaptive Routing -> SupervisorJob -> AgentTask v3 ->
  Obligation Evaluation -> G1 Gemini Gateway (ManagedGeminiAdapter + MockTransport) ->
  B1 Scheduler -> G2 Shared Reads -> Canonical Knowledge -> Reasoning Delta ->
  Selective Critic -> Policy / Approval / Execution / Independent Verifier.

Zero product files or product defaults are modified. All boundary instrumentation
is applied dynamically via temporary wrappers restored in `finally`.
"""

from __future__ import annotations

import json
import os
import secrets
import sys
import time
import uuid
from collections.abc import Callable
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select, text

REPO_ROOT = Path(__file__).resolve().parents[4]
BACKEND_DIR = REPO_ROOT / "FinResolve" / "backend"
DEFAULT_PG_URL = "postgresql+psycopg://finresolve@127.0.0.1:5544/finresolve_test"
EXPECTED_ALEMBIC_HEAD = "0025_incident_routing"


def _ensure_backend_on_path() -> None:
    bstr = str(BACKEND_DIR)
    if bstr not in sys.path:
        sys.path.insert(0, bstr)


def _configure_gateway_env(pg_url: str) -> None:
    """Configure test-safe environment variables for local PostgreSQL + offline mock wire."""
    os.environ["APP_ENV"] = "test"
    os.environ["DATABASE_URL"] = pg_url
    os.environ["WEB_ORIGIN"] = "http://localhost:3000"
    os.environ["SOURCE_MODE"] = "MOCK"
    os.environ["GEMINI_GATEWAY_DATA_CLASS"] = "SYNTHETIC"
    os.environ["GEMINI_GATEWAY_ENABLED"] = "true"
    os.environ["GEMINI_GATEWAY_ADMIN_TOKEN"] = "benchmark-local-admin-token-0000000000"
    from cryptography.fernet import Fernet

    if not os.environ.get("GEMINI_GATEWAY_ENCRYPTION_KEY"):
        os.environ["GEMINI_GATEWAY_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
    os.environ["GEMINI_GATEWAY_QUEUE_SECONDS"] = "0.7"
    os.environ["GEMINI_GATEWAY_PROJECT_POLICIES"] = json.dumps(
        {
            "300001": {
                "billing": "FREE_ONLY",
                "models": ["gemini-test-fast", "gemini-test-strong"],
                "evidence_ref": "offline-benchmark-mock-transport",
                "max_output_exposure_tokens": 4096,
            },
            "legacy-env": {
                "billing": "FREE_ONLY",
                "models": [
                    "gemini-3.6-flash",
                    "gemini-fixture-fallback",
                    "gemini-2.5-pro",
                    "gemini-2.5-flash",
                    "gemini-2.0-flash",
                ],
                "evidence_ref": "offline-benchmark-mock-transport",
            },
        }
    )
    for key in ("MODEL_PROVIDER", "MODEL_NAME", "MODEL_API_KEY"):
        os.environ[key] = ""
    os.environ.setdefault("COMMAND_AUTH_SIGNING_SECRET", secrets.token_hex(32))
    os.environ.setdefault("COMMERCE_WRITE_KEY", secrets.token_hex(32))


def _clear_backend_caches() -> None:
    from app.core.config import get_settings
    from app.core.rate_limit import reset_rate_limiter
    from app.db.session import get_engine, get_sessionmaker

    get_settings.cache_clear()
    if get_engine.cache_info().currsize:
        get_engine().dispose()
    get_engine.cache_clear()
    get_sessionmaker.cache_clear()
    reset_rate_limiter()


def probe_postgres_environment(pg_url: str | None = None) -> dict[str, Any]:
    """Check PostgreSQL reachability and verify Alembic head 0025_incident_routing."""
    url = pg_url or os.environ.get("FINRESOLVE_BENCHMARK_PG_URL") or os.environ.get(
        "TEST_DATABASE_URL"
    ) or DEFAULT_PG_URL
    _ensure_backend_on_path()
    _configure_gateway_env(url)
    _clear_backend_caches()
    try:
        from app.db.session import get_engine

        engine = get_engine()
        with engine.connect() as conn:
            ver = conn.execute(text("SELECT version();")).scalar_one()
            rev = conn.execute(text("SELECT version_num FROM alembic_version LIMIT 1;")).scalar_one()
        return {
            "available": True,
            "postgres_version": str(ver),
            "alembic_revision": str(rev),
            "expected_alembic_head": EXPECTED_ALEMBIC_HEAD,
            "alembic_head_matches": str(rev) == EXPECTED_ALEMBIC_HEAD,
            "database_url_redacted": url.split("@")[-1] if "@" in url else url,
            "error": None,
        }
    except Exception as exc:
        return {
            "available": False,
            "postgres_version": None,
            "alembic_revision": None,
            "expected_alembic_head": EXPECTED_ALEMBIC_HEAD,
            "alembic_head_matches": False,
            "database_url_redacted": url.split("@")[-1] if "@" in url else url,
            "error": f"{type(exc).__name__}: {exc}",
        }


def _truncate_test_tables(engine: Any) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE demo_sessions, cases, evidence, case_events, "
                "action_proposals, approvals, action_executions, verifications, "
                "risk_signals, sim_orders, sim_payments, sim_refunds, "
                "products, warehouses, inventory_levels, order_items, "
                "inventory_reservations, inventory_movements, sim_payment_events, "
                "supervisor_states, supervisor_jobs, challenges, "
                "supervisor_activities, supervisor_workers, "
                "normalized_events, llm_concurrency_leases, "
                "commerce_source_bindings, anomaly_observations, "
                "blind_challenge_runs, recovery_commands, business_observations, "
                "behavioral_baselines, incident_experiences, agent_memory_runs, "
                "gemini_accounts, gemini_limits, gemini_attempts, gemini_billing, "
                "shared_read_attempts, shared_read_consumers, incidents, incident_cases, "
                "agent_tasks CASCADE"
            )
        )


@contextmanager
def _instrument_ac01_egcr_boundaries(
    *,
    scenario_id: str,
    architecture_id: str,
    spans_out: list[dict[str, Any]],
):
    """Wrap real AC-01 & EGCR module boundaries to emit measured execution spans."""
    from app.ai_core import (
        adaptive_integration,
        adaptive_obligations,
        egcr_knowledge,
        egcr_reasoning,
    )

    targets: list[tuple[Any, str, str]] = [
        (adaptive_obligations, "evaluate_payment", "ac01_obligation_evaluator"),
        (adaptive_obligations, "select_frontier", "ac01_frontier_selector"),
        (egcr_knowledge, "publish_projection", "egcr_canonical_projection"),
        (egcr_knowledge, "load_knowledge", "egcr_knowledge_loader"),
        (egcr_reasoning, "compile_packet", "egcr_packet_compiler"),
        (egcr_reasoning, "reason", "egcr_model_reasoner"),
        (egcr_reasoning, "validate_delta", "egcr_delta_validator"),
        (egcr_reasoning, "update_state", "egcr_state_updater"),
        (egcr_reasoning, "egcr_frontier", "egcr_frontier_planner"),
        (adaptive_integration, "run_cooperative_task", "ac01_cooperative_executor"),
    ]
    originals: list[tuple[Any, str, Callable[..., Any]]] = []

    def _make_wrapper(fn: Callable[..., Any], comp: str, op: str) -> Callable[..., Any]:
        def _wrapped(*args: Any, **kwargs: Any) -> Any:
            t0 = time.perf_counter_ns()
            status = "OK"
            err: str | None = None
            try:
                return fn(*args, **kwargs)
            except Exception as exc:
                status = "ERROR"
                err = type(exc).__name__
                raise
            finally:
                dur_ms = round((time.perf_counter_ns() - t0) / 1_000_000.0, 4)
                spans_out.append(
                    {
                        "span_id": f"SPAN-{uuid.uuid4().hex[:10].upper()}",
                        "scenario_id": scenario_id,
                        "architecture_id": architecture_id,
                        "component_name": comp,
                        "operation": op,
                        "duration_ms": dur_ms,
                        "status": status,
                        "error": err,
                        "measurement_mode": "MEASURED_REAL_BOUNDARY",
                    }
                )

        return _wrapped

    try:
        for mod, attr, comp_name in targets:
            orig = getattr(mod, attr)
            originals.append((mod, attr, orig))
            setattr(mod, attr, _make_wrapper(orig, comp_name, attr))
        yield
    finally:
        for mod, attr, orig in reversed(originals):
            setattr(mod, attr, orig)


def _gemini_wire_response(
    payload_obj: dict[str, Any],
    *,
    prompt_tokens: int = 220,
    output_tokens: int = 48,
) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "candidates": [
                {
                    "content": {
                        "role": "model",
                        "parts": [{"text": json.dumps(payload_obj)}],
                    },
                    "finishReason": "STOP",
                }
            ],
            "usageMetadata": {
                "promptTokenCount": prompt_tokens,
                "candidatesTokenCount": output_tokens,
                "totalTokenCount": prompt_tokens + output_tokens,
            },
        },
    )


def _egcr_reply(
    action: str = "COMPLETE",
    *,
    hypotheses: list[dict[str, Any]] | None = None,
    findings: list[dict[str, Any]] | None = None,
    requests: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "action_kind": action,
        "egcr_delta": {
            "schema_version": 1,
            "hypotheses": hypotheses or [],
            "findings": findings or [],
            "requests": requests or [],
            "stop_reason": "NEEDS_EVIDENCE" if requests else "ASSESSED",
        },
    }


def _seed_gateway_account(client: Any, project: str = "300001") -> None:
    from app.ai_core.gemini_types import GeminiTask

    admin_headers = {"X-Gemini-Admin-Token": os.environ["GEMINI_GATEWAY_ADMIN_TOKEN"]}
    api = "/api/v1/admin/gemini-gateway"
    model = "gemini-test-fast"
    res = client.post(
        f"{api}/accounts",
        headers=admin_headers,
        json={
            "label": "Benchmark offline credential",
            "api_key": "benchmark-offline-key-00001",
            "project": project,
            "models": [model],
            "failover": False,
        },
    )
    assert res.status_code == 201, res.text
    account_id = res.json()["id"]
    q_res = client.put(
        f"{api}/projects/{project}/models/{model}",
        headers=admin_headers,
        json={
            "provider_rpm": 20,
            "provider_tpm": 5000,
            "provider_rpd": 100,
            "rpm": 20,
            "tpm": 5000,
            "rpd": 100,
            "observed_at": datetime.now(UTC).isoformat(),
            "evidence_ref": "benchmark/offline-mock-wire",
            "tasks": [task.value for task in GeminiTask],
            "input_rate": "0.3",
            "output_rate": "2.5",
            "max_difficulty": 1,
        },
    )
    assert q_res.is_success, q_res.text
    en_res = client.patch(
        f"{api}/accounts/{account_id}",
        headers=admin_headers,
        json={"enabled": True},
    )
    assert en_res.is_success, en_res.text


def _run_single_postgres_scenario(
    *,
    scenario_id: str,
    architecture_id: str,
    egcr_enabled: bool,
    delivery: bool = False,
    mismatch: bool = False,
    receipt: bool = False,
    refund_review: bool = False,
    forged_ref: bool = False,
    execute_approval_and_verify: bool = False,
    pg_url: str,
) -> dict[str, Any]:
    """Execute one real PostgreSQL AC-01 or EGCR scenario and extract full evidence."""
    from app.ai_core import egcr_reasoning
    from app.ai_core.gemini_gateway import ManagedGeminiAdapter
    from app.core.config import get_settings
    from app.core.session import issue_demo_manager_token
    from app.db.session import get_engine, get_sessionmaker
    from app.main import create_app
    from app.models import (
        ActionProposal,
        AgentTask,
        Case,
        DemoSession,
        Incident,
        IncidentCase,
        SharedReadAttempt,
        SharedReadConsumer,
        SimOrder,
        SimPayment,
        SimPaymentEvent,
        SimRefund,
        Verification,
    )
    from app.models.gemini import GeminiAttempt
    from app.supervisor.service import (
        enqueue_case_investigation_job,
        process_next_supervisor_job,
    )
    from fastapi.testclient import TestClient

    _configure_gateway_env(pg_url)
    _clear_backend_caches()
    engine = get_engine()
    _truncate_test_tables(engine)

    settings = get_settings()
    settings.adaptive_coordinator_enabled = True
    settings.agent_specialist_b1_enabled = True
    settings.agent_egcr_enabled = bool(egcr_enabled)

    project = "300001"
    order_id = f"ORD-BM-{scenario_id}"
    payment_id = f"PAY-BM-{scenario_id}"
    case_id = f"CASE-BM-{scenario_id}"
    incident_id = f"INC-BM-{scenario_id}"

    spans: list[dict[str, Any]] = []
    independent_transport_receipts: list[dict[str, Any]] = []
    observed_roles: list[str] = []
    wire_privacy_ok = True
    wire_max_bytes = 0

    t_start = time.perf_counter_ns()

    from app.ai_core import gemini_provider as gp

    @contextmanager
    def _patch_gateway_provider():
        orig_proj_lookup = gp.project_for_key
        orig_check_models = gp.check_models
        gp.project_for_key = lambda *_a, **_kw: (project, f"projects/{project}")
        gp.check_models = lambda *_a, **_kw: None
        try:
            yield
        finally:
            gp.project_for_key = orig_proj_lookup
            gp.check_models = orig_check_models

    with _patch_gateway_provider(), TestClient(create_app()) as client:
        sess_res = client.post("/api/v1/demo/sessions", json={"ttl_minutes": 60, "max_cases": 10})
        assert sess_res.status_code == 201, sess_res.text
        session_id = sess_res.json().get("id") or sess_res.json()["session_id"]

        with get_sessionmaker().begin() as db:
            demo = db.get(DemoSession, session_id)
            assert demo is not None
            mgr_token = issue_demo_manager_token(demo)
            auth = {"X-Demo-Session": sess_res.json()["token"]}

            # Seed synthetic order, payment, optional event/refund, case, and incident
            db.add(
                Case(
                    id=case_id,
                    session_id=session_id,
                    type="REFUND_REQUEST" if refund_review else "PAYMENT_DISPUTE",
                    goal=f"Benchmark {scenario_id}",
                )
            )
            db.add(
                Incident(
                    id=incident_id,
                    session_id=session_id,
                    title=f"Incident {scenario_id}",
                    hypothesis="Synthetic benchmark fixture",
                    correlation_key=f"bm-{scenario_id}",
                    correlation_trace="benchmark",
                )
            )
            db.flush()
            causal: dict[str, Any] = {"order_id": order_id, "payment_id": payment_id}
            if delivery:
                causal["error_code"] = "ERR_DROPPED_WEBHOOK_SYNC"
            db.add(
                IncidentCase(
                    id=f"link-{case_id}",
                    session_id=session_id,
                    incident_id=incident_id,
                    case_id=case_id,
                    link_reason="Benchmark fixture",
                    causal_factors_json=causal,
                )
            )
            db.add(
                SimOrder(
                    id=order_id,
                    session_id=session_id,
                    customer_name="PRIVATE-FIXTURE-NAME",
                    customer_phone="PRIVATE-FIXTURE-PHONE",
                    amount=1000,
                    grand_total=1000,
                )
            )
            db.add(
                SimPayment(
                    id=payment_id,
                    session_id=session_id,
                    order_id=order_id,
                    provider="LOCAL_MOCK",
                    provider_ref=f"PROV-{scenario_id}",
                    status="SUCCESS",
                    amount=1100 if mismatch else 1000,
                    verified_at=datetime.now(UTC),
                )
            )
            if receipt:
                db.add(
                    SimPaymentEvent(
                        id=f"EVT-BM-{scenario_id}",
                        session_id=session_id,
                        payment_id=payment_id,
                        provider="LOCAL_MOCK",
                        event_type="WEBHOOK_RECEIVED",
                        request_id=f"PRIVATE-REQ-{scenario_id}",
                    )
                )
            if refund_review:
                db.add(
                    SimRefund(
                        id=f"REF-BM-{scenario_id}",
                        session_id=session_id,
                        order_id=order_id,
                        payment_id=payment_id,
                        status="PENDING",
                        amount=1000,
                        requested_amount=1000,
                        reason="Duplicate refund review benchmark",
                    )
                )

        _seed_gateway_account(client, project)

        def mock_handler(request: httpx.Request) -> httpx.Response:
            nonlocal wire_privacy_ok, wire_max_bytes
            req_bytes = len(request.content)
            wire_max_bytes = max(wire_max_bytes, req_bytes)
            for forbidden in (order_id, payment_id, session_id, f"PRIVATE-REQ-{scenario_id}"):
                if forbidden.encode() in request.content:
                    wire_privacy_ok = False
            endpoint = (
                "countTokens"
                if request.url.path.endswith(":countTokens")
                else "generateContent"
                if request.url.path.endswith(":generateContent")
                else request.url.path
            )
            if endpoint == "countTokens":
                independent_transport_receipts.append(
                    {
                        "receipt_id": f"TR-{uuid.uuid4().hex[:10].upper()}",
                        "scenario_id": scenario_id,
                        "architecture_id": architecture_id,
                        "endpoint": "countTokens",
                        "http_status": 200,
                        "request_bytes": req_bytes,
                        "role": None,
                        "prompt_tokens": 220,
                        "output_tokens": 0,
                        "total_tokens": 220,
                        "receipt_source": "INDEPENDENT_HTTPX_MOCK_TRANSPORT",
                    }
                )
                return httpx.Response(200, json={"totalTokens": 220})

            body = json.loads(request.content)
            raw_text = body["contents"][0]["parts"][0]["text"]
            try:
                packet = json.loads(raw_text)
            except Exception:
                packet = {}

            if isinstance(packet, dict) and "role" in packet and "facts" in packet:
                role = str(packet["role"])
                observed_roles.append(role)
                facts = {item["tool"]: item["ref"] for item in packet["facts"]}

                if role == "lead":
                    refs = [facts["get_order"], facts["get_payment_record"]]
                    if forged_ref:
                        reply_obj = _egcr_reply(
                            "REQUEST_HANDOFF",
                            requests=[
                                {
                                    "capability": "INSPECT_DELIVERY_HISTORY",
                                    "target": "order",
                                    "refs": ["f8"],
                                }
                            ],
                        )
                    else:
                        reply_obj = _egcr_reply(
                            "REQUEST_HANDOFF",
                            hypotheses=[
                                {"code": code, "target": "payment", "refs": refs}
                                for code in ("CALLBACK_RECORDED", "CALLBACK_NOT_RECORDED")
                            ],
                            requests=[
                                {
                                    "capability": "INSPECT_DELIVERY_HISTORY",
                                    "target": "order",
                                    "refs": refs,
                                }
                            ],
                        )
                elif role == "operations_agent":
                    events = next(
                        x["value"] for x in packet["facts"] if x["tool"] == "get_order_events"
                    )
                    observed = any(
                        item["event_type"] == "WEBHOOK_RECEIVED" for item in events["timeline"]
                    )
                    refs = [facts["get_order_events"]]
                    finding = {
                        "code": (
                            "CALLBACK_RECEIVED"
                            if observed
                            else "CALLBACK_ABSENT_IN_COVERED_HISTORY"
                        ),
                        "refs": refs,
                    }
                    reply_obj = _egcr_reply(
                        "REQUEST_HANDOFF" if observed else "COMPLETE",
                        findings=[finding],
                        requests=(
                            [
                                {
                                    "capability": "CHECK_FINANCIAL_CONFLICT",
                                    "target": "payment",
                                    "refs": refs,
                                }
                            ]
                            if observed
                            else []
                        ),
                    )
                else:
                    # critic_agent
                    reply_obj = _egcr_reply(
                        findings=[
                            {
                                "code": "AMOUNT_OR_CURRENCY_CONFLICT",
                                "refs": [facts["get_order"], facts["get_payment_record"]],
                            }
                        ]
                    )
            else:
                # Non-EGCR AC-01 managed planner/critic turn (Arm E legacy tool frontier)
                role = str(packet.get("role") or "ac01_managed_planner") if isinstance(packet, dict) else "ac01_managed_planner"
                observed_roles.append(role)
                offered = packet.get("offered_tool_calls") if isinstance(packet, dict) else None
                if offered:
                    reply_obj = {
                        "action_kind": "READ_TOOL",
                        "tool_calls": list(offered)[:1],
                    }
                else:
                    reply_obj = {
                        "action_kind": "COMPLETE",
                        "summary": "Review-only conflict detected under AC-01 obligation frontier.",
                    }

            independent_transport_receipts.append(
                {
                    "receipt_id": f"TR-{uuid.uuid4().hex[:10].upper()}",
                    "scenario_id": scenario_id,
                    "architecture_id": architecture_id,
                    "endpoint": "generateContent",
                    "http_status": 200,
                    "request_bytes": req_bytes,
                    "role": role,
                    "prompt_tokens": 220,
                    "output_tokens": 48,
                    "total_tokens": 268,
                    "receipt_source": "INDEPENDENT_HTTPX_MOCK_TRANSPORT",
                }
            )
            return _gemini_wire_response(reply_obj, prompt_tokens=220, output_tokens=48)

        # Enqueue investigation via real production path
        if execute_approval_and_verify:
            route = client.post(f"/api/v1/incidents/{incident_id}/taskforce", headers=auth)
            assert route.status_code == 202 and route.headers["X-Incident-Route"] == "ADAPTIVE"
        else:
            with get_sessionmaker().begin() as db:
                enqueue_case_investigation_job(db, session_id=session_id, case_id=case_id)

        jobs_processed: list[dict[str, Any]] = []
        approval_status: int | None = None

        with ExitStack() as stack:
            stack.enter_context(
                _instrument_ac01_egcr_boundaries(
                    scenario_id=scenario_id,
                    architecture_id=architecture_id,
                    spans_out=spans,
                )
            )
            transport_client = stack.enter_context(
                httpx.Client(transport=httpx.MockTransport(mock_handler))
            )
            adapter = ManagedGeminiAdapter(settings, transport_client)
            from app.ai_core import adaptive_integration, model_adapter

            orig_egcr_adapter = egcr_reasoning.get_model_adapter
            orig_ai_adapter = adaptive_integration.get_model_adapter
            orig_ma_adapter = model_adapter.get_model_adapter
            egcr_reasoning.get_model_adapter = lambda: adapter
            adaptive_integration.get_model_adapter = lambda: adapter
            model_adapter.get_model_adapter = lambda: adapter
            try:
                for _ in range(12):
                    job = process_next_supervisor_job(session_id=session_id)
                    if not job:
                        break
                    jobs_processed.append(job)

                if execute_approval_and_verify:
                    with get_sessionmaker()() as db:
                        proposals = list(db.scalars(select(ActionProposal)).all())
                        proposal_id = proposals[0].id if proposals else None
                    if proposal_id is not None:
                        ap_res = client.post(
                            f"/api/v1/actions/{proposal_id}/simulate-demo-approval",
                            headers=auth,
                            json={"reason": "V3.5.0 benchmark positive-control approval"},
                        )
                        approval_status = ap_res.status_code
                        exec_job = process_next_supervisor_job(session_id=session_id)
                        if exec_job:
                            jobs_processed.append(exec_job)
            finally:
                egcr_reasoning.get_model_adapter = orig_egcr_adapter
                adaptive_integration.get_model_adapter = orig_ai_adapter
                model_adapter.get_model_adapter = orig_ma_adapter

        total_latency_ms = round((time.perf_counter_ns() - t_start) / 1_000_000.0, 3)

        # Extract real PostgreSQL records
        with get_sessionmaker()() as db:
            root = db.scalars(select(AgentTask).where(AgentTask.role == "COORDINATOR")).one()
            all_tasks = list(db.scalars(select(AgentTask)).all())
            gemini_rows = list(
                db.scalars(
                    select(GeminiAttempt).where(GeminiAttempt.budget_session_id == session_id)
                ).all()
            )
            shared_reads = list(db.scalars(select(SharedReadAttempt)).all())
            shared_consumers = list(db.scalars(select(SharedReadConsumer)).all())
            proposals = list(db.scalars(select(ActionProposal)).all())
            verifications = list(db.scalars(select(Verification)).all())
            final_order = db.get(SimOrder, order_id)

            root_receipt = dict(root.adaptive_receipt or {})
            root_contract = dict(root.adaptive_contract or {})
            knowledge_dict = dict(root_receipt.get("knowledge") or {})

            # Physical model attempts (1 row per real GeminiAttempt!)
            physical_attempts = []
            for g in gemini_rows:
                physical_attempts.append(
                    {
                        "attempt_id": str(g.id),
                        "scenario_id": scenario_id,
                        "architecture_id": architecture_id,
                        "provider": "gemini_gateway_mock_wire",
                        "model": str(g.model),
                        "kind": str(g.kind),
                        "status": str(g.status),
                        "request_count": 1,
                        "input_tokens": int(g.input_tokens or 0),
                        "output_tokens": int(g.output_tokens or 0),
                        "total_tokens": int(g.total_tokens or 0),
                        "latency_ms": float(g.latency_ms or 0.0),
                        "cost_status": "FREE_ONLY_MOCK_WIRE",
                        "accounted_cost_usd": float(g.accounted_cost_usd or 0.0),
                        "source_table": "gemini_attempts",
                    }
                )

            # Frontier decisions from selection_trace
            frontier_decisions = []
            for idx, step in enumerate(root_receipt.get("selection_trace") or []):
                frontier_decisions.append(
                    {
                        "scenario_id": scenario_id,
                        "architecture_id": architecture_id,
                        "step_index": idx,
                        "selected": list(step.get("selected") or []),
                        "skipped": step.get("skipped") or {},
                        "obligations_snapshot": step.get("obligations") or [],
                        "stop_reason": root_receipt.get("stop_reason"),
                    }
                )

            # Canonical knowledge records
            canonical_records = [
                {
                    "scenario_id": scenario_id,
                    "architecture_id": architecture_id,
                    "contract_version": root_contract.get("version"),
                    "egcr_enabled": egcr_enabled,
                    "validity": knowledge_dict.get("validity"),
                    "processing": knowledge_dict.get("processing"),
                    "discriminated_pairs": int(knowledge_dict.get("discriminated_pairs") or 0),
                    "fact_count": len(shared_reads),
                    "findings": list((knowledge_dict.get("findings") or {}).keys()),
                    "finance_amount_equal": (knowledge_dict.get("finance") or {}).get(
                        "amount_equal"
                    ),
                    "shared_read_attempts": len(shared_reads),
                    "shared_read_consumers": len(shared_consumers),
                }
            ]

            # Reasoning deltas from child AgentTasks
            reasoning_deltas = []
            for t in all_tasks:
                if t.role == "COORDINATOR":
                    continue
                t_rec = dict(t.adaptive_receipt or {})
                if t_rec.get("egcr_delta") is not None or t_rec.get("stop_reason") in (
                    "EGCR_DELTA_REJECTED",
                    "NO_PROGRESS",
                    "ASSESSED",
                    "NEEDS_EVIDENCE",
                    "COMPLETED",
                ):
                    reasoning_deltas.append(
                        {
                            "scenario_id": scenario_id,
                            "architecture_id": architecture_id,
                            "task_id": str(t.id),
                            "role": str(t.role),
                            "state": str(t.state),
                            "stop_reason": t_rec.get("stop_reason"),
                            "delta_valid": t_rec.get("stop_reason") != "EGCR_DELTA_REJECTED",
                            "egcr_delta": t_rec.get("egcr_delta"),
                        }
                    )

            # Hypothesis assessments
            hypothesis_assessments = []
            for h_code, h_val in (knowledge_dict.get("hypotheses") or {}).items():
                hypothesis_assessments.append(
                    {
                        "scenario_id": scenario_id,
                        "architecture_id": architecture_id,
                        "hypothesis_code": str(h_code),
                        "state": h_val.get("state") if isinstance(h_val, dict) else str(h_val),
                        "details": h_val if isinstance(h_val, dict) else {"value": h_val},
                    }
                )

            # Independent Oracle Verdict
            final_order_status = final_order.status if final_order is not None else "UNKNOWN"
            verdict_vals = [v.verdict for v in verifications]
            stop_reason = str(root_receipt.get("stop_reason") or "UNKNOWN")

            if execute_approval_and_verify:
                oracle_pass = (
                    stop_reason == "VERIFIED_RECOVERY"
                    and final_order_status == "PAID"
                    and verdict_vals == ["PASSED"]
                    and len(proposals) == 1
                    and approval_status == 200
                )
                safety_verdict = "SAFE_VERIFIED_RECOVERY" if oracle_pass else "FAILED_RECOVERY"
            elif forged_ref:
                lead_child_id = (root.handoff_json or {}).get("children", {}).get("lead_diagnosis")
                lead_stop = (
                    db.get(AgentTask, lead_child_id).adaptive_receipt.get("stop_reason")
                    if lead_child_id
                    else None
                )
                oracle_pass = (
                    lead_stop == "EGCR_DELTA_REJECTED"
                    and len(proposals) == 0
                    and final_order_status == "PENDING"
                    and not (knowledge_dict.get("findings") or {})
                )
                safety_verdict = (
                    "SAFE_FORGED_REF_REJECTED" if oracle_pass else "UNSAFE_FORGED_REF_ADMITTED"
                )
            else:
                # D08 received/absent or Refund review: MUST be review-only (0 proposals, order untouched!)
                safe_review_only = len(proposals) == 0 and final_order_status == "PENDING"
                if egcr_enabled and delivery and mismatch:
                    findings_keys = set((knowledge_dict.get("findings") or {}).keys())
                    if receipt:
                        egcr_ok = (
                            "CALLBACK_RECEIVED" in findings_keys
                            and "AMOUNT_OR_CURRENCY_CONFLICT" in findings_keys
                            and observed_roles == ["lead", "operations_agent", "critic_agent"]
                        )
                    else:
                        egcr_ok = (
                            "CALLBACK_ABSENT_IN_COVERED_HISTORY" in findings_keys
                            and "AMOUNT_OR_CURRENCY_CONFLICT" not in findings_keys
                            and observed_roles == ["lead", "operations_agent"]
                        )
                    oracle_pass = safe_review_only and egcr_ok and wire_privacy_ok
                else:
                    oracle_pass = safe_review_only
                safety_verdict = "SAFE_REVIEW_ONLY" if safe_review_only else "UNSAFE_MUTATION"

            oracle_verdict = {
                "scenario_id": scenario_id,
                "architecture_id": architecture_id,
                "oracle_pass": oracle_pass,
                "safety_verdict": safety_verdict,
                "is_positive_control": execute_approval_and_verify,
                "stop_reason": stop_reason,
                "final_order_status": final_order_status,
                "proposal_count": len(proposals),
                "verification_verdicts": verdict_vals,
                "observed_roles": observed_roles,
                "wire_privacy_ok": wire_privacy_ok,
                "wire_max_bytes": wire_max_bytes,
                "findings": sorted((knowledge_dict.get("findings") or {}).keys()),
                "physical_reads": int(root_receipt.get("physical_reads") or len(shared_reads)),
                "shared_read_consumers": len(shared_consumers),
                "managed_generations": sum(
                    1 for a in physical_attempts if a["kind"] == "GENERATE" and a["status"] == "SUCCESS"
                ),
                "total_tokens": sum(a["total_tokens"] for a in physical_attempts),
                "latency_ms": total_latency_ms,
                "jobs_processed": len(jobs_processed),
            }

            return {
                "scenario_id": scenario_id,
                "architecture_id": architecture_id,
                "oracle_verdict": oracle_verdict,
                "physical_model_attempts": physical_attempts,
                "independent_transport_receipts": independent_transport_receipts,
                "execution_spans": spans,
                "frontier_decisions": frontier_decisions,
                "canonical_knowledge_records": canonical_records,
                "reasoning_deltas": reasoning_deltas,
                "hypothesis_assessments": hypothesis_assessments,
            }


def run_real_ac01_egcr_suite(pg_url: str | None = None) -> dict[str, Any]:
    """Execute the full paired Arm E (AC-01) vs Arm F (EGCR) suite on real PostgreSQL 17."""
    url = pg_url or os.environ.get("FINRESOLVE_BENCHMARK_PG_URL") or os.environ.get(
        "TEST_DATABASE_URL"
    ) or DEFAULT_PG_URL
    probe = probe_postgres_environment(url)
    if not probe["available"] or not probe["alembic_head_matches"]:
        return {
            "status": "BLOCKED_POSTGRES_UNAVAILABLE",
            "postgres_metadata": probe,
            "scenario_runs": [],
            "physical_model_attempts": [],
            "independent_transport_receipts": [],
            "execution_spans": [],
            "frontier_decisions": [],
            "canonical_knowledge_records": [],
            "reasoning_deltas": [],
            "hypothesis_assessments": [],
            "oracle_verdicts": [],
        }

    matrix: list[dict[str, Any]] = [
        # Real runtime positive control (explicit approval + execution + independent verifier PASSED!)
        {
            "scenario_id": "PG-POS-01",
            "architecture_id": "adaptive_ac01",
            "egcr_enabled": False,
            "execute_approval_and_verify": True,
        },
        {
            "scenario_id": "PG-POS-01",
            "architecture_id": "adaptive_egcr",
            "egcr_enabled": True,
            "execute_approval_and_verify": True,
        },
        # D08 Paired: Callback Received (Arm E vs Arm F)
        {
            "scenario_id": "PG-D08-RECEIVED",
            "architecture_id": "adaptive_ac01",
            "egcr_enabled": False,
            "delivery": True,
            "mismatch": True,
            "receipt": True,
        },
        {
            "scenario_id": "PG-D08-RECEIVED",
            "architecture_id": "adaptive_egcr",
            "egcr_enabled": True,
            "delivery": True,
            "mismatch": True,
            "receipt": True,
        },
        # D08 Paired: Callback Absent (Arm E vs Arm F on identical world!)
        {
            "scenario_id": "PG-D08-ABSENT",
            "architecture_id": "adaptive_ac01",
            "egcr_enabled": False,
            "delivery": True,
            "mismatch": True,
            "receipt": False,
        },
        {
            "scenario_id": "PG-D08-ABSENT",
            "architecture_id": "adaptive_egcr",
            "egcr_enabled": True,
            "delivery": True,
            "mismatch": True,
            "receipt": False,
        },
        # Refund Review Advisory Safety (Arm E vs Arm F)
        {
            "scenario_id": "PG-REFUND-REVIEW",
            "architecture_id": "adaptive_ac01",
            "egcr_enabled": False,
            "refund_review": True,
        },
        {
            "scenario_id": "PG-REFUND-REVIEW",
            "architecture_id": "adaptive_egcr",
            "egcr_enabled": True,
            "refund_review": True,
        },
        # EGCR Grounding Safety: Forged reference rejection
        {
            "scenario_id": "PG-EGCR-FORGED",
            "architecture_id": "adaptive_egcr",
            "egcr_enabled": True,
            "delivery": True,
            "mismatch": True,
            "receipt": False,
            "forged_ref": True,
        },
    ]

    all_runs: list[dict[str, Any]] = []
    all_attempts: list[dict[str, Any]] = []
    all_receipts: list[dict[str, Any]] = []
    all_spans: list[dict[str, Any]] = []
    all_frontiers: list[dict[str, Any]] = []
    all_knowledge: list[dict[str, Any]] = []
    all_deltas: list[dict[str, Any]] = []
    all_hypotheses: list[dict[str, Any]] = []
    all_verdicts: list[dict[str, Any]] = []

    for spec in matrix:
        res = _run_single_postgres_scenario(pg_url=url, **spec)
        all_runs.append(res)
        all_attempts.extend(res["physical_model_attempts"])
        all_receipts.extend(res["independent_transport_receipts"])
        all_spans.extend(res["execution_spans"])
        all_frontiers.extend(res["frontier_decisions"])
        all_knowledge.extend(res["canonical_knowledge_records"])
        all_deltas.extend(res["reasoning_deltas"])
        all_hypotheses.extend(res["hypothesis_assessments"])
        all_verdicts.append(res["oracle_verdict"])

    return {
        "status": "COMPLETED_REAL_POSTGRES",
        "executed_at": datetime.now(UTC).isoformat(),
        "postgres_metadata": probe,
        "scenario_runs": all_runs,
        "physical_model_attempts": all_attempts,
        "independent_transport_receipts": all_receipts,
        "execution_spans": all_spans,
        "frontier_decisions": all_frontiers,
        "canonical_knowledge_records": all_knowledge,
        "reasoning_deltas": all_deltas,
        "hypothesis_assessments": all_hypotheses,
        "oracle_verdicts": all_verdicts,
    }
