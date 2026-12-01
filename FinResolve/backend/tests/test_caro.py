"""Focused boundary cases for the CARO Commerce contracts."""

from datetime import UTC, datetime, timedelta

import pytest

from app.ai_core.commerce_investigation import CommerceSnapshot, sync_preconditions
from app.models import CommerceSourceBinding
from app.monitoring.caro_correlation import correlated_payment_candidates
from app.monitoring.caro_finance import ImportRequest, parse_import
from app.monitoring.caro_health import business_health, classify_regime
from app.monitoring.detectors import DetectedAnomaly


def snapshot(at: datetime, *, cancelled: bool = False, refunds: int = 0) -> CommerceSnapshot:
    return CommerceSnapshot.model_validate(
        {
            "revision": "1" * 64,
            "merchant_id": "M1",
            "commerce_session_id": "C1",
            "world_epoch": 1,
            "order": {
                "order_id": "ORD-1",
                "version": 1,
                "status": "CANCELLED" if cancelled else "PENDING_PAYMENT",
                "payment_status": "SUCCEEDED",
                "reconciliation_status": "NONE",
                "amount": 5000,
                "currency": "VND",
                "reservation_coverage": "COMPLETE",
                "reservations": [
                    {
                        "id": "RES-1",
                        "status": "ACTIVE",
                        "quantity": 1,
                        "expires_at": at + timedelta(minutes=5),
                    }
                ],
            },
            "payment": {
                "order_id": "ORD-1",
                "payment_id": "PAY-1",
                "status": "SUCCEEDED",
                "amount_vnd": 5000,
                "provider": "LOCAL_MOCK",
                "provider_environment": "LOCAL_MOCK",
                "confirmed_at": at,
                "is_synced_to_order": False,
                "reconciliation_required": False,
                "observation_source": "LOCAL_MOCK",
                "signature_verified": True,
            },
            "refunds": {
                "order_id": "ORD-1",
                "payment_id": "PAY-1",
                "request_count": refunds,
                "transaction_count": 0,
                "completed_minor": 0,
                "pending_minor": 0,
                "unknown_minor": 0,
            },
        }
    )


def test_commerce_sync_refuses_cancelled_refund_exposure_and_expired_reservations() -> None:
    now = datetime.now(UTC)
    assert sync_preconditions(snapshot(now), now)
    assert not sync_preconditions(snapshot(now, cancelled=True), now)
    assert not sync_preconditions(snapshot(now, refunds=1), now)
    assert not sync_preconditions(snapshot(now), now + timedelta(minutes=5))


def test_reports_separate_arithmetic_from_coverage() -> None:
    binding = CommerceSourceBinding()
    rows = [{"payment_id": str(index), "status": "SUCCEEDED"} for index in range(10)]
    rows.append({"payment_id": "pending", "status": "UNKNOWN"})
    complete = {"orders_complete": True, "payments_complete": True, "refunds_complete": True}
    data = business_health(
        binding,
        coverage=complete,
        orders=[],
        payments=rows,
        refunds=[],
        observed_at=datetime.now(UTC),
        grace_seconds=10,
    )
    assert data["payment_terminal_count"] == 10
    assert data["payment_unresolved_count"] == 1
    assert data["payment_failure_rate"] == 0.0
    incomplete = business_health(
        binding,
        coverage={**complete, "refunds_complete": False},
        orders=[],
        payments=rows,
        refunds=[],
        observed_at=datetime.now(UTC),
        grace_seconds=10,
    )
    assert incomplete["status"] == "UNKNOWN"
    assert incomplete["refund_payment_rate"] is None
    assert incomplete["payment_failure_rate"] is None


def test_strict_import_deduplicates_exact_rows_and_rejects_conflicting_ids() -> None:
    timestamp = "2026-12-01T01:00:00Z"
    csv = (
        "line_id,kind,reference,amount_minor,currency,occurred_at\n"
        f"payout,PAYOUT,PO-1,1000,VND,{timestamp}\n"
    )
    request = ImportRequest.model_validate(
        {
            "statement_ref": "ST-01",
            "batch_ref": "BAT-01",
            "source_kind": "SYNTHETIC_FIXTURE",
            "period_start": "2026-12-01T00:00:00Z",
            "period_end": "2026-12-02T00:00:00Z",
            "declared_complete": True,
            "csv_text": csv + csv.splitlines()[1],
        }
    )
    rows, fingerprint = parse_import(request)
    assert len(rows) == 1 and len(fingerprint) == 64
    for invalid in ("2000,VND", "1000,USD", "+1000,VND", "1000.0,VND"):
        text = csv + csv.splitlines()[1].replace("1000,VND", invalid)
        with pytest.raises(ValueError):
            parse_import(request.model_copy(update={"csv_text": text}))


def test_weak_or_foreign_traces_never_become_common_cause() -> None:
    at = datetime.now(UTC).isoformat()
    targets = [
        DetectedAnomaly(
            "D01", "PAYMENT_SYNC_MISMATCH", f"D01-{n}", "HIGH", f"ORD-{n}", f"PAY-{n}", {}, [], ""
        )
        for n in range(5)
    ]
    events = [
        {
            "event_id": f"EVT-{n}",
            "event_type": "DEMO_PAYMENT_CONFIRMED",
            "source_mode": "MOCK",
            "order_id": f"ORD-{n}",
            "payment_id": f"PAY-{n}",
            "occurred_at": at,
            "world_epoch": 2 if n == 3 else 1,
            "correlation_id": "LOOKALIKE" if n == 4 else "COMMON",
        }
        for n in range(5)
    ]
    result = correlated_payment_candidates(targets, events, epoch=1)
    assert len(result) == 1
    assert result[0]["order_refs"] == ["ORD-0", "ORD-1", "ORD-2"]
    assert result[0]["verified_cause"] is None


def test_regime_requires_complete_non_transitional_window() -> None:
    start = datetime.now(UTC)
    end = start + timedelta(minutes=1)
    live = {
        "status": "LIVE",
        "starts_at": (start - timedelta(minutes=1)).isoformat(),
        "ends_at": (end + timedelta(minutes=1)).isoformat(),
    }
    assert classify_regime([], start, end) == "NORMAL"
    assert classify_regime([live], start, end) == "LIVE"
    assert classify_regime([{**live, "starts_at": end.isoformat()}], start, end) == "NORMAL"
    assert (
        classify_regime(
            [{**live, "ends_at": (start + timedelta(seconds=5)).isoformat()}], start, end
        )
        == "UNKNOWN"
    )
    assert classify_regime([{**live, "status": "ENDED"}], start, end) == "UNKNOWN"


def test_unpaired_payment_does_not_claim_zero_backlog() -> None:
    data = business_health(
        CommerceSourceBinding(),
        coverage={"orders_complete": True, "payments_complete": True, "refunds_complete": True},
        orders=[],
        payments=[
            {
                "status": "SUCCEEDED",
                "payment_id": "PAY-1",
                "order_id": "ORD-MISSING",
                "is_synced_to_order": False,
            }
        ],
        refunds=[],
        observed_at=datetime.now(UTC),
        grace_seconds=10,
    )
    assert data["aged_unsynced_orders_or_payments"] is None
    assert data["status"] == "UNKNOWN"
