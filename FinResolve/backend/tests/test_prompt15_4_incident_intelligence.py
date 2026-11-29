"""Prompt 15.4 Incident Acceptance Matrix & Full-Window Analytics Regression Tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.db.session import get_sessionmaker
from app.incidents import classify_anomaly, group_business_incidents
from app.models.monitoring import AnomalyObservation, CommerceSourceBinding
from app.models.open_world import BusinessObservation, RecoveryCommand
from app.supervisor.service import ensure_supervisor_state


def _bootstrap_session(client: TestClient) -> tuple[str, str]:
    res = client.post("/api/v1/experience/bootstrap", json={"ttl_minutes": 60})
    assert res.status_code == 200, res.text
    body = res.json()
    return str(body["session"]["session_id"]), str(body["session"]["token"])


def test_incident_taxonomy_matrix_all_real_detectors() -> None:
    """Verify exact Vietnamese reason codes and honest Open-World fallback for every detector."""
    # D01
    c1 = classify_anomaly(
        detector_code="D01",
        anomaly_type="PAYMENT_SYNC_MISMATCH",
        affected_order_id="ORD-1",
        affected_payment_id="PAY-1",
        affected_entities={"order_id": "ORD-1", "payment_id": "PAY-1"},
        evidence_refs=[
            {"payment_status": "SUCCEEDED", "is_synced_to_order": False, "age_seconds": 90}
        ],
    )
    assert c1.reason_code == "PAYMENT_SUCCESS_ORDER_PENDING"
    assert c1.groupable is False

    # D04 Excessive refund — never claims confirmed fraud!
    c4 = classify_anomaly(
        detector_code="D04",
        anomaly_type="REFUND_ANOMALY",
        affected_order_id="ORD-4",
        affected_payment_id="PAY-4",
        affected_entities={"payment_amount_vnd": 350000, "committed_refund_vnd": 500000},
        evidence_refs=[{"refunded_amount_vnd": 200000, "pending_refund_amount_vnd": 300000}],
    )
    assert c4.reason_code == "REFUND_EXCEEDS_PAID_AMOUNT"
    assert "gian lận" not in c4.title_vi.lower()
    assert c4.groupable is False

    # D05 Reserved > On hand
    c5 = classify_anomaly(
        detector_code="D05",
        anomaly_type="INVENTORY_INCONSISTENCY",
        affected_order_id=None,
        affected_payment_id=None,
        affected_entities={"variant_id": "VAR-1", "sku": "SKU-01"},
        evidence_refs=[{"on_hand_qty": 3, "reserved_qty": 5}],
    )
    assert c5.reason_code == "INVENTORY_RESERVED_EXCEEDS_ON_HAND"
    assert c5.evidence_view_type == "INVENTORY"

    # D06 Groupable sync alert
    c6 = classify_anomaly(
        detector_code="D06",
        anomaly_type="MISSING_EVENT_DELIVERY",
        affected_order_id="ORD-6",
        affected_payment_id="PAY-6",
        affected_entities={"event_id": "EV-6", "event_type": "PAYMENT_INITIATED"},
        evidence_refs=[{"event_id": "EV-6", "event_type": "PAYMENT_INITIATED", "age_seconds": 45}],
    )
    assert c6.reason_code == "MISSING_EVENT_PAYMENT_INITIATED"
    assert c6.groupable is True

    # D07 Unknown provider outcome — explicitly not fraud
    c7 = classify_anomaly(
        detector_code="D07",
        anomaly_type="PAYMENT_PROVIDER_OUTCOME_UNKNOWN",
        affected_order_id="ORD-7",
        affected_payment_id="PAY-7",
        affected_entities={},
        evidence_refs=[{"status": "UNKNOWN", "reconciliation_required": False}],
    )
    assert c7.reason_code == "PAYMENT_PROVIDER_OUTCOME_UNKNOWN"
    assert "không phải kết luận gian lận" in c7.summary_vi.lower()

    # CLAIM_VERIF Contradicted receipt — evidence conflict, NOT confirmed fraud
    cr = classify_anomaly(
        detector_code="CLAIM_VERIF",
        anomaly_type="SUSPICIOUS_PAYMENT_RECEIPT_CLAIM",
        affected_order_id="ORD-R",
        affected_payment_id="PAY-R",
        affected_entities={"claim_verdict": "CLAIM_CONTRADICTED"},
        evidence_refs=[{"verdict": "CLAIM_CONTRADICTED"}],
    )
    assert cr.reason_code == "RECEIPT_CLAIM_CONTRADICTED"
    assert "chưa tự động kết luận gian lận" in cr.summary_vi.lower()

    # OPEN_STAT Latency spike
    cs = classify_anomaly(
        detector_code="OPEN_STAT",
        anomaly_type="UNKNOWN_OPERATIONAL_ANOMALY",
        affected_order_id=None,
        affected_payment_id=None,
        affected_entities={"deviating_metrics": ["p95_latency_ms"]},
        evidence_refs=[],
    )
    assert cs.reason_code == "OPEN_STAT_LATENCY_SPIKE"
    assert cs.groupable is True

    # OPEN_MV Multivariate divergence
    cm = classify_anomaly(
        detector_code="OPEN_MV",
        anomaly_type="UNKNOWN_BUSINESS_ANOMALY",
        affected_order_id=None,
        affected_payment_id=None,
        affected_entities={"triggers": ["traffic_vs_degradation(rps=50 vs 5)"]},
        evidence_refs=[],
    )
    assert cm.reason_code == "OPEN_MV_TRAFFIC_DEGRADATION_DIVERGENCE"

    # Unknown fallback never forces fixed buckets
    cu = classify_anomaly(
        detector_code="NOVEL_X",
        anomaly_type="UNSEEN_PATTERN",
        affected_order_id="ORD-X",
        affected_payment_id=None,
        affected_entities={},
        evidence_refs=[],
    )
    assert cu.reason_code == "UNKNOWN_ANOMALY"
    assert "chưa xác định được nguyên nhân" in cu.summary_vi.lower()


def test_incident_management_api_grouping_pagination_and_invariants(client: TestClient) -> None:
    """Verify server-side search/filter/pagination, anti-overgrouping, and root cause honesty."""
    sid, tok = _bootstrap_session(client)
    now = datetime.now(UTC)
    binding_id = f"BIND-154-{uuid.uuid4().hex[:6]}"
    anom_d01_a = f"ANOM-D01-A-{uuid.uuid4().hex[:6]}"
    anom_d01_b = f"ANOM-D01-B-{uuid.uuid4().hex[:6]}"
    anom_d04 = f"ANOM-D04-{uuid.uuid4().hex[:6]}"
    anom_d06_1 = f"ANOM-D06-1-{uuid.uuid4().hex[:6]}"
    anom_d06_2 = f"ANOM-D06-2-{uuid.uuid4().hex[:6]}"

    session_local = get_sessionmaker()
    with session_local() as db:
        ensure_supervisor_state(db, sid)
        db.add(
            CommerceSourceBinding(
                id=binding_id,
                session_id=sid,
                world_epoch=1,
                connector_id="default_ministore",
                merchant_id="M-154",
                commerce_session_id="S-154",
                base_url="http://127.0.0.1:8100",
                is_enabled=True,
                connectivity_status="CONNECTED",
                last_successful_scan_at=now,
            )
        )
        db.flush()

        # Two independent D01 financial disputes -> MUST NEVER be merged!
        for aid, oid, pid in [
            (anom_d01_a, "ORD-ALPHA", "PAY-ALPHA"),
            (anom_d01_b, "ORD-BETA", "PAY-BETA"),
        ]:
            db.add(
                AnomalyObservation(
                    id=aid,
                    fingerprint=f"FP-{aid}",
                    session_id=sid,
                    world_epoch=1,
                    source_binding_id=binding_id,
                    merchant_id="M-154",
                    detector_code="D01",
                    anomaly_type="PAYMENT_SYNC_MISMATCH",
                    severity="HIGH",
                    lifecycle_state="INVESTIGATING",
                    affected_order_id=oid,
                    affected_payment_id=pid,
                    affected_entities_json={"order_id": oid, "payment_id": pid},
                    evidence_refs_json=[
                        {
                            "payment_status": "SUCCEEDED",
                            "is_synced_to_order": False,
                            "age_seconds": 65,
                        }
                    ],
                    occurrence_count=2,  # recurring!
                    first_observed_at=now - timedelta(seconds=80),
                    last_observed_at=now,
                )
            )

        # D04 Refund exceeds paid amount (350k paid, 500k committed -> 150k excess)
        db.add(
            AnomalyObservation(
                id=anom_d04,
                fingerprint=f"FP-{anom_d04}",
                session_id=sid,
                world_epoch=1,
                source_binding_id=binding_id,
                merchant_id="M-154",
                detector_code="D04",
                anomaly_type="REFUND_ANOMALY",
                severity="CRITICAL",
                lifecycle_state="OBSERVED",
                affected_order_id="ORD-REFUND",
                affected_payment_id="PAY-REFUND",
                affected_entities_json={
                    "order_id": "ORD-REFUND",
                    "payment_id": "PAY-REFUND",
                    "payment_amount_vnd": 350000,
                    "committed_refund_vnd": 500000,
                },
                evidence_refs_json=[
                    {
                        "source": "MINI_STORE_COMMERCE_HTTP",
                        "refunded_amount_vnd": 200000,
                        "pending_refund_amount_vnd": 300000,
                        "unknown_refund_amount_vnd": 0,
                    }
                ],
                first_observed_at=now - timedelta(seconds=30),
                last_observed_at=now,
            )
        )

        # Two D06 alerts (1 recovered, 1 still active) -> MUST group as PARTIALLY_RESOLVED!
        db.add(
            AnomalyObservation(
                id=anom_d06_1,
                fingerprint=f"FP-{anom_d06_1}",
                session_id=sid,
                world_epoch=1,
                source_binding_id=binding_id,
                merchant_id="M-154",
                detector_code="D06",
                anomaly_type="MISSING_EVENT_DELIVERY",
                severity="MEDIUM",
                lifecycle_state="RECOVERED",
                verification_verdict="VERIFIED_RECOVERY",
                verified_recovered_at=now,
                affected_entities_json={"event_id": "EV-1", "event_type": "ORDER_CREATED"},
                evidence_refs_json=[
                    {"event_id": "EV-1", "event_type": "ORDER_CREATED", "age_seconds": 40}
                ],
                first_observed_at=now - timedelta(seconds=50),
                last_observed_at=now,
            )
        )
        db.add(
            AnomalyObservation(
                id=anom_d06_2,
                fingerprint=f"FP-{anom_d06_2}",
                session_id=sid,
                world_epoch=1,
                source_binding_id=binding_id,
                merchant_id="M-154",
                detector_code="D06",
                anomaly_type="MISSING_EVENT_DELIVERY",
                severity="MEDIUM",
                lifecycle_state="OBSERVED",
                affected_entities_json={"event_id": "EV-2", "event_type": "ORDER_CREATED"},
                evidence_refs_json=[
                    {"event_id": "EV-2", "event_type": "ORDER_CREATED", "age_seconds": 55}
                ],
                first_observed_at=now - timedelta(seconds=45),
                last_observed_at=now,
            )
        )

        # UNKNOWN_OUTCOME recovery command on anom_d01_a
        db.add(
            RecoveryCommand(
                id=f"RCMD-UNK-{uuid.uuid4().hex[:6]}",
                session_id=sid,
                idempotency_key=f"IDEMP-{uuid.uuid4().hex[:8]}",
                request_hash="h1",
                command="SYNC_ORDER_PAYMENT_STATUS",
                anomaly_id=anom_d01_a,
                source_binding_id=binding_id,
                merchant_id="M-154",
                commerce_session_id="S-154",
                world_epoch=1,
                policy_decision="ALLOW",
                state="UNKNOWN_OUTCOME",
                execution_certainty="COMMAND_EXECUTION_UNKNOWN",
            )
        )
        db.commit()

    # 1. Summary endpoint
    sum_res = client.get("/api/v1/experience/incidents/summary", headers={"X-Demo-Session": tok})
    assert sum_res.status_code == 200, sum_res.text
    sum_body = sum_res.json()
    assert sum_body["counts"]["total"] == 5
    assert sum_body["counts"]["verified_recovered"] == 1
    assert sum_body["executive_summary_vi"]

    # 2. Grouped list endpoint: 5 alerts -> 4 groups (2 separate D01 + 1 D04 + 1 grouped D06)
    list_res = client.get(
        "/api/v1/experience/incidents?grouped=true&page=1&page_size=10",
        headers={"X-Demo-Session": tok},
    )
    assert list_res.status_code == 200, list_res.text
    list_body = list_res.json()
    assert list_body["total"] == 5
    assert list_body["total_groups"] == 4
    d06_group = next(
        g for g in list_body["groups"] if g["reason_code"] == "MISSING_EVENT_ORDER_CREATED"
    )
    assert d06_group["is_grouped"] is True
    assert d06_group["relationship_type"] == "RELATED_ALERTS"
    assert d06_group["lifecycle_state"] == "PARTIALLY_RESOLVED"
    assert d06_group["recovered_alerts"] == 1
    assert d06_group["active_alerts"] == 1

    # 3. Server-side search + pagination
    search_res = client.get(
        "/api/v1/experience/incidents?search=ORD-REFUND",
        headers={"X-Demo-Session": tok},
    )
    assert search_res.status_code == 200
    assert search_res.json()["total"] == 1
    assert search_res.json()["items"][0]["reason_code"] == "REFUND_EXCEEDS_PAID_AMOUNT"

    # 4. Incident detail projection + UNKNOWN_OUTCOME Vietnamese labels + root cause honesty
    det_res = client.get(
        f"/api/v1/experience/incidents/{anom_d01_a}",
        headers={"X-Demo-Session": tok},
    )
    assert det_res.status_code == 200, det_res.text
    det = det_res.json()
    assert det["incident"]["is_recurring"] is True
    assert det["incident"]["occurrence_id"] == f"{anom_d01_a}:occ:2"
    assert det["incident"]["root_cause"]["status"] == "UNKNOWN"
    assert det["incident"]["recommended_action"]["bucket"] == "MANUAL_SUPPORT"
    assert det["recovery_commands"][0]["state_vi"] == "Chưa xác định kết quả thực thi"
    assert det["recovery_commands"][0]["linkage_confidence"] == "DIRECT_ANOMALY_ID"

    # 5. Sub-endpoints: timeline & evidence
    ev_res = client.get(
        f"/api/v1/experience/incidents/{anom_d04}/evidence",
        headers={"X-Demo-Session": tok},
    )
    assert ev_res.status_code == 200
    facts = ev_res.json()["observed_facts"]
    assert any("150.000 ₫" in str(f["observed_value"]) for f in facts)

    # 6. VERIFIED_RECOVERY never confirms root cause
    rec_det = client.get(
        f"/api/v1/experience/incidents/{anom_d06_1}",
        headers={"X-Demo-Session": tok},
    )
    assert rec_det.status_code == 200
    assert rec_det.json()["incident"]["root_cause"]["status"] == "UNKNOWN"
    assert rec_det.json()["incident"]["before_after"] is not None


def test_full_window_analytics_covers_beyond_600_rows_and_emits_gaps(client: TestClient) -> None:
    """Analytics time-bucketing covers >600 rows across full window and emits honest gap markers."""
    sid, tok = _bootstrap_session(client)
    now = datetime.now(UTC)

    session_local = get_sessionmaker()
    with session_local() as db:
        ensure_supervisor_state(db, sid)
        # 320 early points (55m..45m) + GAP (45m..15m) + 320 recent points (15m..0m) = 640 rows
        for i in range(320):
            ts_early = now - timedelta(minutes=55) + timedelta(seconds=i * 2)
            db.add(
                BusinessObservation(
                    id=f"OBS-EARLY-{i:04d}-{uuid.uuid4().hex[:5]}",
                    session_id=sid,
                    world_epoch=1,
                    merchant_id="M-GAP",
                    commerce_session_id="S-GAP",
                    source_system="MINI_STORE_TELEMETRY",
                    category="OPERATIONAL",
                    observation_type="TELEMETRY_WINDOW_SNAPSHOT",
                    evidence_kind="OBSERVED_FACT",
                    attributes_json={"rps": 2.0, "p95_latency_ms": 80.0, "error_rate": 0.0},
                    observed_at=ts_early,
                )
            )
        for i in range(320):
            ts_late = now - timedelta(minutes=12) + timedelta(seconds=i * 2)
            db.add(
                BusinessObservation(
                    id=f"OBS-LATE-{i:04d}-{uuid.uuid4().hex[:5]}",
                    session_id=sid,
                    world_epoch=1,
                    merchant_id="M-GAP",
                    commerce_session_id="S-GAP",
                    source_system="MINI_STORE_TELEMETRY",
                    category="OPERATIONAL",
                    observation_type="TELEMETRY_WINDOW_SNAPSHOT",
                    evidence_kind="OBSERVED_FACT",
                    attributes_json={"rps": 9.0, "p95_latency_ms": 220.0, "error_rate": 0.02},
                    observed_at=ts_late,
                )
            )
        db.commit()

    res = client.get(
        "/api/v1/experience/analytics/timeseries?window=1h",
        headers={"X-Demo-Session": tok},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["metadata"]["raw_sample_count"] == 640
    assert body["metadata"]["gap_count"] >= 1
    assert any(dp.get("is_gap") is True for dp in body["datapoints"])
    non_gap = [dp for dp in body["datapoints"] if not dp.get("is_gap")]
    # Earliest bucket (rps=2.0) AND latest bucket (rps=9.0) both preserved (not truncated at 600!)
    assert non_gap[0]["rps"] == 2.0
    assert non_gap[-1]["rps"] == 9.0
    assert body["metadata"]["aggregation_semantics"]["p95_latency_ms"] == "bucket_peak_p95"


def test_grouping_never_merges_two_different_errors_on_same_order() -> None:
    """Two different reason codes on the same order remain separate incidents."""
    groups = group_business_incidents(
        [
            {
                "incident_id": "A1",
                "session_id": "S1",
                "merchant_id": "M1",
                "world_epoch": 1,
                "category": "PAYMENT",
                "reason_code": "PAYMENT_SUCCESS_ORDER_PENDING",
                "groupable": False,
                "lifecycle_state": "OBSERVED",
                "first_observed_at": "2026-11-29T01:00:00Z",
                "last_observed_at": "2026-11-29T01:00:00Z",
            },
            {
                "incident_id": "A2",
                "session_id": "S1",
                "merchant_id": "M1",
                "world_epoch": 1,
                "category": "REFUND",
                "reason_code": "REFUND_EXCEEDS_PAID_AMOUNT",
                "groupable": False,
                "lifecycle_state": "OBSERVED",
                "first_observed_at": "2026-11-29T01:00:05Z",
                "last_observed_at": "2026-11-29T01:00:05Z",
            },
        ]
    )
    assert len(groups) == 2
    assert all(not g["is_grouped"] for g in groups)
