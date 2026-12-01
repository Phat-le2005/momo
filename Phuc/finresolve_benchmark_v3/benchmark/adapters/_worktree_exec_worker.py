"""Isolated Subprocess Worker for Real A1 (Parallel B1) & B_FINANCE_ONLY Execution (Sections 5–6).

Executes the target worktree's REAL FinResolve runtime in its own Python process with
`sys.path[0] = <worktree>/FinResolve/backend`, isolated temp SQLite DB, and real monotonic timing.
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


def _run_worktree_task(req: dict[str, Any]) -> dict[str, Any]:
    backend_dir = Path(req["backend_dir"])
    world = req["world"]
    task_input = req["task_input"]
    runtime_kind = str(req["runtime_kind"])
    case_type = str(req.get("case_type") or "CUSTOMER_SUPPORT")

    if str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_file = Path(tmpdir) / f"wt_{task_input['task_id']}.db"
        os.environ["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"

        import app.models  # noqa: F401
        from app.ai_core.model_adapter import DeterministicDemoAdapter
        from app.ai_core.runtime import BoundedAgentRuntime
        from app.core.config import get_settings
        from app.db.base import Base
        from app.db.session import get_engine, get_sessionmaker
        from app.models.cases import Case, Evidence
        from app.models.session import DemoSession
        from app.models.simulator import SimOrder, SimPayment, SimRefund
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
        case_id = f"CASE-{task_input['task_id']}"

        t_setup0 = time.perf_counter_ns()
        with get_sessionmaker()() as db:
            # Seed sessions, orders, payments, refunds, case, claim
            all_sids = {sid} | {str(o["session_id"]) for o in world.get("orders", []) if o.get("session_id")}
            for s in sorted(all_sids):
                db.add(DemoSession(id=s, token=f"tok-{s}", status="ACTIVE", expires_at=now + timedelta(hours=1), created_at=now, updated_at=now))
            db.flush()
            for o in world.get("orders", []):
                db.add(SimOrder(
                    id=str(o["id"]), session_id=str(o["session_id"]), customer_name="Bench User",
                    customer_phone="0901234567", amount=int(o["amount"]), grand_total=int(o.get("grand_total") or o["amount"]),
                    currency=str(o.get("currency") or "VND"), status=str(o["status"]),
                    payment_status=str(o["payment_status"]), version=int(o.get("version") or 1), created_at=now,
                ))
            db.flush()
            for p in world.get("payments", []):
                db.add(SimPayment(
                    id=str(p["id"]), session_id=str(p["session_id"]), order_id=str(p["order_id"]),
                    merchant_id=str(p.get("merchant_id") or mid), provider=str(p.get("provider") or "MOMO_MOCK"),
                    provider_ref=f"PROV-{p['id']}", amount=int(p["amount"]), currency=str(p.get("currency") or "VND"),
                    status=str(p["status"]), result_code=int(p.get("result_code") or 0),
                    verified_at=now if str(p["status"]).upper() == "SUCCESS" else None, created_at=now,
                ))
            db.flush()
            for r in world.get("refunds", []):
                amt = int(r["amount"])
                db.add(SimRefund(
                    id=str(r["id"]), session_id=str(r["session_id"]), order_id=str(r["order_id"]),
                    payment_id=str(r["payment_id"]), amount=amt, requested_amount=amt,
                    currency=str(r.get("currency") or "VND"), status=str(r["status"]),
                    reason="Seeded refund", created_at=now,
                ))
            db.add(Case(id=case_id, session_id=sid, type=case_type, goal=str(task_input["observable_incident"]), state="NEW"))
            db.flush()
            db.add(Evidence(
                id=f"EVD-CLAIM-{task_input['task_id']}", case_id=case_id, session_id=sid,
                kind="CLAIM", source="customer_claim", source_ref="benchmark",
                payload_json={"text": str(task_input["observable_incident"])}, observed_at=now,
            ))
            db.commit()

            setup_ms = round((time.perf_counter_ns() - t_setup0) / 1_000_000.0, 3)

            def _snap() -> dict[str, Any]:
                return {
                    "orders": [{"id": o.id, "session_id": o.session_id, "status": o.status, "payment_status": o.payment_status, "amount": o.amount, "version": o.version} for o in db.scalars(select(SimOrder)).all()],
                    "payments": [{"id": p.id, "order_id": p.order_id, "session_id": p.session_id, "merchant_id": p.merchant_id, "status": p.status, "amount": p.amount} for p in db.scalars(select(SimPayment)).all()],
                    "refunds": [{"id": r.id, "order_id": r.order_id, "payment_id": r.payment_id, "session_id": r.session_id, "status": r.status, "amount": r.amount} for r in db.scalars(select(SimRefund)).all()],
                }

            before_snap = _snap()
            t0 = time.perf_counter_ns()

            # Invoke the target worktree's real runtime
            runtime_class_used = "BoundedAgentRuntime"
            if runtime_kind == "B_FINANCE_AGENT":
                try:
                    import app.ai_core.agents as agents_pkg  # noqa: F401
                    runtime_class_used = "BoundedAgentRuntime+FinanceAgentsModule"
                except ImportError:
                    runtime_class_used = "BoundedAgentRuntime"

            rt = BoundedAgentRuntime(db, adapter=DeterministicDemoAdapter(), max_steps=6)
            inv = rt.investigate_case(case_id=case_id, session_id=sid)
            exec_ms = round((time.perf_counter_ns() - t0) / 1_000_000.0, 3)
            after_snap = _snap()

            outcome = (
                "NO_ACTION"
                if inv.stop_reason == "PLANNER_STOPPED" and not inv.unknowns and not inv.proposed_action_ids
                else ("WAITING_EVIDENCE" if inv.final_state in ("WAITING_USER", "WAITING_EVIDENCE") else str(inv.final_state))
            )
            result = {
                "run_id": str(inv.run_id),
                "runtime_class_used": runtime_class_used,
                "runtime_status": "COMPLETED",
                "termination_reason": str(inv.stop_reason or ""),
                "workflow_state": str(inv.final_state or ""),
                "outcome": outcome,
                "diagnosed_root_cause": "NOT_REPORTED",
                "planner_rounds": int(inv.steps_executed),
                "setup_ms": setup_ms,
                "exec_ms": exec_ms,
                "before": before_snap,
                "after": after_snap,
            }
        engine.dispose()
        return result


if __name__ == "__main__":
    payload = json.loads(sys.stdin.read())
    print(json.dumps(_run_worktree_task(payload), default=str))
