"""Prompt 15.3.1 Regression Suite: Scan Concurrency, Scoped Incident Detail & Real Analytics."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.db.session import get_sessionmaker
from app.models.cases import Case, CaseEvent, Evidence
from app.models.monitoring import AnomalyObservation, CommerceSourceBinding
from app.models.open_world import BusinessObservation, RecoveryCommand
from app.models.session import DemoSession
from app.supervisor.service import ensure_supervisor_state


def _bootstrap_session(client: TestClient) -> tuple[str, str]:
    res = client.post("/api/v1/experience/bootstrap", json={"ttl_minutes": 60})
    assert res.status_code == 200, res.text
    body = res.json()
    return str(body["session"]["session_id"]), str(body["session"]["token"])


def test_incident_detail_scoped_and_decoupled_from_overview(client: TestClient) -> None:
    """GET /experience/incidents/{anomaly_id} returns full evidence & enforces 404 isolation."""
    sid_a, tok_a = _bootstrap_session(client)
    _, tok_b = _bootstrap_session(client)

    now = datetime.now(UTC)
    binding_id = f"BIND-{uuid.uuid4().hex[:8].upper()}"
    case_id = f"CASE-{uuid.uuid4().hex[:8].upper()}"
    anom_id = f"ANOM-{uuid.uuid4().hex[:8].upper()}"
    ev_id = f"EVID-{uuid.uuid4().hex[:8].upper()}"
    rc_id = f"RCMD-{uuid.uuid4().hex[:8].upper()}"

    session_local = get_sessionmaker()
    with session_local() as db:
        ensure_supervisor_state(db, sid_a)
        db.add(
            CommerceSourceBinding(
                id=binding_id,
                session_id=sid_a,
                world_epoch=1,
                connector_id="default_ministore",
                merchant_id="M-TEST",
                commerce_session_id="S-TEST",
                base_url="http://127.0.0.1:8100",
                is_enabled=True,
            )
        )
        db.add(
            Case(
                id=case_id,
                session_id=sid_a,
                type="PAYMENT_DISPUTE",
                goal="Verify payment sync mismatch",
                state="INVESTIGATING",
                version=2,
                source_system="MINI_STORE",
            )
        )
        db.flush()
        db.add(
            Evidence(
                id=ev_id,
                case_id=case_id,
                session_id=sid_a,
                kind="OBSERVED_FACT",
                source="MINI_STORE_API",
                source_ref="ORD-9911",
                payload_json={"order_status": "PENDING", "api_key": "MUST_BE_SCRUBBED"},
                confidence=0.98,
                observed_at=now,
            )
        )
        db.add(
            CaseEvent(
                id=f"CEV-{uuid.uuid4().hex[:8].upper()}",
                case_id=case_id,
                session_id=sid_a,
                type="INVESTIGATION_STARTED",
                payload_json={"detail": "Started checking ORD-9911"},
                created_at=now,
            )
        )
        db.add(
            AnomalyObservation(
                id=anom_id,
                fingerprint=f"FP-{uuid.uuid4().hex[:8]}",
                session_id=sid_a,
                world_epoch=1,
                source_binding_id=binding_id,
                merchant_id="M-TEST",
                detector_code="D01",
                anomaly_type="PAYMENT_SYNC_MISMATCH",
                severity="HIGH",
                lifecycle_state="RECOVERED",
                affected_order_id="ORD-9911",
                affected_payment_id="PAY-9911",
                rationale="Payment PAY-9911 succeeded while order ORD-9911 remained PENDING",
                linked_case_id=case_id,
                verification_verdict="VERIFIED_RECOVERY",
                verified_recovered_at=now,
                first_observed_at=now - timedelta(seconds=12),
                last_observed_at=now,
            )
        )
        db.add(
            RecoveryCommand(
                id=rc_id,
                session_id=sid_a,
                idempotency_key=f"IDEMP-{uuid.uuid4().hex[:8]}",
                request_hash="abc123",
                command="SYNC_ORDER_PAYMENT_STATUS",
                case_id=case_id,
                anomaly_id=anom_id,
                source_binding_id=binding_id,
                merchant_id="M-TEST",
                commerce_session_id="S-TEST",
                world_epoch=1,
                policy_decision="ALLOW",
                state="VERIFIED",
                execution_certainty="COMMAND_EXECUTION_VERIFIED",
            )
        )
        db.commit()

    # Session A reads full detail cleanly
    res_a = client.get(
        f"/api/v1/experience/incidents/{anom_id}",
        headers={"X-Demo-Session": tok_a},
    )
    assert res_a.status_code == 200, res_a.text
    data = res_a.json()
    assert data["anomaly"]["id"] == anom_id
    assert data["anomaly"]["lifecycle_state"] == "RECOVERED"
    assert data["case"]["id"] == case_id
    assert len(data["evidences"]) == 1
    assert data["evidences"][0]["id"] == ev_id
    assert "MUST_BE_SCRUBBED" not in str(data["evidences"][0]["payload_json"])
    assert len(data["recovery_commands"]) == 1
    assert data["recovery_commands"][0]["id"] == rc_id
    assert len(data["timeline"]) >= 1

    # Session B gets 404 (strict cross-session isolation!)
    res_b = client.get(
        f"/api/v1/experience/incidents/{anom_id}",
        headers={"X-Demo-Session": tok_b},
    )
    assert res_b.status_code == 404

    # Non-existent ID returns 404
    res_missing = client.get(
        "/api/v1/experience/incidents/ANOM-DOES-NOT-EXIST",
        headers={"X-Demo-Session": tok_a},
    )
    assert res_missing.status_code == 404


def test_analytics_timeseries_downsamples_recent_window_and_respects_snapshot_bounds(
    client: TestClient,
) -> None:
    """Timeseries must cover up to `now` (>120 rows) and never leak out-of-window snapshots."""
    sid, tok = _bootstrap_session(client)
    now = datetime.now(UTC)

    session_local = get_sessionmaker()
    with session_local() as db:
        ensure_supervisor_state(db, sid)
        # Insert 150 operational observations over the last 30 minutes
        for i in range(150):
            obs_ts = now - timedelta(seconds=(150 - i) * 10)
            db.add(
                BusinessObservation(
                    id=f"OBS-TS-{i:04d}-{uuid.uuid4().hex[:6]}",
                    session_id=sid,
                    world_epoch=1,
                    merchant_id="M-TEST",
                    commerce_session_id="S-TEST",
                    source_system="MINI_STORE_TELEMETRY",
                    category="OPERATIONAL",
                    observation_type="TELEMETRY_WINDOW_SNAPSHOT",
                    evidence_kind="OBSERVED_FACT",
                    attributes_json={
                        "rps": float(i + 1),
                        "p95_latency_ms": float(50 + i),
                        "error_rate": 0.0,
                        "outbox_lag": 0.0,
                        "unsynced_payments": 0.0,
                    },
                    observed_at=obs_ts,
                )
            )
        db.commit()

    res = client.get(
        "/api/v1/experience/analytics/timeseries?window=1h",
        headers={"X-Demo-Session": tok},
    )
    assert res.status_code == 200, res.text
    payload = res.json()
    dps = payload["datapoints"]
    assert len(dps) <= 120
    assert len(dps) >= 10
    assert payload["metadata"]["raw_sample_count"] == 150
    # Must include the MOST RECENT observation (rps == 150.0), not truncated at row 120!
    assert dps[-1]["rps"] == 150.0
    assert payload["metadata"]["completeness"] == "COMPLETE"

    # Also test 7d window is supported
    res_7d = client.get(
        "/api/v1/experience/analytics/timeseries?window=7d",
        headers={"X-Demo-Session": tok},
    )
    assert res_7d.status_code == 200
    assert res_7d.json()["metadata"]["window"] == "7d"


def test_analytics_timeseries_excludes_stale_fallback_snapshot(client: TestClient) -> None:
    """If binding scan timestamp is older than window_start, completeness must be EMPTY."""
    sid, tok = _bootstrap_session(client)
    now = datetime.now(UTC)

    session_local = get_sessionmaker()
    with session_local() as db:
        ensure_supervisor_state(db, sid)
        db.add(
            CommerceSourceBinding(
                id=f"BIND-STALE-{uuid.uuid4().hex[:6]}",
                session_id=sid,
                world_epoch=1,
                connector_id="default_ministore",
                merchant_id="M-STALE",
                commerce_session_id="S-STALE",
                base_url="http://127.0.0.1:8100",
                is_enabled=True,
                last_successful_scan_at=now - timedelta(hours=2),
                last_scan_coverage_json={
                    "open_world": {
                        "telemetry_available": True,
                        "signals": {"rps": 9.9, "p95_latency_ms": 120.0},
                    }
                },
            )
        )
        db.commit()

    res = client.get(
        "/api/v1/experience/analytics/timeseries?window=5m",
        headers={"X-Demo-Session": tok},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["datapoints"] == []
    assert body["metadata"]["completeness"] == "EMPTY"


def test_concurrent_experience_scan_never_returns_500(client: TestClient) -> None:
    """Parallel POST /api/v1/experience/scan calls serialize safely and never raise HTTP 500."""
    sid, tok = _bootstrap_session(client)
    session_local = get_sessionmaker()
    with session_local() as db:
        sess = db.get(DemoSession, sid)
        assert sess is not None

    def _call_scan() -> int:
        r = client.post("/api/v1/experience/scan", headers={"X-Demo-Session": tok})
        return r.status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses: list[int] = list(pool.map(lambda _: _call_scan(), range(6)))

    assert all(code == 200 for code in statuses), f"Unexpected scan statuses: {statuses}"
