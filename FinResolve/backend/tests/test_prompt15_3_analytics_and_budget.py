"""Regression tests for Prompt 15.3 — BI Analytics APIs, Freshness Meta, LLM Context Compaction."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.ai_core.context import ContextBuilder, InvestigationContext, ObservedFactItem
from app.ai_core.understanding import analyze_vietnamese_complaint
from app.db.session import get_sessionmaker
from app.models.open_world import BusinessObservation


def test_experience_analytics_timeseries_and_guardian_impact_isolation(
    client: TestClient,
) -> None:
    """Analytics endpoints enforce session/epoch isolation and reject invalid windows."""
    boot_a = client.post("/api/v1/experience/bootstrap", json={"ttl_minutes": 60})
    assert boot_a.status_code == 200
    tok_a = boot_a.json()["session"]["token"]
    sid_a = boot_a.json()["session"]["session_id"]

    boot_b = client.post("/api/v1/experience/bootstrap", json={"ttl_minutes": 60})
    assert boot_b.status_code == 200
    tok_b = boot_b.json()["session"]["token"]

    # Insert one real operational BusinessObservation for session A
    db = get_sessionmaker()()
    try:
        db.add(
            BusinessObservation(
                id=f"BOBS-{uuid.uuid4().hex[:10].upper()}",
                session_id=sid_a,
                world_epoch=1,
                merchant_id="MERCHANT_FINSHOP_01",
                commerce_session_id="CSESS_FINSHOP_DEFAULT_01",
                source_system="COMMERCE_HTTP",
                category="OPERATIONAL",
                observation_type="TELEMETRY_WINDOW",
                evidence_kind="OBSERVED_FACT",
                attributes_json={
                    "signals": {
                        "rps": 4.5,
                        "p95_latency_ms": 180.0,
                        "error_rate": 0.01,
                        "outbox_lag": 2,
                    }
                },
                observed_at=datetime.now(UTC) - timedelta(seconds=30),
            )
        )
        db.commit()
    finally:
        db.close()

    # Session A sees its real datapoint
    ts_a = client.get(
        "/api/v1/experience/analytics/timeseries?window=15m",
        headers={"X-Demo-Session": tok_a},
    )
    assert ts_a.status_code == 200
    data_a = ts_a.json()
    assert data_a["metadata"]["session_id"] == sid_a
    assert data_a["metadata"]["sample_count"] == 1
    assert data_a["datapoints"][0]["rps"] == 4.5
    assert data_a["datapoints"][0]["outbox_lag"] == 2

    # Session B MUST NOT see Session A's datapoint (strict isolation, zero fake points)
    ts_b = client.get(
        "/api/v1/experience/analytics/timeseries?window=15m",
        headers={"X-Demo-Session": tok_b},
    )
    assert ts_b.status_code == 200
    assert ts_b.json()["metadata"]["sample_count"] == 0
    assert ts_b.json()["datapoints"] == []

    # Invalid time window returns 400
    bad_w = client.get(
        "/api/v1/experience/analytics/timeseries?window=99y",
        headers={"X-Demo-Session": tok_a},
    )
    assert bad_w.status_code == 400

    # Guardian impact endpoint returns deterministic counts + metadata
    imp = client.get(
        "/api/v1/experience/analytics/guardian-impact",
        headers={"X-Demo-Session": tok_a},
    )
    assert imp.status_code == 200
    imp_data = imp.json()
    assert imp_data["metadata"]["session_id"] == sid_a
    assert "counts" in imp_data
    assert "resolution_latency_ms" in imp_data

    # Overview exposes freshness_meta and llm_budget
    ov = client.get("/api/v1/experience/overview", headers={"X-Demo-Session": tok_a})
    assert ov.status_code == 200
    ov_data = ov.json()
    assert "freshness_meta" in ov_data
    assert "llm_budget" in ov_data


def test_context_builder_compacts_oversized_payloads_to_preserve_llm_budget() -> None:
    """ContextBuilder truncates large payloads and compacts JSON to save LLM budget."""
    huge_text = "X" * 2000
    facts = [
        ObservedFactItem(
            evidence_id=f"EVD-{i}",
            kind="OBSERVED_FACT",
            source="COMMERCE_HTTP",
            source_ref=f"/orders/{i}",
            observed_at="2026-11-29T05:00:00+00:00",
            payload={"blob": huge_text, "order_id": f"ORD-{i}"},
        )
        for i in range(15)
    ]
    ctx = InvestigationContext(
        case_id="CASE-COMPACT-1",
        session_id="sess_compact",
        case_type="PAYMENT_SYNC",
        goal="Verify order sync",
        case_state="INVESTIGATING",
        case_version=1,
        step_number=1,
        max_steps=6,
        understanding=analyze_vietnamese_complaint("Kiểm tra đồng bộ đơn hàng"),
        authoritative_facts=facts,
        known_evidence_refs=[f"EVD-{i}" for i in range(20)],
    )
    _, user_msg = ContextBuilder.build_llm_messages(ctx)
    assert "[TRUNCATED]" in user_msg
    # Must be capped well below raw 30,000+ char dump
    assert len(user_msg) < 9000
