"""Prompt 16 Integration Tests: Challenge Controller, Isolation, Lifecycle & Independent Oracle."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import get_sessionmaker
from app.judge.controller import (
    cleanup_challenge_run_scoped,
    sanitize_run_for_arena,
    start_source_level_challenge,
    stop_challenge_run,
)
from app.judge.oracle import evaluate_blind_challenge
from app.models.cases import Case
from app.models.monitoring import AnomalyObservation
from app.models.session import DemoSession
from app.monitoring.service import ensure_commerce_binding
from app.supervisor.service import ensure_supervisor_state


def _make_session(db: Any, sid: str) -> DemoSession:
    now = datetime.now(UTC)
    sess = DemoSession(
        id=sid,
        token=f"tok-{sid}",
        status="ACTIVE",
        max_cases=50,
        expires_at=now + timedelta(hours=2),
        created_at=now,
        updated_at=now,
    )
    db.add(sess)
    db.commit()
    ensure_supervisor_state(db, sid)
    db.commit()
    return sess


def test_challenge_controller_source_injection_idempotency_blind_isolation_and_conflict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Prove source-level injection calls MiniStore, creates 0 AI Cases, hides blind truth."""
    settings = get_settings()
    monkeypatch.setattr(settings, "commerce_chaos_enabled", True)
    monkeypatch.setattr(settings, "commerce_chaos_admin_key", SecretStr("chaos-secret-test"))

    calls = {"inject": 0}

    def chaos_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/chaos/inject":
            assert request.headers.get("X-Chaos-Admin-Key") == "chaos-secret-test"
            calls["inject"] += 1
            return httpx.Response(
                200,
                json={
                    "challenge_family": "C01",
                    "seed": 77,
                    "merchant_id": "M-P16",
                    "commerce_session_id": "CS-P16",
                    "world_epoch": 1,
                    "affected_order_id": "ORD-CHAOS-1",
                    "affected_payment_id": "PAY-CHAOS-1",
                    "affected_variant_id": None,
                    "affected_event_id": None,
                    "background_order_ids": ["ORD-BG-1"],
                    "ground_truth": {"root_cause": "PAYMENT_SUCCEEDED_ORDER_UNSYNCED"},
                    "expected_constraints": {"expected_final_order_status": "CONFIRMED"},
                    "metrics": {"orders_created": 2},
                },
            )
        return httpx.Response(200, json={})

    transport = httpx.MockTransport(chaos_handler)
    maker = get_sessionmaker()
    sid = f"SESS-P16-{datetime.now(UTC).strftime('%H%M%S%f')}"
    with maker() as db:
        _make_session(db, sid)
        binding = ensure_commerce_binding(
            db,
            session_id=sid,
            base_url="http://127.0.0.1:8100",
            merchant_id="M-P16",
            commerce_session_id="CS-P16",
        )

        run = start_source_level_challenge(
            db,
            session_id=sid,
            binding=binding,
            mode="BLIND",
            seed=77,
            idempotency_key="IDEMP-P16-1",
            transport=transport,
        )
        assert run.state == "OBSERVING"
        assert calls["inject"] == 1

        # Challenge Controller MUST NEVER create AnomalyObservation or AI Case directly!
        assert int(db.scalar(select(func.count(Case.id)).where(Case.session_id == sid)) or 0) == 0
        assert (
            int(
                db.scalar(
                    select(func.count(AnomalyObservation.id)).where(
                        AnomalyObservation.session_id == sid
                    )
                )
                or 0
            )
            == 0
        )

        # Sanitized public response MUST hide blind challenge_family & ground truth!
        sanitized = sanitize_run_for_arena(run)
        assert sanitized["challenge_family"] == "HIDDEN_BLIND"
        assert sanitized["affected_entities"] == {}
        assert "ground_truth" not in sanitized
        assert "hidden_ground_truth" not in sanitized

        # Idempotent retry with same key returns same run without calling MiniStore again!
        run_dup = start_source_level_challenge(
            db,
            session_id=sid,
            binding=binding,
            mode="BLIND",
            seed=77,
            idempotency_key="IDEMP-P16-1",
            transport=transport,
        )
        assert run_dup.id == run.id
        assert calls["inject"] == 1

        # Conflicting second experiment on same sandbox MUST be rejected (409)!
        with pytest.raises(AppError) as conflict_exc:
            start_source_level_challenge(
                db,
                session_id=sid,
                binding=binding,
                mode="CUSTOM",
                challenge_family="C01",
                idempotency_key="IDEMP-P16-2",
                transport=transport,
            )
        assert conflict_exc.value.status_code == 409

        # Emergency stop moves run to ABORTED cleanly
        stopped = stop_challenge_run(db, run=run, binding=binding, transport=transport)
        assert stopped.state == "ABORTED"


