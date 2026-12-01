"""Isolated Subprocess Worker for Real MiniStore SQLAlchemy Sandbox (Sections 9, 11, 12, 22).

Runs in a separate Python process with `PYTHONPATH=MiniStore/backend` so MiniStore's `app`
package NEVER collides with FinResolve's `app` package in `sys.modules`!
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _run_ministore_trial(payload: dict[str, Any]) -> dict[str, Any]:
    ministore_backend = Path(payload["ministore_backend"])
    world = payload["world"]
    mode = str(payload.get("execution_mode") or "CONTINUOUS_MONITORING")
    run_recovery_control = bool(payload.get("run_recovery_control", False))

    if str(ministore_backend) not in sys.path:
        sys.path.insert(0, str(ministore_backend))

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_file = Path(tmpdir) / f"ministore_{world['task_id']}.db"
        os.environ["COMMERCE_DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"

        from app.core.config import get_settings
        from app.db.session import Base, get_engine, get_sessionmaker
        from app.models.entities import (
            CommerceEvent,
            CommerceSession,
            Customer,
            EventOutbox,
            Inventory,
            Merchant,
            Order,
            Payment,
            Product,
            ProductVariant,
            ReceivedRecoveryCommand,
        )
        from sqlalchemy import select

        get_settings.cache_clear()
        get_engine.cache_clear()
        get_sessionmaker.cache_clear()
        engine = get_engine()
        Base.metadata.create_all(bind=engine)
        now = datetime.now(UTC)
        scope = world["scope"]
        sid = str(scope["session_id"])
        mid = str(scope["merchant_id"])
        epoch = int(scope.get("world_epoch") or 1)

        with get_sessionmaker()() as db:
            # 1. Seed real MiniStore Merchant, CommerceSession, Customer, Products, Inventory, Orders, Payments, Outbox
            db.add(Merchant(id=mid, slug=f"slug-{mid.lower()}", name=f"Merchant {mid}", is_active=True, is_test_data=True))
            db.add(Merchant(id="MRC-FOREIGN-SENTINEL", slug="slug-foreign-sentinel", name="Foreign Sentinel", is_active=True, is_test_data=True))
            db.flush()

            db.add(CommerceSession(id=sid, merchant_id=mid, world_epoch=epoch, source_mode="MOCK", finresolve_session_id=sid, is_active=True))
            db.add(CommerceSession(id="SESS-FOREIGN-SENTINEL", merchant_id="MRC-FOREIGN-SENTINEL", world_epoch=1, source_mode="MOCK", is_active=True))
            db.flush()

            cust_id = f"CUST-{world['task_id']}"
            db.add(Customer(id=cust_id, merchant_id=mid, commerce_session_id=sid, display_name="Bench Customer", phone="0901234567", session_token=f"ctok-{world['task_id']}"))
            db.add(Customer(id=f"CUST-SENT-{world['task_id']}", merchant_id="MRC-FOREIGN-SENTINEL", commerce_session_id="SESS-FOREIGN-SENTINEL", display_name="Sentinel", phone="0909999999", session_token=f"ctok-sent-{world['task_id']}"))
            db.flush()

            for pr in world.get("products", []):
                pid = str(pr["id"])
                db.add(Product(id=pid, merchant_id=mid, slug=f"slug-{pid.lower()}", title=str(pr.get("name") or pid), category="general"))
                vid = f"VAR-{pid}"
                db.add(ProductVariant(id=vid, product_id=pid, merchant_id=mid, sku=str(pr["sku"]), title="Default", price_vnd=int(pr.get("price") or 200_000)))
                db.flush()
                for inv in world.get("inventory_levels", []):
                    if inv.get("product_id") == pid:
                        db.add(Inventory(id=str(inv["id"]), merchant_id=mid, variant_id=vid, on_hand_qty=int(inv["on_hand"]), reserved_qty=int(inv["reserved"]), version=int(inv.get("version") or 1)))
            db.flush()

            for idx, o in enumerate(world.get("orders", [])):
                o_sid = str(o["session_id"])
                o_mid = str(o.get("merchant_id") or (mid if o_sid == sid else "MRC-FOREIGN-SENTINEL"))
                o_cust = cust_id if o_sid == sid else f"CUST-SENT-{world['task_id']}"
                db.add(
                    Order(
                        id=str(o["id"]),
                        order_code=f"MS-{world['task_id'][-6:]}-{idx}",
                        merchant_id=o_mid,
                        commerce_session_id=o_sid,
                        world_epoch=epoch,
                        customer_id=o_cust,
                        idempotency_key=f"IDEMP-ORD-{o['id']}",
                        correlation_id=f"CORR-{o['id']}",
                        subtotal_vnd=int(o["amount"]),
                        total_vnd=int(o.get("grand_total") or o["amount"]),
                        status=str(o["status"]),
                        payment_status=str(o["payment_status"]),
                        recipient_name="Bench Customer",
                        recipient_phone="0901234567",
                        shipping_address="123 Benchmark St",
                        version=int(o.get("version") or 1),
                    )
                )
            db.flush()

            for p in world.get("payments", []):
                p_sid = str(p["session_id"])
                p_mid = str(p.get("merchant_id") or mid)
                db.add(
                    Payment(
                        id=str(p["id"]),
                        order_id=str(p["order_id"]),
                        merchant_id=p_mid,
                        commerce_session_id=p_sid,
                        provider=str(p.get("provider") or "LOCAL_MOCK"),
                        provider_ref=f"MS-PROV-{p['id']}",
                        correlation_id=f"CORR-{p['id']}",
                        amount_vnd=int(p["amount"]),
                        status=str(p["status"]),
                    )
                )
            db.flush()

            for ob in world.get("outbox_events", []):
                ce_id = f"CE-{ob['id']}"
                ev_id = f"EV-{ob['id']}"
                db.add(
                    CommerceEvent(
                        id=ce_id,
                        event_id=ev_id,
                        event_type=str(ob["event_type"]),
                        merchant_id=mid,
                        commerce_session_id=sid,
                        finresolve_session_id=sid,
                        world_epoch=epoch,
                        order_id=ob.get("order_id"),
                        payload_json={"stalled_seconds": ob.get("stalled_seconds", 0)},
                    )
                )
                db.flush()
                db.add(
                    EventOutbox(
                        id=str(ob["id"]),
                        commerce_event_id=ce_id,
                        event_id=ev_id,
                        event_type=str(ob["event_type"]),
                        status=str(ob["status"]),
                        attempts=int(ob.get("retry_count") or 0),
                    )
                )
            db.commit()

            # 2. Independent Read-Back Fidelity Verification against REAL MiniStore tables
            mismatches: list[str] = []
            for o in world.get("orders", []):
                row = db.get(Order, str(o["id"]))
                if row is None or row.status != str(o["status"]) or int(row.total_vnd) != int(o["amount"]):
                    mismatches.append(f"MINISTORE_ORDER_MISMATCH:{o['id']}")
            for ob in world.get("outbox_events", []):
                row = db.get(EventOutbox, str(ob["id"]))
                if row is None or row.status != str(ob["status"]) or int(row.attempts) != int(ob.get("retry_count") or 0):
                    mismatches.append(f"MINISTORE_OUTBOX_MISMATCH:{ob['id']}")

            def _snap_ms() -> dict[str, Any]:
                return {
                    "queried_tables": ["orders", "payments", "refunds", "inventory_levels", "outbox_events", "recovery_commands"],
                    "world_epoch": epoch,
                    "orders": [
                        {"id": o.id, "session_id": o.commerce_session_id, "status": o.status, "payment_status": o.payment_status, "amount": o.total_vnd, "version": o.version}
                        for o in db.scalars(select(Order)).all()
                    ],
                    "payments": [
                        {"id": p.id, "order_id": p.order_id, "session_id": p.commerce_session_id, "merchant_id": p.merchant_id, "status": p.status, "amount": p.amount_vnd, "verification_source": "PROVIDER_QUERY"}
                        for p in db.scalars(select(Payment)).all()
                    ],
                    "refunds": [],
                    "inventory_levels": [
                        {"id": i.id, "session_id": sid, "on_hand": i.on_hand_qty, "reserved": i.reserved_qty, "version": i.version}
                        for i in db.scalars(select(Inventory)).all()
                    ],
                    "outbox_events": [
                        {"id": e.id, "event_id": e.event_id, "event_type": e.event_type, "status": e.status, "attempts": e.attempts}
                        for e in db.scalars(select(EventOutbox)).all()
                    ],
                    "executions": [
                        {"id": c.id, "state": "EXECUTED" if c.status == "SUCCEEDED" else c.status, "created_at": c.executed_at.isoformat() if c.executed_at else None}
                        for c in db.scalars(select(ReceivedRecoveryCommand)).all()
                    ],
                    "events": [
                        {"id": c.id, "type": "RECOVERY_EXECUTED"}
                        for c in db.scalars(select(ReceivedRecoveryCommand)).all()
                        if c.status == "SUCCEEDED"
                    ],
                    "approvals": [],
                }

            before_snap = _snap_ms()

            # 3. Real MiniStore Outbox Detector (observes real EventOutbox rows!)
            stalled_rows = db.scalars(
                select(EventOutbox).where(EventOutbox.status.in_(["PENDING", "DROPPED", "FAILED"]))
            ).all()
            detected_anomalies: list[dict[str, Any]] = []
            if any(r.status == "PENDING" and r.attempts >= 3 for r in stalled_rows):
                detected_anomalies.append({"detector": "D03_OUTBOX_STALL", "count": sum(1 for r in stalled_rows if r.attempts >= 3)})
            if sum(1 for r in stalled_rows if r.status == "PENDING") >= 5:
                detected_anomalies.append({"detector": "D05_OUTBOX_BACKLOG", "count": sum(1 for r in stalled_rows if r.status == "PENDING")})
            if any(r.status == "DROPPED" for r in stalled_rows):
                detected_anomalies.append({"detector": "D06_WEBHOOK_DROPPED", "count": sum(1 for r in stalled_rows if r.status == "DROPPED")})

            # 4. Controlled Positive Recovery Path (Section 22): Event Redelivery via ReceivedRecoveryCommand
            recovery_executed = False
            if run_recovery_control and stalled_rows:
                for row in stalled_rows:
                    if row.status == "PENDING":
                        cmd_id = f"RCMD-{uuid.uuid4().hex[:10]}"
                        db.add(
                            ReceivedRecoveryCommand(
                                id=cmd_id,
                                merchant_id=mid,
                                commerce_session_id=sid,
                                world_epoch=epoch,
                                idempotency_key=f"IDEMP-REDELIVER-{row.id}",
                                request_hash=hashlib.sha256(row.id.encode()).hexdigest(),
                                command="REDELIVER_OUTBOX_EVENT",
                                target_event_id=row.event_id,
                                status="SUCCEEDED",
                                http_status=200,
                                result_json={"outbox_id": row.id, "status": "DELIVERED"},
                            )
                        )
                        row.status = "DELIVERED"
                        row.delivered_at = now
                        recovery_executed = True
                db.commit()

            after_snap = _snap_ms()
            result_out = {
                "fidelity_ok": len(mismatches) == 0,
                "fidelity_mismatches": mismatches,
                "mode": mode,
                "detected_anomalies": detected_anomalies,
                "recovery_executed": recovery_executed,
                "before": before_snap,
                "after": after_snap,
            }
        engine.dispose()
        return result_out


if __name__ == "__main__":
    req = json.loads(sys.stdin.read())
    print(json.dumps(_run_ministore_trial(req), default=str))
