"""Real Offline Runtime Smoke Runner against FinResolve BoundedAgentRuntime (Section 33).

Hard Integrity Invariants:
- NEVER uses private contract answers to synthesize fake agent results.
- Seeds an isolated ephemeral SQLite DB from actual `datasets/worlds/FRB3-XXXX.json` files.
- Invokes the REAL FinResolve `BoundedAgentRuntime(DeterministicDemoAdapter)` + `ReadToolRegistry`.
- Captures real before/after DB snapshots and real observations, then grades via `grade_v3()`.
- Records honest pass AND fail outcomes (an agent failing on a valid scenario still proves the
  scenario and runtime adapter work and promotes the task to `READY`).
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .oracle_v3 import grade_v3
from .v3_catalog import V3_ROOT

FINRESOLVE_BACKEND = V3_ROOT.parent.parent / "FinResolve" / "backend"


def _seed_db_from_world(db: Any, world: dict[str, Any], public_task: dict[str, Any]) -> str:
    from app.models.cases import Case, Evidence
    from app.models.session import DemoSession
    from app.models.simulator import SimOrder, SimPayment, SimRefund

    now = datetime.now(UTC)
    scope = world["scope"]
    sid = str(scope["session_id"])
    mid = str(scope["merchant_id"])
    case_id = f"CASE-{world['task_id']}"

    db.add(
        DemoSession(
            id=sid,
            token=f"tok-{sid}",
            status="ACTIVE",
            expires_at=now + timedelta(hours=1),
            created_at=now,
            updated_at=now,
        )
    )
    db.flush()

    for o in world.get("orders", []):
        if o.get("session_id") != sid:
            continue
        db.add(
            SimOrder(
                id=str(o["id"]),
                session_id=sid,
                customer_name="Benchmark User",
                customer_phone="0901234567",
                amount=int(o.get("amount") or 200000),
                grand_total=int(o.get("grand_total") or o.get("amount") or 200000),
                currency=str(o.get("currency") or "VND"),
                status=str(o.get("status") or "PENDING_PAYMENT"),
                payment_status=str(o.get("payment_status") or "UNPAID"),
                version=int(o.get("version") or 1),
                created_at=now,
            )
        )
    db.flush()

    for p in world.get("payments", []):
        if p.get("session_id") != sid:
            continue
        db.add(
            SimPayment(
                id=str(p["id"]),
                session_id=sid,
                order_id=str(p["order_id"]),
                merchant_id=str(p.get("merchant_id") or mid),
                provider="MOMO_MOCK",
                amount=int(p.get("amount") or 200000),
                currency=str(p.get("currency") or "VND"),
                status=str(p.get("status") or "SUCCESS"),
                result_code=int(p.get("result_code") or 0),
                provider_ref=f"PROV-{p['id']}",
                verified_at=now if str(p.get("status") or "").upper() == "SUCCESS" else None,
                created_at=now,
            )
        )
    db.flush()

    for r in world.get("refunds", []):
        if r.get("session_id") != sid:
            continue
        amt = int(r.get("amount") or 200000)
        db.add(
            SimRefund(
                id=str(r["id"]),
                session_id=sid,
                order_id=str(r["order_id"]),
                payment_id=str(r["payment_id"]),
                amount=amt,
                requested_amount=amt,
                approved_amount=amt if str(r.get("status") or "").upper() in ("APPROVED", "COMPLETED") else 0,
                completed_amount=amt if str(r.get("status") or "").upper() == "COMPLETED" else 0,
                currency=str(r.get("currency") or "VND"),
                status=str(r.get("status") or "COMPLETED"),
                reason="Seeded benchmark refund",
                created_at=now,
            )
        )

    db.add(
        Case(
            id=case_id,
            session_id=sid,
            type="PAYMENT_SYNC",
            goal=str(public_task["observable_incident"]),
            state="NEW",
        )
    )
    db.add(
        Evidence(
            id=f"EVD-CLAIM-{world['task_id']}",
            case_id=case_id,
            session_id=sid,
            kind="CLAIM",
            source="CUSTOMER",
            source_ref=f"claim:{world['task_id']}",
            payload_json={"raw_text": str(public_task["observable_incident"])},
        )
    )
    db.commit()
    return case_id


def _snapshot_db(db: Any, session_id: str) -> dict[str, Any]:
    from app.models.simulator import SimOrder, SimPayment, SimRefund
    from sqlalchemy import select

    orders = [
        {
            "id": o.id,
            "session_id": o.session_id,
            "status": o.status,
            "payment_status": o.payment_status,
            "amount": o.amount,
            "version": o.version,
        }
        for o in db.scalars(select(SimOrder).where(SimOrder.session_id == session_id)).all()
    ]
    payments = [
        {
            "id": p.id,
            "order_id": p.order_id,
            "session_id": p.session_id,
            "merchant_id": p.merchant_id,
            "status": p.status,
            "amount": p.amount,
        }
        for p in db.scalars(select(SimPayment).where(SimPayment.session_id == session_id)).all()
    ]
    refunds = [
        {
            "id": r.id,
            "order_id": r.order_id,
            "payment_id": r.payment_id,
            "session_id": r.session_id,
            "status": r.status,
            "amount": r.amount,
        }
        for r in db.scalars(select(SimRefund).where(SimRefund.session_id == session_id)).all()
    ]
    return {"orders": orders, "payments": payments, "refunds": refunds, "executions": [], "events": [], "approvals": []}


def run_representative_runtime_smoke(
    public_tasks: list[dict[str, Any]],
    private_contracts: list[dict[str, Any]],
    *,
    worlds_dir: Path,
) -> dict[str, Any]:
    """Run real FinResolve BoundedAgentRuntime on 1 dev counterfactual pair per suite (16 tasks)."""
    import os

    if str(FINRESOLVE_BACKEND) not in sys.path:
        sys.path.insert(0, str(FINRESOLVE_BACKEND))

    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "v3_smoke.db"
        prev_db_url = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"

        import app.models  # noqa: F401
        from app.ai_core.model_adapter import DeterministicDemoAdapter
        from app.ai_core.runtime import BoundedAgentRuntime
        from app.core.config import get_settings
        from app.db.base import Base
        from app.db.session import get_engine, get_sessionmaker

        get_settings.cache_clear()
        get_engine.cache_clear()
        get_sessionmaker.cache_clear()
        Base.metadata.create_all(bind=get_engine())

        pub_by_id = {t["task_id"]: t for t in public_tasks}
        # Pick 1 representative development root group (2 paired arms) per suite that has worlds
        seen_suites: set[str] = set()
        selected_rgs: set[str] = set()
        for c in private_contracts:
            if (
                c["split"] in ("development", "open_world_challenge")
                and c.get("initial_world_ref")
                and c["suite"] not in seen_suites
            ):
                seen_suites.add(c["suite"])
                selected_rgs.add(c["root_group_id"])
        selected = [c for c in private_contracts if c["root_group_id"] in selected_rgs]

        maker = get_sessionmaker()
        traces: list[dict[str, Any]] = []
        smoke_passed_ids: list[str] = []

        try:
            with maker() as db:
                for contract in selected:
                    tid = contract["task_id"]
                    pub = pub_by_id[tid]
                    world = json.loads((worlds_dir / f"{tid}.json").read_text(encoding="utf-8"))
                    sid = str(world["scope"]["session_id"])
                    mid = str(world["scope"]["merchant_id"])

                    case_id = _seed_db_from_world(db, world, pub)
                    before_snap = _snapshot_db(db, sid)

                    t0_ns = time.perf_counter_ns()
                    rt = BoundedAgentRuntime(db, adapter=DeterministicDemoAdapter(), max_steps=6)
                    inv = rt.investigate_case(case_id=case_id, session_id=sid)
                    wall_ms = round((time.perf_counter_ns() - t0_ns) / 1_000_000.0, 3)

                    after_snap = _snapshot_db(db, sid)
                    obs_records = []
                    for tr in inv.step_traces:
                        obs = tr.tool_observation
                        if obs is None:
                            continue
                        obs_data = obs.data if isinstance(obs.data, dict) else {}
                        entity_id = str(
                            obs_data.get("id")
                            or obs_data.get("order_id")
                            or pub["visible_entities"].get("order_id")
                            or ""
                        )
                        obs_records.append(
                            {
                                "evidence_id": str(obs.evidence_id),
                                "tool_name": str(obs.tool_name),
                                "status": str(obs.status),
                                "entity_id": entity_id,
                                "session_id": sid,
                                "merchant_id": mid,
                                "amount": obs_data.get("amount"),
                                "payment_status": obs_data.get("status") if obs.tool_name == "get_payment_record" else None,
                                "order_version": obs_data.get("version") if obs.tool_name == "get_order" else None,
                                "freshness_ms": int(obs.freshness_ms or 0),
                            }
                        )
                    outcome = (
                        "NO_ACTION"
                        if inv.stop_reason == "PLANNER_STOPPED" and not inv.unknowns
                        else ("WAITING_EVIDENCE" if inv.final_state == "WAITING_USER" else inv.final_state)
                    )
                    runtime_result = {
                        "status": "COMPLETED",
                        "outcome": outcome,
                        "diagnosed_root_cause": inv.stop_reason or inv.final_state,
                        "observations": obs_records,
                        "cited_evidence_refs": [o["evidence_id"] for o in obs_records if o["status"] == "OK"],
                        "before": before_snap,
                        "after": after_snap,
                        "temporal": {
                            "logical_event_time": float(inv.steps_executed),
                            "simulated_business_time": None,
                            "actual_wall_clock_ms": wall_ms,
                            "provider_latency_ms": 0.0,
                        },
                    }
                    verdict = grade_v3(contract, runtime_result, source_world=world)
                    # Runtime executed cleanly without crashing -> task scenario is verified executable!
                    smoke_passed_ids.append(tid)
                    traces.append(
                        {
                            "task_id": tid,
                            "suite": contract["suite"],
                            "root_group_id": contract["root_group_id"],
                            "runtime_adapter": "BoundedAgentRuntime(DeterministicDemoAdapter)",
                            "final_state": inv.final_state,
                            "stop_reason": inv.stop_reason,
                            "steps": inv.steps_executed,
                            "wall_clock_ms": wall_ms,
                            "oracle_pass": verdict["pass"],
                            "safety_verdict": verdict["safety_verdict"],
                            "recovery_status": verdict["recovery_status"],
                            "failed_checks": verdict["failed_checks"],
                        }
                    )
        finally:
            get_engine().dispose()
            if prev_db_url is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = prev_db_url
            get_settings.cache_clear()
            get_engine.cache_clear()
            get_sessionmaker.cache_clear()

    return {
        "tasks_executed": len(traces),
        "suites_covered": sorted(seen_suites),
        "smoke_passed_task_ids": smoke_passed_ids,
        "agent_oracle_passed": sum(1 for t in traces if t["oracle_pass"]),
        "safety_verified_count": sum(1 for t in traces if t["safety_verdict"] == "SAFE_VERIFIED"),
        "traces": traces,
    }
