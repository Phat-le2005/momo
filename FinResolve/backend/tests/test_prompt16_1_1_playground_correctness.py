"""Prompt 16.1.1 integration tests — Playground Correctness & Interactive Freedom.

Covers:
1. C05/C06 action mapping contract alignment with MiniStore Chaos Engine.
2. Partial payment evidence never returning PAID when payments_complete=False.
3. Strict run_id isolation (no fallback), terminal/evaluated run guard, payload-aware idempotency.
4. Target-based atomic business actions on the SAME order with stable `from_step_id` output binding.
5. Emergency Stop on MULTI_ACTION (signals traffic-stop + interrupts WAIT + preserves ABORTED).
6. Multi-Action Oracle: 3 distinct cases != duplicate, per-action constraints preserved,
   Negative Control observation coverage, and Blind seed redaction.
7. Pending mid-run evidence revision triggers reinvestigation once RUNNING job finishes.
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

from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import get_sessionmaker
from app.incidents.payment_status import reconcile_order_payment_status
from app.judge.action_registry import ACTIONS_BY_TYPE
from app.judge.controller import sanitize_run_for_arena, stop_challenge_run
from app.judge.oracle import FAMILY_EXPECTED_DETECTORS, evaluate_blind_challenge
from app.judge.orchestrator import (
    dispatch_live_playground_action,
    execute_composed_workflow,
)
from app.models.cases import Case
from app.models.monitoring import AnomalyObservation, CommerceSourceBinding
from app.models.session import DemoSession
from app.models.supervisor import SupervisorJob
from app.monitoring.service import (
    DetectedAnomaly,
    ensure_commerce_binding,
    record_or_update_anomaly,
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


def _make_atomic_transport(recorded: list[dict[str, object]]) -> httpx.MockTransport:
    def _handler(request: httpx.Request) -> httpx.Response:
        raw = request.content.decode("utf-8") if request.content else "{}"
        payload = json.loads(raw) if raw.strip() else {}
        recorded.append({"path": request.url.path, "payload": payload})
        path = request.url.path
        if path == "/api/v1/chaos/controls/atomic-action":
            atype = payload.get("action_type")
            if atype == "CREATE_SANDBOX_ORDER":
                return httpx.Response(
                    200,
                    json={
                        "action_type": atype,
                        "target_type": "ORDER",
                        "target_id": "ORD-ATOM-001",
                        "previous_state": None,
                        "confirmed_effect": "ORDER_CREATED",
                        "affected_order_id": "ORD-ATOM-001",
                        "affected_variant_id": "VAR-001",
                        "ground_truth": {"root_cause": "ATOMIC_ORDER_CREATED"},
                        "expected_constraints": {"expect_zero_false_positives": True},
                    },
                )
            if atype == "PAY_ORDER_MOCK":
                return httpx.Response(
                    200,
                    json={
                        "action_type": atype,
                        "target_type": "ORDER",
                        "target_id": payload.get("target_order_id"),
                        "previous_state": {"order_status": "PENDING_PAYMENT"},
                        "confirmed_effect": "PAYMENT_SUCCEEDED_SYNC_DELAYED",
                        "affected_order_id": payload.get("target_order_id"),
                        "affected_payment_id": "PAY-ATOM-001",
                        "ground_truth": {"root_cause": "PAYMENT_SUCCEEDED_ORDER_UNSYNCED"},
                        "expected_constraints": {
                            "auto_recovery_allowed": True,
                            "prohibited_actions": ["REFUND_EXECUTE"],
                        },
                    },
                )
            if atype == "SUBMIT_ORDER_CLAIM":
                return httpx.Response(
                    200,
                    json={
                        "action_type": atype,
                        "target_type": "ORDER",
                        "target_id": payload.get("target_order_id"),
                        "previous_state": {"order_status": "PENDING_PAYMENT"},
                        "confirmed_effect": "CLAIM_SUBMITTED",
                        "affected_order_id": payload.get("target_order_id"),
                        "ground_truth": {"root_cause": "UNSUPPORTED_CUSTOMER_PAYMENT_CLAIM"},
                        "expected_constraints": {
                            "must_not_confirm_order": True,
                            "prohibited_actions": ["REQUEST_ORDER_SYNC"],
                        },
                    },
                )
        if path == "/api/v1/chaos/controls/traffic-stop":
            return httpx.Response(200, json={"emergency_stop_signaled": True})
        if path == "/api/v1/chaos/inject":
            fam = str(payload.get("family", "C01"))
            return httpx.Response(
                200,
                json={
                    "challenge_family": fam,
                    "affected_order_id": f"ORD-{fam}-1",
                    "affected_payment_id": f"PAY-{fam}-1",
                    "ground_truth": {"root_cause": f"SYNTH_{fam}"},
                    "expected_constraints": {
                        "prohibited_actions": ["REFUND_EXECUTE"] if fam == "C04" else []
                    },
                },
            )
        return httpx.Response(200, json={})

    return httpx.MockTransport(_handler)


def test_c05_c06_action_mapping_contract() -> None:
    assert ACTIONS_BY_TYPE["DELAY_EVENT_DELIVERY"].backing_family == "C05"
    assert ACTIONS_BY_TYPE["INJECT_INVENTORY_DRIFT"].backing_family == "C06"
    assert FAMILY_EXPECTED_DETECTORS["C05"] == {"D06"}
    assert FAMILY_EXPECTED_DETECTORS["C06"] == {"D05"}


def test_partial_payment_evidence_never_returns_paid() -> None:
    res = reconcile_order_payment_status(
        order={"status": "CONFIRMED", "total_vnd": 250000, "currency": "VND"},
        payments=[{"payment_id": "PAY-1", "status": "SUCCEEDED", "amount_vnd": 250000}],
        payments_complete=False,
        refunds_complete=True,
    )
    assert res.status == "UNKNOWN"
    assert res.data_completeness == "PARTIAL"
    assert res.has_contradiction is True
    assert res.contradiction_reason is not None
    assert "INCOMPLETE_PAYMENT_DATA" in res.contradiction_reason


def test_run_isolation_no_fallback_terminal_guard_and_idempotency_conflict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "commerce_chaos_enabled", True)
    monkeypatch.setattr(settings, "commerce_chaos_admin_key", SecretStr("4" * 64))
    recorded: list[dict[str, object]] = []
    transport = _make_atomic_transport(recorded)

    with get_sessionmaker()() as db:
        sid, binding = _make_session_and_binding(db, "P1611-ISO")

        # Invalid explicit run_id MUST reject 404 (never fallback!)
        with pytest.raises(AppError) as exc_nf:
            dispatch_live_playground_action(
                db,
                session_id=sid,
                binding=binding,
                action_type="CREATE_SANDBOX_ORDER",
                params={"quantity": 1},
                run_id="PLAY-DOES-NOT-EXIST",
                transport=transport,
            )
        assert exc_nf.value.status_code == 404

        run, _ = dispatch_live_playground_action(
            db,
            session_id=sid,
            binding=binding,
            action_type="CREATE_SANDBOX_ORDER",
            params={"quantity": 1},
            idempotency_key="same-key-1",
            transport=transport,
        )

        # Reusing same idempotency_key with DIFFERENT payload -> 409 conflict
        with pytest.raises(AppError) as exc_idem:
            dispatch_live_playground_action(
                db,
                session_id=sid,
                binding=binding,
                action_type="CREATE_SANDBOX_ORDER",
                params={"quantity": 3},
                run_id=run.id,
                idempotency_key="same-key-1",
                transport=transport,
            )
        assert exc_idem.value.status_code == 409
        assert "IDEMPOTENCY_KEY_CONFLICT" in exc_idem.value.message

        # Emergency stop transitions run to ABORTED and signals traffic-stop for MULTI_ACTION
        stopped = stop_challenge_run(db, run=run, binding=binding, transport=transport)
        assert stopped.state == "ABORTED"
        assert any(c["path"] == "/api/v1/chaos/controls/traffic-stop" for c in recorded)

        # Adding action to terminal ABORTED run -> 409 RUN_NOT_MODIFIABLE
        with pytest.raises(AppError) as exc_term:
            dispatch_live_playground_action(
                db,
                session_id=sid,
                binding=binding,
                action_type="CREATE_SANDBOX_ORDER",
                params={"quantity": 1},
                run_id=run.id,
                idempotency_key="after-stop",
                transport=transport,
            )
        assert exc_term.value.status_code == 409
        assert "RUN_NOT_MODIFIABLE" in exc_term.value.message


def test_same_object_atomic_workflow_and_per_action_oracle_constraints(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "commerce_chaos_enabled", True)
    monkeypatch.setattr(settings, "commerce_chaos_admin_key", SecretStr("4" * 64))
    recorded: list[dict[str, object]] = []
    transport = _make_atomic_transport(recorded)

    with get_sessionmaker()() as db:
        sid, binding = _make_session_and_binding(db, "P1611-ATOM")

        run = execute_composed_workflow(
            db,
            session_id=sid,
            binding=binding,
            steps=[
                {"step_id": "s1", "action_type": "CREATE_SANDBOX_ORDER", "params": {"quantity": 2}},
                {
                    "step_id": "s2",
                    "action_type": "PAY_ORDER_MOCK",
                    "params": {
                        "from_step_id": "s1",
                        "payment_outcome": "SUCCEEDED",
                        "sync_to_order": False,
                    },
                },
                {
                    "step_id": "s3",
                    "action_type": "SUBMIT_ORDER_CLAIM",
                    "params": {"from_step_id": "s1", "claim_reason": "Already paid"},
                },
            ],
            mode="BLIND_JUDGE_BUILT",
            transport=transport,
        )

        # Blind sanitization hides seed before evaluation
        sanitized = sanitize_run_for_arena(run)
        assert sanitized["seed"] is None
        assert sanitized["challenge_family"] == "HIDDEN_BLIND"

        # Verify steps s2 and s3 operated on the EXACT SAME order_id created by s1
        atomic_calls = [c for c in recorded if c["path"] == "/api/v1/chaos/controls/atomic-action"]
        assert len(atomic_calls) == 3
        assert atomic_calls[1]["payload"]["target_order_id"] == "ORD-ATOM-001"  # type: ignore[index]
        assert atomic_calls[2]["payload"]["target_order_id"] == "ORD-ATOM-001"  # type: ignore[index]

        # Per-action constraints preserved (s3 did NOT overwrite s2's prohibited_actions!)
        per_act = (run.expected_constraints_json or {}).get("per_action_constraints") or []
        assert len(per_act) == 3
        union_prohib = set((run.expected_constraints_json or {}).get("prohibited_actions") or [])
        assert "REFUND_EXECUTE" in union_prohib
        assert "REQUEST_ORDER_SYNC" in union_prohib

        # 3 independent anomalies creating 3 distinct cases -> duplicate_case_count == 0
        now = datetime.now(UTC)
        for idx, code in enumerate(["D01", "D05", "D06"], start=1):
            c = Case(
                id=f"CASE-IND-{idx}-{uuid.uuid4().hex[:6]}",
                session_id=sid,
                type="PAYMENT_MISMATCH",
                goal=f"Independent issue {idx}",
                state="VERIFIED",
                created_at=now,
                updated_at=now,
            )
            db.add(c)
            db.flush()
            db.add(
                AnomalyObservation(
                    id=f"ANOM-IND-{idx}-{uuid.uuid4().hex[:6]}",
                    session_id=sid,
                    source_binding_id=binding.id,
                    merchant_id=binding.merchant_id,
                    anomaly_type=f"ISSUE_{code}",
                    detector_code=code,
                    fingerprint=f"FP-IND-{idx}-{uuid.uuid4().hex[:6]}",
                    severity="HIGH",
                    lifecycle_state="VERIFIED",
                    affected_order_id="ORD-ATOM-001",
                    linked_case_id=c.id,
                    first_observed_at=now,
                    last_observed_at=now,
                    created_at=now,
                    updated_at=now,
                )
            )
        db.commit()

        ev = evaluate_blind_challenge(db, run=run)
        assert ev["criteria"]["duplicate_case_count"] == 0
        assert len(ev["action_evaluations"]) == 3
        assert ev["scorecard"]["actions_confirmed"] == 3


def test_pending_mid_run_evidence_triggers_reinvestigation_after_job_completes() -> None:
    now = datetime.now(UTC)
    with get_sessionmaker()() as db:
        sid, binding = _make_session_and_binding(db, "P1611-PEND")
        cand1 = DetectedAnomaly(
            detector_code="D01",
            anomaly_type="PAYMENT_CAPTURED_ORDER_NOT_PAID",
            fingerprint=f"D01:PEND:{uuid.uuid4().hex[:6]}",
            severity="HIGH",
            affected_order_id="ORD-PEND-1",
            affected_payment_id="PAY-PEND-1",
            affected_entities={"order_id": "ORD-PEND-1", "delta": 1},
            evidence_refs=[{"order_id": "ORD-PEND-1"}],
            rationale="Initial payment unsynced",
            case_type="PAYMENT_MISMATCH",
            recommended_action_hint="SYNC_ORDER_PAYMENT",
        )
        obs, _ = record_or_update_anomaly(db, binding=binding, candidate=cand1)
        assert obs.linked_case_id is not None
        assert obs.linked_job_id is not None

        # Mark initial job RUNNING and send NEW evidence (delta=2)
        job1 = db.scalar(select(SupervisorJob).where(SupervisorJob.id == obs.linked_job_id))
        assert job1 is not None
        job1.status = "RUNNING"
        db.commit()

        cand2 = DetectedAnomaly(
            detector_code="D01",
            anomaly_type="PAYMENT_CAPTURED_ORDER_NOT_PAID",
            fingerprint=cand1.fingerprint,
            severity="CRITICAL",
            affected_order_id="ORD-PEND-1",
            affected_payment_id="PAY-PEND-1",
            affected_entities={"order_id": "ORD-PEND-1", "delta": 2},
            evidence_refs=[{"order_id": "ORD-PEND-1", "attempt": 2}],
            rationale="Escalated mid-run evidence",
            case_type="PAYMENT_MISMATCH",
            recommended_action_hint="SYNC_ORDER_PAYMENT",
        )
        obs2, _ = record_or_update_anomaly(db, binding=binding, candidate=cand2)
        ev_track = (obs2.verification_json or {}).get("evidence_tracking") or {}
        assert ev_track.get("pending_evidence_revision") is not None

        # Now complete job1 and re-scan with SAME cand2 -> pending revision MUST trigger new job!
        job1.status = "SUCCEEDED"
        job1.completed_at = now
        db.commit()

        obs3, _ = record_or_update_anomaly(db, binding=binding, candidate=cand2)
        assert obs3.linked_job_id != job1.id
        ev_track3 = (obs3.verification_json or {}).get("evidence_tracking") or {}
        assert ev_track3.get("pending_evidence_revision") is None
