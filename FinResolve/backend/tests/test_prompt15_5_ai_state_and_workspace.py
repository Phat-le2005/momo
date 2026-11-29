"""Prompt 15.5 Regression Suite: Truthful AI Execution State & Budget Exhaustion Reconciliation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from app.db.session import get_sessionmaker
from app.incidents import resolve_truthful_execution_state
from app.models.monitoring import AnomalyObservation, CommerceSourceBinding
from app.supervisor.service import ensure_supervisor_state


def _bootstrap_session(client: TestClient) -> tuple[str, str]:
    res = client.post("/api/v1/experience/bootstrap", json={"ttl_minutes": 60})
    assert res.status_code == 200, res.text
    body = res.json()
    return str(body["session"]["session_id"]), str(body["session"]["token"])


def test_truthful_execution_state_matrix() -> None:
    """Lifecycle INVESTIGATING alone NEVER proves AI is running; QUEUED != INVESTIGATING."""
    # 1. INVESTIGATING lifecycle + NO job + budget exhausted -> BUDGET_EXHAUSTED
    st, label = resolve_truthful_execution_state(
        lifecycle_state="INVESTIGATING",
        verification_verdict=None,
        active_job_status=None,
        has_pending_approval=False,
        has_unknown_cmd=False,
        llm_budget_exhausted=True,
    )
    assert st == "BUDGET_EXHAUSTED"
    assert "ngân sách" in label.lower()

    # 2. QUEUED job -> QUEUED (NEVER INVESTIGATING!)
    st2, _ = resolve_truthful_execution_state(
        lifecycle_state="INVESTIGATING",
        verification_verdict=None,
        active_job_status="QUEUED",
        has_pending_approval=False,
        has_unknown_cmd=False,
        llm_budget_exhausted=False,
    )
    assert st2 == "QUEUED"

    # 3. INVESTIGATING lifecycle with NO running/queued job & budget OK -> INTERRUPTED
    st3, _ = resolve_truthful_execution_state(
        lifecycle_state="INVESTIGATING",
        verification_verdict=None,
        active_job_status=None,
        has_pending_approval=False,
        has_unknown_cmd=False,
        llm_budget_exhausted=False,
    )
    assert st3 == "INTERRUPTED"

    # 4. RUNNING job + worker online + LIVE_LLM -> INVESTIGATING
    st4, _ = resolve_truthful_execution_state(
        lifecycle_state="INVESTIGATING",
        verification_verdict=None,
        active_job_status="RUNNING",
        has_pending_approval=False,
        has_unknown_cmd=False,
        llm_budget_exhausted=False,
        llm_execution_state="LIVE_LLM_ACTIVE",
        worker_online=True,
    )
    assert st4 == "INVESTIGATING"

    # 5. RUNNING job + DEMO_RULES_FALLBACK -> RULE_BASED_CHECK (never falsely claims Live AI!)
    st5, _ = resolve_truthful_execution_state(
        lifecycle_state="INVESTIGATING",
        verification_verdict=None,
        active_job_status="RUNNING",
        has_pending_approval=False,
        has_unknown_cmd=False,
        llm_budget_exhausted=False,
        llm_execution_state="DEMO_RULES_FALLBACK",
        worker_online=True,
    )
    assert st5 == "RULE_BASED_CHECK"

    # 6. UNKNOWN_OUTCOME -> MANUAL_SUPPORT
    st6, _ = resolve_truthful_execution_state(
        lifecycle_state="RECOVERY_PENDING",
        verification_verdict="UNKNOWN_OUTCOME",
        active_job_status=None,
        has_pending_approval=False,
        has_unknown_cmd=True,
    )
    assert st6 == "MANUAL_SUPPORT"

    # 7. VERIFIED_RECOVERY -> VERIFIED
    st7, _ = resolve_truthful_execution_state(
        lifecycle_state="RECOVERED",
        verification_verdict="VERIFIED_RECOVERY",
        active_job_status=None,
        has_pending_approval=False,
        has_unknown_cmd=False,
    )
    assert st7 == "VERIFIED"


def test_budget_exhausted_reconciles_across_overview_summary_and_detail(
    client: TestClient,
) -> None:
    """When tokens_used (40,448) >= budget_tokens (40,000), NEVER claim AI is investigating."""
    sid, tok = _bootstrap_session(client)
    now = datetime.now(UTC)
    binding_id = f"BIND-BUD-{uuid.uuid4().hex[:6]}"
    anom_id = f"ANOM-BUD-{uuid.uuid4().hex[:6]}"

    session_local = get_sessionmaker()
    with session_local() as db:
        sup = ensure_supervisor_state(db, sid)
        sup.llm_tokens_used = 40448
        sup.llm_budget_tokens = 40000
        sup.llm_calls_count = 12
        sup.llm_budget_calls = 30
        db.add(
            CommerceSourceBinding(
                id=binding_id,
                session_id=sid,
                world_epoch=1,
                connector_id="default_ministore",
                merchant_id="M-BUD",
                commerce_session_id="S-BUD",
                base_url="http://127.0.0.1:8100",
                is_enabled=True,
                connectivity_status="CONNECTED",
                last_successful_scan_at=now,
            )
        )
        db.flush()
        db.add(
            AnomalyObservation(
                id=anom_id,
                fingerprint=f"FP-{anom_id}",
                session_id=sid,
                world_epoch=1,
                source_binding_id=binding_id,
                merchant_id="M-BUD",
                detector_code="D08",
                anomaly_type="OPERATIONAL_DEGRADATION",
                severity="HIGH",
                lifecycle_state="INVESTIGATING",
                evidence_refs_json=[{"outbox_lag_count": 12, "unsynced_payments": 0}],
                first_observed_at=now,
                last_observed_at=now,
            )
        )
        db.commit()

    ov = client.get("/api/v1/experience/overview", headers={"X-Demo-Session": tok})
    assert ov.status_code == 200
    assert ov.json()["llm_budget"]["exhausted"] is True

    summary = client.get("/api/v1/experience/incidents/summary", headers={"X-Demo-Session": tok})
    assert summary.status_code == 200
    sb = summary.json()
    assert sb["llm_budget_exhausted"] is True
    assert sb["counts"]["ai_handling"] == 0
    assert sb["counts"]["paused"] == 1
    assert "tạm dừng" in sb["executive_summary_vi"].lower()

    detail = client.get(
        f"/api/v1/experience/incidents/{anom_id}",
        headers={"X-Demo-Session": tok},
    )
    assert detail.status_code == 200
    inc = detail.json()["incident"]
    assert inc["execution_state"] == "BUDGET_EXHAUSTED"
    assert inc["recommended_action"]["bucket"] == "PAUSED"
