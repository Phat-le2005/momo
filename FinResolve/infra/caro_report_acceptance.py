"""J-F evidence using separate MiniStore and FinResolve Compose databases."""

import json
import os
import sys
from datetime import UTC, datetime, timedelta

import httpx

PROJECT = "finresolve-caro-c07"


def seed_windows() -> None:
    from app.chaos.engine import inject_blind_challenge_fault
    from app.db.session import get_sessionmaker
    from app.models.entities import Inventory, LiveSession, Payment
    from app.services.events import record_commerce_event
    from app.services.sync import sync_confirmed_payments_to_orders
    from sqlalchemy import select, update

    with get_sessionmaker()() as db:
        merchant_id = "MERCHANT_FINSHOP_01"
        # This disposable fixture owns its stock and quota; no previous checkout affects it.
        db.execute(
            update(Inventory)
            .where(Inventory.merchant_id == merchant_id)
            .values(on_hand_qty=Inventory.on_hand_qty + 100)
        )
        db.commit()
        cohorts = [
            [
                inject_blind_challenge_fault(
                    db, family="C01", seed=9600 + offset + i, background_orders=0
                )
                for i in range(count)
            ]
            for offset, count in ((0, 2), (20, 10), (40, 15))
        ]
        for _ in range(2):
            sync_confirmed_payments_to_orders(db, limit=25)

        end = datetime.now(UTC).replace(second=0, microsecond=0)
        starts = [end - timedelta(minutes=i) for i in (3, 2, 1)]
        live = db.scalar(
            select(LiveSession).where(LiveSession.merchant_id == merchant_id).limit(1)
        )
        assert live is not None
        live.status = "LIVE"
        live.starts_at = starts[0] - timedelta(minutes=1)
        live.ends_at = end + timedelta(minutes=10)
        for start, fixtures, refunded_count in zip(
            starts, cohorts, (0, 2, 3), strict=True
        ):
            for i, fixture in enumerate(fixtures):
                payment = db.get(Payment, fixture.affected_payment_id)
                assert payment is not None and payment.is_synced_to_order
                for event_type, second in (
                    (("PAYMENT_SUCCEEDED", 3 + i), ("REFUND_COMPLETED", 25 + i))
                    if i < refunded_count
                    else (("PAYMENT_SUCCEEDED", 3 + i),)
                ):
                    message, _ = record_commerce_event(
                        db,
                        merchant_id=fixture.merchant_id,
                        commerce_session_id=fixture.commerce_session_id,
                        world_epoch=fixture.world_epoch,
                        event_type=event_type,
                        order_id=fixture.affected_order_id,
                        payment_id=fixture.affected_payment_id,
                    )
                    message.occurred_at = start + timedelta(seconds=second)
        db.commit()
    print(end.isoformat())


def verify_windows(end: datetime) -> None:
    from app.db.session import get_sessionmaker
    from app.models import CommerceSourceBinding
    from app.monitoring.caro_health import classify_regime, window_health
    from app.monitoring.service import build_connector_for_binding
    from sqlalchemy import select

    experience = "http://api:8000/api/v1/experience"
    credentials = {"X-Operator-Token": os.environ["EXPERIENCE_OPERATOR_TOKEN"]}
    with httpx.Client(timeout=20) as client:
        boot = client.post(experience + "/bootstrap", headers=credentials, json={})
        boot.raise_for_status()
        session = boot.json()["session"]
        assert session["workspace_role"] == "CONTROLLER"
        headers = {"X-Demo-Session": session["token"]}
        with get_sessionmaker()() as db:
            row = db.scalar(
                select(CommerceSourceBinding).where(
                    CommerceSourceBinding.session_id == session["session_id"],
                    CommerceSourceBinding.is_enabled.is_(True),
                )
            )
            assert row is not None
            connector = build_connector_for_binding(row)
            observed = []
            for minutes in (4, 3, 2, 1):
                start = end - timedelta(minutes=minutes)
                closing = start + timedelta(minutes=1)
                source = connector.get_business_window(start, closing)
                regime = classify_regime(
                    connector.get_live_sessions()["data"], start, closing
                )
                observed.append(
                    window_health(source, regime=regime, observed_backlog=0)
                )
        empty, low, baseline, expanded = observed
        assert empty["terminal"] == 0 and empty["payment_failure_rate"] is None
        assert low["terminal"] == 2 and low["status"] == "MONITORING_LOW_VOLUME"
        assert (
            low["payment_failure_rate"] is None and low["refund_payment_rate"] is None
        )
        assert (baseline["terminal"], expanded["terminal"]) == (10, 15)
        assert (
            baseline["refund_activity_payments"],
            expanded["refund_activity_payments"],
        ) == (2, 3)
        assert baseline["refund_payment_rate"] == expanded["refund_payment_rate"] == 0.2
        assert baseline["status"] == expanded["status"] == "OBSERVED"
        scan = client.post(experience + "/scan", headers=headers)
        scan.raise_for_status()
        health = client.get(experience + "/caro/health", headers=headers)
        health.raise_for_status()
        projection = health.json()["window"]
        assert projection["status"] != "DEGRADED"
        impact = client.get(experience + "/analytics/guardian-impact", headers=headers)
        impact.raise_for_status()
        report = impact.json()["commerce"]
        assert "transaction_values" in report and "first_decision_latency_ms" in report
        assert report["resources"]["generate_attempts"] is None
    print(
        json.dumps(
            {
                "baseline_terminal": baseline["terminal"],
                "expanded_terminal": expanded["terminal"],
                "baseline_refund_activity": baseline["refund_activity_payments"],
                "expanded_refund_activity": expanded["refund_activity_payments"],
                "refund_payment_rate": expanded["refund_payment_rate"],
                "low_volume_status": low["status"],
                "zero_denominator_failure_rate": empty["payment_failure_rate"],
                "monitor_window": projection,
                "reports_use_unknown_with_no_model_ledger": True,
            }
        )
    )


if __name__ == "__main__":
    if os.getenv("CARO_ACCEPTANCE_PROJECT") != PROJECT:
        raise SystemExit("requires a disposable CARO report project")
    if sys.argv[1] == "seed":
        seed_windows()
    elif sys.argv[1] == "verify":
        verify_windows(datetime.fromisoformat(sys.argv[2]))
    else:
        raise SystemExit("expected seed or verify")
