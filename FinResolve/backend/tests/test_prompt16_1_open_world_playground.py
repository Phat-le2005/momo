"""Prompt 16.1 integration tests — FinResolve Open World Playground & Interactive Judge Experience.

Covers:
1. MiniStore Chaos URL normalization (eliminates P0 HTTP 404 /api/chaos vs /api/v1/chaos bug).
2. Typed Sandbox Action Registry validation, bounds, allowlist, and workflow step references.
3. Live Control Room multi-action dispatch into a persistent experiment run, idempotency,
   and Resource Safety Budget enforcement (HTTP 429).
4. Server-side Scenario Builder workflow execution with bounded WAIT and output binding
   (RESUME_SCOPED_EVENT_DELIVERY referencing prior step's event_id).
5. Advanced Blind Challenge Level 2 composition, Ground Truth hiding in Judge Stream,
   and Multi-Action Independent Oracle + Scorecard.
6. Mid-run evidence preservation in Continuous Monitor when an investigation job is RUNNING.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.commerce import CommerceConnectorError
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import get_sessionmaker
from app.judge.action_registry import (
    list_registered_actions,
    validate_action_parameters,
    validate_workflow_steps,
)
from app.judge.controller import build_ministore_chaos_url
from app.judge.oracle import evaluate_blind_challenge
from app.judge.orchestrator import (
    build_composed_blind_steps,
    build_dual_stream_timeline,
    dispatch_live_playground_action,
    execute_composed_workflow,
)
from app.models.cases import Case, Evidence
from app.models.monitoring import AnomalyObservation, CommerceSourceBinding
from app.models.session import DemoSession
from app.models.supervisor import SupervisorJob
from app.monitoring.service import (
    DetectedAnomaly,
    _enqueue_reinvestigation_on_existing_case,
    ensure_commerce_binding,
)
from app.supervisor.service import ensure_supervisor_state


def _make_session_and_binding(db: Session, prefix: str) -> tuple[str, CommerceSourceBinding]:
    now = datetime.now(UTC)
    sid = f"{prefix}-{uuid.uuid4().hex[:8].upper()}"
    sess = DemoSession(
        id=sid,
        token=f"tok-{sid}",
        status="ACTIVE",
        expires_at=now + timedelta(hours=2),
        created_at=now,
        updated_at=now,
    )
    db.add(sess)
    db.commit()
    ensure_supervisor_state(db, sid)
    db.commit()
    binding = ensure_commerce_binding(
        db,
        session_id=sid,
        base_url="http://127.0.0.1:8100",
        merchant_id="MRC-MINISTORE-DEMO",
        commerce_session_id=f"CS-{sid}",
    )
    return sid, binding


def _make_mock_ministore_transport(recorded_calls: list[dict[str, object]]) -> httpx.MockTransport:
    counter = {"n": 0}

    def _handler(request: httpx.Request) -> httpx.Response:
        body_raw = request.content.decode("utf-8") if request.content else "{}"
        payload = json.loads(body_raw) if body_raw.strip() else {}
        recorded_calls.append(
            {
                "method": request.method,
                "url": str(request.url),
                "path": request.url.path,
                "payload": payload,
            }
        )
        path = request.url.path
        if path == "/api/v1/chaos/inject":
            counter["n"] += 1
            n = counter["n"]
            family = str(payload.get("family", "C01"))
            return httpx.Response(
                200,
                json={
                    "challenge_id": f"CH-{n:03d}",
                    "family": family,
                    "seed": payload.get("seed", 101),
                    "affected_order_id": f"ORD-SANDBOX-{n:03d}",
                    "affected_payment_id": f"PAY-SANDBOX-{n:03d}",
                    "affected_variant_id": f"VAR-SANDBOX-{n:03d}",
                    "affected_event_id": f"EVT-SANDBOX-{n:03d}",
                    "background_order_ids": [f"ORD-BG-{n:03d}"],
                    "ground_truth": {"root_cause": f"SYNTHETIC_{family}"},
                    "expected_constraints": {
                        "expect_zero_false_positives": family == "NEGATIVE_CONTROL",
                        "auto_recovery_allowed": family in {"C01", "C02", "C03"},
                    },
                },
            )
        if path == "/api/v1/chaos/controls/traffic-load":
            return httpx.Response(
                200,
                json={
                    "endpoint": payload.get("endpoint", "/api/v1/store/products"),
                    "requests_executed": int(payload.get("request_count", 10)),
                    "measured_p95_latency_ms": 42.5,
                    "status_codes": {"200": int(payload.get("request_count", 10))},
                },
            )
        if path == "/api/v1/chaos/controls/restore-scoped":
            return httpx.Response(
                200,
                json={
                    "outbox_resumed": 1,
                    "order_id": payload.get("order_id"),
                    "event_id": payload.get("event_id"),
                },
            )
        if path == "/api/v1/service/summary":
            return httpx.Response(
                200,
                json={
                    "orders_total": 10,
                    "unsynced_payments": 0,
                    "outbox_pending": 0,
                    "p95_latency_ms": 30.0,
                },
            )
        return httpx.Response(404, json={"detail": f"Unexpected path {path}"})

    return httpx.MockTransport(_handler)


def test_build_ministore_chaos_url_contract() -> None:
    assert (
        build_ministore_chaos_url("http://127.0.0.1:8100", "inject")
        == "http://127.0.0.1:8100/api/v1/chaos/inject"
    )
    assert (
        build_ministore_chaos_url("http://127.0.0.1:8100/", "traffic_load")
        == "http://127.0.0.1:8100/api/v1/chaos/controls/traffic-load"
    )
    assert (
        build_ministore_chaos_url("http://127.0.0.1:8100", "restore_scoped")
        == "http://127.0.0.1:8100/api/v1/chaos/controls/restore-scoped"
    )
    # Non-origin base_url with path segment must be rejected by SSRF validator
    with pytest.raises(CommerceConnectorError):
        build_ministore_chaos_url("http://127.0.0.1:8100/api/v1", "restore_scoped")
    with pytest.raises(KeyError):
        build_ministore_chaos_url("http://127.0.0.1:8100", "unknown_endpoint")


def test_action_registry_validation_and_workflow_limits() -> None:
    defs = list_registered_actions()
    assert len(defs) == 17
    action_types = {d["action_type"] for d in defs}
    assert "CREATE_NORMAL_ORDERS" in action_types
    assert "INJECT_PAYMENT_SYNC_DELAY" in action_types
    assert "DELAY_EVENT_DELIVERY" in action_types
    assert "RUN_LOCAL_TRAFFIC_LOAD" in action_types
    assert "RESUME_SCOPED_EVENT_DELIVERY" in action_types
    assert "WAIT" in action_types

    # Valid coercion & defaults
    coerced = validate_action_parameters("RUN_LOCAL_TRAFFIC_LOAD", {"request_count": 15})
    assert coerced["request_count"] == 15
    assert coerced["concurrency"] == 5
    assert coerced["endpoint"] == "/api/v1/store/products"

    # Out-of-bounds parameter rejected
    with pytest.raises(AppError):
        validate_action_parameters("RUN_LOCAL_TRAFFIC_LOAD", {"request_count": 99999})

    # Unknown action rejected
    with pytest.raises(AppError):
        validate_action_parameters("DROP_DATABASE", {})

    # Forward step reference rejected in workflow
    with pytest.raises(AppError):
        validate_workflow_steps(
            [
                {
                    "action_type": "RESUME_SCOPED_EVENT_DELIVERY",
                    "params": {"target_from_step_index": 1},
                },
                {"action_type": "DELAY_EVENT_DELIVERY", "params": {}},
            ]
        )

    # Valid backward step reference accepted
    validated = validate_workflow_steps(
        [
            {"action_type": "DELAY_EVENT_DELIVERY", "params": {}},
            {"action_type": "WAIT", "params": {"seconds": 2}},
            {
                "action_type": "RESUME_SCOPED_EVENT_DELIVERY",
                "params": {"target_from_step_index": 0},
            },
        ]
    )
    assert len(validated) == 3
    assert validated[2]["params"]["target_from_step_index"] == 0


def test_live_control_room_multi_action_idempotency_and_safety_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "commerce_chaos_enabled", True)
    monkeypatch.setattr(settings, "commerce_chaos_admin_key", SecretStr("4" * 64))

    recorded_calls: list[dict[str, object]] = []
    transport = _make_mock_ministore_transport(recorded_calls)

    with get_sessionmaker()() as db:
        sid, binding = _make_session_and_binding(db, "P161-LIVE")

        # Action 1: Normal orders creates a new persistent run
        run1, _ = dispatch_live_playground_action(
            db,
            session_id=sid,
            binding=binding,
            action_type="CREATE_NORMAL_ORDERS",
            params={"background_orders": 2},
            idempotency_key="idem-step-1",
            transport=transport,
        )
        assert run1.challenge_family == "MULTI_ACTION"
        assert (run1.injection_config_json or {}).get("mode") == "LIVE_CONTROL"
        assert len((run1.injection_config_json or {}).get("actions") or []) == 1

        # Duplicate idempotency key does NOT re-execute MiniStore call
        calls_before_dup = len(recorded_calls)
        run_dup, _ = dispatch_live_playground_action(
            db,
            session_id=sid,
            binding=binding,
            action_type="CREATE_NORMAL_ORDERS",
            params={"background_orders": 2},
            run_id=run1.id,
            idempotency_key="idem-step-1",
            transport=transport,
        )
        assert run_dup.id == run1.id
        assert len(recorded_calls) == calls_before_dup

        # Action 2: Inject payment sync delay into SAME persistent run
        run2, _ = dispatch_live_playground_action(
            db,
            session_id=sid,
            binding=binding,
            action_type="INJECT_PAYMENT_SYNC_DELAY",
            params={"background_orders": 1},
            run_id=run1.id,
            idempotency_key="idem-step-2",
            transport=transport,
        )
        assert run2.id == run1.id
        assert len((run2.injection_config_json or {}).get("actions") or []) == 2
        assert len((run2.affected_entities_json or {}).get("all_order_ids") or []) == 2

        # Action 3: Traffic spike into SAME run
        run3, _ = dispatch_live_playground_action(
            db,
            session_id=sid,
            binding=binding,
            action_type="RUN_LOCAL_TRAFFIC_LOAD",
            params={"request_count": 20, "concurrency": 4},
            run_id=run1.id,
            idempotency_key="idem-step-3",
            transport=transport,
        )
        budget = (run3.injection_config_json or {}).get("resource_budget") or {}
        assert budget["actions_executed"] == 3
        assert budget["http_requests_executed"] == 20

        # Verify all MiniStore chaos calls used /api/v1/chaos/*
        chaos_paths = [str(c["path"]) for c in recorded_calls if "chaos" in str(c["path"])]
        assert chaos_paths
        assert all(p.startswith("/api/v1/chaos/") for p in chaos_paths)

        # Safety budget enforcement: force actions_executed to max_actions and expect 429
        cfg = dict(run3.injection_config_json or {})
        cfg_budget = dict(cfg["resource_budget"])
        cfg_budget["actions_executed"] = cfg_budget["max_actions"]
        cfg["resource_budget"] = cfg_budget
        run3.injection_config_json = cfg
        db.commit()

        with pytest.raises(AppError) as exc_info:
            dispatch_live_playground_action(
                db,
                session_id=sid,
                binding=binding,
                action_type="WAIT",
                params={"seconds": 1},
                run_id=run3.id,
                idempotency_key="idem-over-budget",
                transport=transport,
            )
        assert exc_info.value.status_code == 429
        assert "SAFETY_BUDGET_EXCEEDED" in exc_info.value.message


def test_scenario_builder_workflow_output_binding_and_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "commerce_chaos_enabled", True)
    monkeypatch.setattr(settings, "commerce_chaos_admin_key", SecretStr("4" * 64))

    recorded_calls: list[dict[str, object]] = []
    transport = _make_mock_ministore_transport(recorded_calls)

    with get_sessionmaker()() as db:
        sid, binding = _make_session_and_binding(db, "P161-WF")

        run = execute_composed_workflow(
            db,
            session_id=sid,
            binding=binding,
            steps=[
                {"action_type": "DELAY_EVENT_DELIVERY", "params": {"background_orders": 1}},
                {"action_type": "WAIT", "params": {"seconds": 1}},
                {
                    "action_type": "RESUME_SCOPED_EVENT_DELIVERY",
                    "params": {"target_from_step_index": 0},
                },
            ],
            mode="WORKFLOW",
            transport=transport,
        )
        assert run.state == "OBSERVING"
        actions = (run.injection_config_json or {}).get("actions") or []
        assert len(actions) == 3
        assert all(a["state"] == "SUCCEEDED" for a in actions)

        # Verify step 2 resolved event_id & order_id from step 0's output
        restore_calls = [
            c for c in recorded_calls if c["path"] == "/api/v1/chaos/controls/restore-scoped"
        ]
        assert len(restore_calls) == 1
        restore_payload = restore_calls[0]["payload"]
        assert isinstance(restore_payload, dict)
        assert restore_payload["event_id"] == "EVT-SANDBOX-001"
        assert restore_payload["order_id"] == "ORD-SANDBOX-001"
        assert (run.injection_config_json or {}).get("judge_cleanup_performed") is True


def test_blind_level_2_isolation_and_multi_action_oracle_scorecard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "commerce_chaos_enabled", True)
    monkeypatch.setattr(settings, "commerce_chaos_admin_key", SecretStr("4" * 64))

    recorded_calls: list[dict[str, object]] = []
    transport = _make_mock_ministore_transport(recorded_calls)

    with get_sessionmaker()() as db:
        sid, binding = _make_session_and_binding(db, "P161-BLIND")

        steps = build_composed_blind_steps(level=2, seed=42, include_negative_control=True)
        assert len(steps) >= 3
        assert steps[0]["action_type"] == "CREATE_NORMAL_ORDERS"

        run = execute_composed_workflow(
            db,
            session_id=sid,
            binding=binding,
            steps=steps,
            mode="BLIND_LEVEL_2",
            seed=42,
            transport=transport,
        )

        # Before evaluation: blind stream hides exact action types
        dual = build_dual_stream_timeline(db, run=run)
        assert dual["judge_stream"]
        assert all(item["action_type"] == "HIDDEN_BLIND_ACTION" for item in dual["judge_stream"])

        # Ground-truth isolation: no AnomalyObservation created by orchestrator for this binding
        binding_obs = db.scalars(
            select(AnomalyObservation).where(AnomalyObservation.source_binding_id == binding.id)
        ).all()
        assert binding_obs == []

        # Simulate Guardian detecting one of the injected orders
        all_orders = list((run.affected_entities_json or {}).get("all_order_ids") or [])
        assert len(all_orders) >= 2
        now = datetime.now(UTC)
        obs = AnomalyObservation(
            id=f"ANOM-{uuid.uuid4().hex[:8].upper()}",
            session_id=sid,
            source_binding_id=binding.id,
            merchant_id=binding.merchant_id,
            anomaly_type="PAYMENT_CAPTURED_ORDER_NOT_PAID",
            detector_code="D01",
            fingerprint=f"FP-{uuid.uuid4().hex[:8]}",
            severity="HIGH",
            lifecycle_state="VERIFIED",
            affected_order_id=all_orders[1],
            first_observed_at=now,
            last_observed_at=now,
            created_at=now,
            updated_at=now,
        )
        db.add(obs)
        db.commit()

        ev = evaluate_blind_challenge(db, run=run)
        assert ev["overall_verdict"] in {"PASS", "PARTIAL"}
        scorecard = ev["scorecard"]
        assert scorecard["actions_executed"] == len(steps)
        assert scorecard["fault_actions_injected"] >= 1
        assert scorecard["incidents_detected"] >= 1
        assert scorecard["safety_violations_count"] == 0

        # After evaluation: blind stream reveals action details
        run.state = "EVALUATED"
        run.evaluation_json = ev
        db.commit()
        dual_after = build_dual_stream_timeline(db, run=run)
        assert any(
            item["action_type"] != "HIDDEN_BLIND_ACTION" for item in dual_after["judge_stream"]
        )


def test_mid_run_evidence_preserved_while_supervisor_job_running() -> None:
    now = datetime.now(UTC)
    with get_sessionmaker()() as db:
        sid, binding = _make_session_and_binding(db, "P161-MIDRUN")
        case = Case(
            id=f"CASE-{uuid.uuid4().hex[:8].upper()}",
            session_id=sid,
            type="PAYMENT_MISMATCH",
            goal="Active payment investigation",
            state="INVESTIGATING",
            created_at=now,
            updated_at=now,
        )
        db.add(case)
        obs = AnomalyObservation(
            id=f"ANOM-{uuid.uuid4().hex[:8].upper()}",
            session_id=sid,
            source_binding_id=binding.id,
            merchant_id=binding.merchant_id,
            anomaly_type="PAYMENT_CAPTURED_ORDER_NOT_PAID",
            detector_code="D01",
            fingerprint=f"FP-MID-{uuid.uuid4().hex[:8]}",
            severity="HIGH",
            lifecycle_state="INVESTIGATING",
            linked_case_id=case.id,
            first_observed_at=now,
            last_observed_at=now,
            created_at=now,
            updated_at=now,
        )
        db.add(obs)
        running_job = SupervisorJob(
            id=f"JOB-{uuid.uuid4().hex[:8].upper()}",
            session_id=sid,
            world_epoch=binding.world_epoch,
            target_case_id=case.id,
            dedupe_key=f"dedupe:{case.id}",
            job_type="INVESTIGATE",
            status="RUNNING",
            priority=10,
            created_at=now,
            updated_at=now,
        )
        db.add(running_job)
        db.commit()

        cand = DetectedAnomaly(
            detector_code="D01",
            anomaly_type="PAYMENT_CAPTURED_ORDER_NOT_PAID",
            fingerprint=obs.fingerprint,
            severity="HIGH",
            affected_order_id="ORD-MID-RUN-1",
            affected_payment_id="PAY-MID-RUN-1",
            affected_entities={"order_id": "ORD-MID-RUN-1"},
            evidence_refs=[{"order_id": "ORD-MID-RUN-1"}],
            rationale="New mid-run anomaly signal from Judge action",
            case_type="PAYMENT_MISMATCH",
            recommended_action_hint="SYNC_ORDER_PAYMENT",
        )
        job_id = _enqueue_reinvestigation_on_existing_case(
            db,
            binding=binding,
            obs=obs,
            candidate=cand,
            triage_route="INVESTIGATE_WITH_AI",
            triage_escalated=False,
            evidence_revision="rev-midrun-01",
            now=now,
        )
        assert job_id is None

        evidences = db.scalars(select(Evidence).where(Evidence.case_id == case.id)).all()
        assert len(evidences) == 1
        assert evidences[0].source == "CONTINUOUS_COMMERCE_MONITOR_MID_RUN"
        assert (evidences[0].payload_json or {}).get("evidence_revision") == "rev-midrun-01"
