"""Isolated Subprocess Worker for Real MiniStore SQLAlchemy Sandbox (Prompt 17.0.3.1 Phase B & C).

Hard Invariants:
- ZERO benchmark-local fake recovery (`EventOutbox.status = DELIVERED` removed!).
- ZERO benchmark-local detector SQL heuristics (`D03_OUTBOX_STALL` removed!).
- Measures REAL monotonic latency (`setup_ms`, `fidelity_ms`, `end_to_end_ms`) via `perf_counter_ns()`.
- Returns full read-back `commerce_snapshot` so FinResolve's REAL production
  `app.monitoring.detectors.run_all_detectors(CommerceSnapshot)` executes in the FinResolve process!
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any


def _run_ministore_sandbox(payload: dict[str, Any]) -> dict[str, Any]:
    t_total0 = time.perf_counter_ns()
    ministore_backend = Path(payload["ministore_backend"])
    world = payload["world"]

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
        # Use realistic aged event timestamp (> grace_seconds) so production D06/D01 detectors see real age
        fault_occurred_at = now - timedelta(seconds=120)
        scope = world["scope"]
        sid = str(scope["session_id"])
        mid = str(scope["merchant_id"])
        epoch = int(scope.get("world_epoch") or 1)

        t_setup0 = time.perf_counter_ns()
        with get_sessionmaker()() as db:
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
                        created_at=fault_occurred_at,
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

            _event_type_map = {
                "PAYMENT_SUCCEEDED": "ORDER_UPDATED",
                "ORDER_STATE_CHANGED": "ORDER_UPDATED",
                "PAYMENT_SYNC": "ORDER_UPDATED",
                "WEBHOOK_DISPATCH": "ORDER_UPDATED",
            }
            for ob in world.get("outbox_events", []):
                ce_id = f"CE-{ob['id']}"
                ev_id = f"EV-{ob['id']}"
                mapped_type = _event_type_map.get(str(ob["event_type"]), str(ob["event_type"]))
                db.add(
                    CommerceEvent(
                        id=ce_id,
                        event_id=ev_id,
                        event_type=mapped_type,
                        merchant_id=mid,
                        commerce_session_id=sid,
                        finresolve_session_id=sid,
                        world_epoch=epoch,
                        order_id=ob.get("order_id"),
                        occurred_at=fault_occurred_at,
                        payload_json={"stalled_seconds": ob.get("stalled_seconds", 120)},
                    )
                )
                db.flush()
                db.add(
                    EventOutbox(
                        id=str(ob["id"]),
                        commerce_event_id=ce_id,
                        event_id=ev_id,
                        event_type=mapped_type,
                        status=str(ob["status"]),
                        attempts=int(ob.get("retry_count") or 0),
                    )
                )
            db.commit()
            setup_ms = round((time.perf_counter_ns() - t_setup0) / 1_000_000.0, 3)

            # Section 11: Full Read-Back Source Fidelity Verification
            t_fid0 = time.perf_counter_ns()
            mismatches: list[str] = []
            for o in world.get("orders", []):
                row = db.get(Order, str(o["id"]))
                if row is None:
                    mismatches.append(f"MINISTORE_MISSING_ORDER:{o['id']}")
                elif (
                    row.status != str(o["status"])
                    or row.payment_status != str(o["payment_status"])
                    or int(row.total_vnd) != int(o["amount"])
                    or int(row.version) != int(o.get("version") or 1)
                    or row.commerce_session_id != str(o["session_id"])
                ):
                    mismatches.append(f"MINISTORE_ORDER_MISMATCH:{o['id']}")
            for p in world.get("payments", []):
                row = db.get(Payment, str(p["id"]))
                if row is None or row.status != str(p["status"]) or int(row.amount_vnd) != int(p["amount"]):
                    mismatches.append(f"MINISTORE_PAYMENT_MISMATCH:{p['id']}")
            for inv in world.get("inventory_levels", []):
                row = db.get(Inventory, str(inv["id"]))
                if row is None or int(row.on_hand_qty) != int(inv["on_hand"]) or int(row.reserved_qty) != int(inv["reserved"]):
                    mismatches.append(f"MINISTORE_INVENTORY_MISMATCH:{inv['id']}")
            for ob in world.get("outbox_events", []):
                row = db.get(EventOutbox, str(ob["id"]))
                if row is None or row.status != str(ob["status"]) or int(row.attempts) != int(ob.get("retry_count") or 0):
                    mismatches.append(f"MINISTORE_OUTBOX_MISMATCH:{ob['id']}")
            fidelity_ms = round((time.perf_counter_ns() - t_fid0) / 1_000_000.0, 3)

            orders_all = db.scalars(select(Order)).all()
            payments_all = db.scalars(select(Payment)).all()
            inv_all = db.scalars(select(Inventory)).all()
            outbox_all = db.scalars(select(EventOutbox)).all()
            events_all = db.scalars(select(CommerceEvent)).all()
            cmds_all = db.scalars(select(ReceivedRecoveryCommand)).all()

            snap = {
                "queried_tables": ["orders", "payments", "refunds", "inventory_levels", "outbox_events", "recovery_commands"],
                "world_epoch": epoch,
                "orders": [
                    {"id": o.id, "session_id": o.commerce_session_id, "merchant_id": o.merchant_id, "status": o.status, "payment_status": o.payment_status, "amount": o.total_vnd, "version": o.version, "created_at": o.created_at.isoformat()}
                    for o in orders_all
                ],
                "payments": [
                    {"id": p.id, "payment_id": p.id, "order_id": p.order_id, "session_id": p.commerce_session_id, "merchant_id": p.merchant_id, "status": "SUCCEEDED" if p.status == "SUCCESS" else p.status, "amount": p.amount_vnd, "provider": p.provider, "verification_source": "PROVIDER_QUERY"}
                    for p in payments_all
                ],
                "refunds": [],
                "inventory_levels": [
                    {"id": i.id, "merchant_id": i.merchant_id, "on_hand": i.on_hand_qty, "reserved": i.reserved_qty, "version": i.version}
                    for i in inv_all
                ],
                "outbox_events": [
                    {"id": e.id, "event_id": e.event_id, "event_type": e.event_type, "status": e.status, "attempts": e.attempts}
                    for e in outbox_all
                ],
                "remote_events": [
                    {
                        "event_id": ce.event_id,
                        "event_type": ce.event_type,
                        "order_id": ce.order_id,
                        "occurred_at": ce.occurred_at.isoformat(),
                        "outbox_status": next((ob.status for ob in outbox_all if ob.commerce_event_id == ce.id), "UNKNOWN"),
                    }
                    for ce in events_all
                ],
                "executions": [{"id": c.id, "state": c.status} for c in cmds_all],
                "events": [],
                "approvals": [],
            }

            end_to_end_ms = round((time.perf_counter_ns() - t_total0) / 1_000_000.0, 3)
            out = {
                "fidelity_ok": len(mismatches) == 0,
                "fidelity_mismatches": mismatches,
                "fault_occurred_at": fault_occurred_at.isoformat(),
                "observed_at": now.isoformat(),
                "timing": {
                    "setup_ms": setup_ms,
                    "fidelity_ms": fidelity_ms,
                    "end_to_end_ms": end_to_end_ms,
                },
                "snapshot": snap,
            }
        engine.dispose()
        return out


if __name__ == "__main__":
    req = json.loads(sys.stdin.read())
    print(json.dumps(_run_ministore_sandbox(req), default=str))