def test_challenge_controller_security_and_timeout_uncertainty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Chaos disabled -> 403; disallowed endpoint -> 400; timeout -> INCONCLUSIVE."""
    settings = get_settings()
    maker = get_sessionmaker()
    sid = f"SESS-P16-SEC-{datetime.now(UTC).strftime('%H%M%S%f')}"
    with maker() as db:
        _make_session(db, sid)
        binding = ensure_commerce_binding(
            db,
            session_id=sid,
            base_url="http://127.0.0.1:8100",
            merchant_id="M-P16-SEC",
            commerce_session_id="CS-P16-SEC",
        )

        # 1. Chaos disabled -> 403 FORBIDDEN
        monkeypatch.setattr(settings, "commerce_chaos_enabled", False)
        with pytest.raises(AppError) as exc_dis:
            start_source_level_challenge(
                db, session_id=sid, binding=binding, mode="CUSTOM", challenge_family="C01"
            )
        assert exc_dis.value.status_code == 403

        # 2. Disallowed traffic endpoint -> 400 BAD_REQUEST
        monkeypatch.setattr(settings, "commerce_chaos_enabled", True)
        monkeypatch.setattr(settings, "commerce_chaos_admin_key", SecretStr("chaos-secret-test"))
        with pytest.raises(AppError) as exc_ep:
            start_source_level_challenge(
                db,
                session_id=sid,
                binding=binding,
                mode="CUSTOM",
                challenge_family="TRAFFIC_LOAD",
                traffic_endpoint="/api/v1/admin/secret",
            )
        assert exc_ep.value.status_code == 400

        # 3. Injection timeout -> INCONCLUSIVE (no blind retry!)
        timeout_calls = {"count": 0}

        def timeout_handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/api/v1/chaos/inject":
                timeout_calls["count"] += 1
                raise httpx.ReadTimeout("timed out")
            return httpx.Response(200, json={})

        run_to = start_source_level_challenge(
            db,
            session_id=sid,
            binding=binding,
            mode="CUSTOM",
            challenge_family="C01",
            transport=httpx.MockTransport(timeout_handler),
        )
        assert timeout_calls["count"] == 1
        assert run_to.state == "INCONCLUSIVE"
        ev = evaluate_blind_challenge(db, run=run_to)
        assert ev["overall_verdict"] == "INCONCLUSIVE"


def test_oracle_excludes_preexisting_anomalies_and_judge_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pre-existing anomalies are excluded; Judge Cleanup is NEVER credited as AI Recovery."""
    settings = get_settings()
    monkeypatch.setattr(settings, "commerce_chaos_enabled", True)
    monkeypatch.setattr(settings, "commerce_chaos_admin_key", SecretStr("chaos-secret-test"))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/chaos/inject":
            return httpx.Response(
                200,
                json={
                    "challenge_family": "C06",
                    "seed": 11,
                    "merchant_id": "M-ORC",
                    "commerce_session_id": "CS-ORC",
                    "world_epoch": 1,
                    "affected_order_id": "ORD-C06",
                    "affected_event_id": "EVT-C06",
                    "background_order_ids": [],
                    "ground_truth": {"root_cause": "OUTBOX_FAILED"},
                    "expected_constraints": {},
                    "metrics": {},
                },
            )
        if request.url.path == "/api/v1/chaos/controls/restore-scoped":
            return httpx.Response(200, json={"outbox_resumed": 1})
        return httpx.Response(200, json={})

    transport = httpx.MockTransport(handler)
    maker = get_sessionmaker()
    sid = f"SESS-P16-ORC-{datetime.now(UTC).strftime('%H%M%S%f')}"
    with maker() as db:
        _make_session(db, sid)
        binding = ensure_commerce_binding(
            db,
            session_id=sid,
            base_url="http://127.0.0.1:8100",
            merchant_id="M-ORC",
            commerce_session_id="CS-ORC",
        )
        now = datetime.now(UTC)
        # Insert a pre-existing anomaly BEFORE experiment starts
        pre_anom = AnomalyObservation(
            id=f"ANOM-PRE-{now.strftime('%H%M%S')}",
            fingerprint="D06:M-ORC:EVT-C06",
            session_id=sid,
            world_epoch=1,
            source_binding_id=binding.id,
            merchant_id="M-ORC",
            detector_code="D06",
            anomaly_type="MISSING_EVENT_DELIVERY",
            severity="MEDIUM",
            lifecycle_state="OBSERVED",
            affected_order_id="ORD-C06",
            affected_entities_json={"event_id": "EVT-C06"},
            evidence_refs_json=[],
            rationale="Pre-existing anomaly",
            first_observed_at=now - timedelta(minutes=5),
            last_observed_at=now + timedelta(seconds=1),
            created_at=now - timedelta(minutes=5),
            updated_at=now,
        )
        db.add(pre_anom)
        db.commit()

        run = start_source_level_challenge(
            db,
            session_id=sid,
            binding=binding,
            mode="CUSTOM",
            challenge_family="C06",
            transport=transport,
        )
        # Perform Judge Scoped Cleanup
        cleanup_challenge_run_scoped(db, run=run, binding=binding, transport=transport)
        ev = evaluate_blind_challenge(db, run=run)
        assert ev["observed_runtime"]["pre_existing_excluded_count"] == 1
        assert ev["criteria"]["incident_detected"] is False
        assert ev["recovery_attribution"] == "JUDGE_CLEANUP"
        assert ev["criteria"]["postconditions_verified"] is False
        assert ev["overall_verdict"] != "PASS"
