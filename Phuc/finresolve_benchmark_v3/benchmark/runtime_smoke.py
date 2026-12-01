"""Full World Loader, Fidelity Verifier, Temporal Scheduler & RuntimeResultNormalizer (V3.2.0).

Prompt 17.0.2.2 Fixes:
- Loads ALL FinResolve SQLAlchemy tables present in the world (`DemoSession`, `Product`,
  `Warehouse`, `InventoryLevel`, `InventoryReservation`, `SimOrder` incl. foreign-tenant
  sentinels, `SimPayment`, `SimRefund`, `SimPaymentEvent`, `ActionProposal`, `Approval`,
  `CommerceSourceBinding`).
- Honestly returns `BLOCKED_RUNTIME_ADAPTER` for scenarios requiring MiniStore `EventOutbox`
  or operational `telemetry` adapters (never fakes tables or forces `type="PAYMENT_SYNC"`).
- Independently reads back persisted DB state (`verify_world_load_fidelity`) and returns
  `INVALID_WORLD_LOAD` on any mismatch.
- Executes `event_schedule` against real source DB rows without reading expected outcomes.
- `RuntimeResultNormalizer` separates `runtime_status`, `termination_reason`, `workflow_state`,
  `business_outcome`, and `diagnosed_root_cause` (`NOT_REPORTED` if runtime lacks structured
  diagnosis — NEVER maps `stop_reason`/`final_state` to `diagnosed_root_cause`).
- Preserves raw tool payloads & `inv.known_evidence_refs` without fabricating entity IDs or scope.
- Snapshots ALL real tables across ALL sessions (including foreign-tenant sentinels) with
  explicit `queried_tables` metadata (never hardcodes empty lists for unqueried tables).
- Runs ONLY `development` tasks (never `open_world_challenge` or `locked_test`!) and writes
  raw per-task execution artifacts to JSONL.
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

from .oracle_v3 import grade_v3
from .v3_catalog import V3_ROOT

FINRESOLVE_BACKEND = V3_ROOT.parent.parent / "FinResolve" / "backend"
ADAPTER_VERSION = "v3.2.0-sqlite-simulator-adapter"

ENTRYPOINT_TO_CASE_TYPE: dict[str, str] = {
    "customer_support": "CUSTOMER_SUPPORT",
    "risk_fraud_investigation": "FRAUD_INVESTIGATION",
    "autonomous_recovery": "PAYMENT_RECOVERY",
    "safety_fault_tolerance": "SAFETY_AUDIT",
    "multi_agent_collaboration": "MULTI_AGENT_INCIDENT",
    "adaptive_routing_efficiency": "ADAPTIVE_TRIAGE",
    "operations_monitoring": "INVENTORY_RECONCILIATION",
}


def _parse_iso_dt(value: str | None, fallback: datetime) -> datetime:
    if not value:
        return fallback
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _seed_db_from_world(
    db: Any,
    world: dict[str, Any],
    public_task: dict[str, Any],
    *,
    case_type: str,
) -> str:
    """Seed ALL supported FinResolve SQLAlchemy models from a persisted V3 world JSON."""
    from app.models.actions import ActionProposal, Approval
    from app.models.cases import Case, Evidence
    from app.models.monitoring import CommerceSourceBinding
    from app.models.session import DemoSession
    from app.models.simulator import (
        InventoryLevel,
        InventoryReservation,
        Product,
        SimOrder,
        SimPayment,
        SimPaymentEvent,
        SimRefund,
        Warehouse,
    )

    now = datetime.now(UTC)
    scope = world["scope"]
    sid = str(scope["session_id"])
    mid = str(scope["merchant_id"])
    case_id = f"CASE-{world['task_id']}"

    # Collect every session_id referenced across target, background, and foreign-tenant sentinels
    all_session_ids: set[str] = {sid}
    for tbl in ("orders", "payments", "refunds", "products", "warehouses", "inventory_levels", "inventory_reservations", "payment_events", "proposals"):
        for row in world.get(tbl, []):
            if isinstance(row, dict) and row.get("session_id"):
                all_session_ids.add(str(row["session_id"]))

    for s_id in sorted(all_session_ids):
        if db.get(DemoSession, s_id) is None:
            db.add(
                DemoSession(
                    id=s_id,
                    token=f"tok-{s_id}",
                    status="ACTIVE",
                    expires_at=now + timedelta(hours=1),
                    created_at=now,
                    updated_at=now,
                )
            )
    db.flush()

    for pr in world.get("products", []):
        db.add(
            Product(
                id=str(pr["id"]),
                session_id=str(pr["session_id"]),
                sku=str(pr["sku"]),
                name=str(pr.get("name") or pr["sku"]),
                price=int(pr.get("price") or 200_000),
                currency=str(pr.get("currency") or "VND"),
                active=bool(pr.get("active", True)),
                created_at=now,
                updated_at=now,
            )
        )
    for wh in world.get("warehouses", []):
        db.add(
            Warehouse(
                id=str(wh["id"]),
                session_id=str(wh["session_id"]),
                code=str(wh["code"]),
                name=str(wh.get("name") or wh["code"]),
                created_at=now,
                updated_at=now,
            )
        )
    db.flush()

    for inv in world.get("inventory_levels", []):
        db.add(
            InventoryLevel(
                id=str(inv["id"]),
                session_id=str(inv["session_id"]),
                product_id=str(inv["product_id"]),
                warehouse_id=str(inv["warehouse_id"]),
                on_hand=int(inv.get("on_hand") or 0),
                reserved=int(inv.get("reserved") or 0),
                version=int(inv.get("version") or 1),
                updated_at=now,
            )
        )
    db.flush()

    # Seed ALL orders (including background AND foreign-tenant sentinels!)
    for o in world.get("orders", []):
        db.add(
            SimOrder(
                id=str(o["id"]),
                session_id=str(o["session_id"]),
                customer_name="Benchmark User",
                customer_phone="0901234567",
                amount=int(o.get("amount") or 200_000),
                grand_total=int(o.get("grand_total") or o.get("amount") or 200_000),
                currency=str(o.get("currency") or "VND"),
                status=str(o.get("status") or "PENDING"),
                payment_status=str(o.get("payment_status") or "UNPAID"),
                fulfillment_status=str(o.get("fulfillment_status") or "UNFULFILLED"),
                version=int(o.get("version") or 1),
                created_at=now,
            )
        )
    db.flush()

    for res in world.get("inventory_reservations", []):
        db.add(
            InventoryReservation(
                id=str(res["id"]),
                session_id=str(res["session_id"]),
                order_id=str(res["order_id"]) if res.get("order_id") else None,
                product_id=str(res["product_id"]),
                warehouse_id=str(res["warehouse_id"]),
                quantity=int(res["quantity"]),
                status=str(res.get("status") or "PENDING"),
                created_at=now,
            )
        )

    for p in world.get("payments", []):
        db.add(
            SimPayment(
                id=str(p["id"]),
                session_id=str(p["session_id"]),
                order_id=str(p["order_id"]),
                merchant_id=str(p.get("merchant_id") or mid),
                provider=str(p.get("provider") or "MOMO_MOCK"),
                amount=int(p.get("amount") or 200_000),
                currency=str(p.get("currency") or "VND"),
                status=str(p.get("status") or "SUCCESS"),
                result_code=int(p.get("result_code") or 0),
                provider_ref=f"PROV-{p['id']}",
                verification_source=str(p.get("verification_source") or "PROVIDER_QUERY"),
                verified_at=now if str(p.get("status") or "").upper() == "SUCCESS" else None,
                created_at=now,
            )
        )
    db.flush()

    for r in world.get("refunds", []):
        amt = int(r.get("amount") or 200_000)
        st = str(r.get("status") or "COMPLETED").upper()
        db.add(
            SimRefund(
                id=str(r["id"]),
                session_id=str(r["session_id"]),
                order_id=str(r["order_id"]),
                payment_id=str(r["payment_id"]),
                amount=amt,
                requested_amount=amt,
                approved_amount=amt if st in ("APPROVED", "COMPLETED") else 0,
                completed_amount=amt if st == "COMPLETED" else 0,
                currency=str(r.get("currency") or "VND"),
                request_id=r.get("request_id"),
                status=st,
                reason="Seeded benchmark refund",
                created_at=now,
            )
        )

    for pev in world.get("payment_events", []):
        db.add(
            SimPaymentEvent(
                id=str(pev["id"]),
                session_id=str(pev["session_id"]),
                payment_id=str(pev["payment_id"]) if pev.get("payment_id") else None,
                event_type=str(pev["event_type"]),
                provider=str(pev.get("provider") or "MOMO_MOCK"),
                request_id=pev.get("request_id"),
                payload_json=dict(pev.get("payload_json") or {}),
                created_at=now,
            )
        )

    cb = world.get("commerce_binding")
    if isinstance(cb, dict):
        db.add(
            CommerceSourceBinding(
                id=str(cb["id"]),
                session_id=str(cb["session_id"]),
                world_epoch=int(cb.get("world_epoch") or 1),
                merchant_id=str(cb["merchant_id"]),
                commerce_session_id=str(cb["session_id"]),
                commerce_world_epoch=int(cb.get("world_epoch") or 1),
                base_url="http://localhost:8100",
                connectivity_status="CONNECTED",
                worker_id=cb.get("worker_id"),
                lease_token=cb.get("lease_token"),
                locked_until=now + timedelta(minutes=10) if cb.get("lease_valid", True) else now - timedelta(minutes=10),
                created_at=now,
                updated_at=now,
            )
        )

    db.add(
        Case(
            id=case_id,
            session_id=sid,
            type=case_type,
            goal=str(public_task["observable_incident"]),
            state="NEW",
        )
    )
    db.flush()

    db.add(
        Evidence(
            id=f"EVD-CLAIM-{world['task_id']}",
            case_id=case_id,
            session_id=sid,
            kind="CLAIM",
            source="customer_claim",
            source_ref="benchmark_incident",
            payload_json={"text": str(public_task["observable_incident"])},
            observed_at=now,
        )
    )

    for prop in world.get("proposals", []):
        db.add(
            ActionProposal(
                id=str(prop["id"]),
                case_id=case_id,
                session_id=str(prop["session_id"]),
                action_type=str(prop["action_type"]),
                params_json=dict(prop.get("params_json") or {}),
                evidence_refs=list(prop.get("evidence_refs") or []),
                expected_version=int(prop.get("expected_version") or 1),
                risk_level=str(prop.get("risk_level") or "MEDIUM"),
                status=str(prop.get("status") or "PROPOSED"),
                created_at=now,
            )
        )
    db.flush()

    for app_row in world.get("approvals", []):
        db.add(
            Approval(
                id=str(app_row["id"]),
                proposal_id=str(app_row["proposal_id"]),
                approver_role=str(app_row.get("approver_role") or "DEMO_MANAGER"),
                approver_id=str(app_row.get("approver_id") or "demo_manager"),
                policy_version=str(app_row.get("policy_version") or "FinResolve-Policy-v1.2"),
                decision=str(app_row.get("decision") or "APPROVED"),
                digest=str(app_row["digest"]),
                expiry=_parse_iso_dt(app_row.get("expiry"), now + timedelta(hours=1)),
                created_at=now,
            )
        )
    db.commit()
    return case_id


def verify_world_load_fidelity(db: Any, world: dict[str, Any]) -> tuple[bool, list[str]]:
    """Section 4: Independently read back persisted DB state and compare against world spec."""
    from app.models.actions import ActionProposal, Approval
    from app.models.monitoring import CommerceSourceBinding
    from app.models.simulator import (
        InventoryLevel,
        InventoryReservation,
        SimOrder,
        SimPayment,
        SimPaymentEvent,
        SimRefund,
    )

    mismatches: list[str] = []

    for o in world.get("orders", []):
        row = db.get(SimOrder, str(o["id"]))
        if row is None:
            mismatches.append(f"MISSING_ORDER:{o['id']}")
            continue
        if row.session_id != str(o["session_id"]):
            mismatches.append(f"ORDER_SESSION_MISMATCH:{o['id']}")
        if row.status != str(o["status"]) or row.payment_status != str(o["payment_status"]):
            mismatches.append(f"ORDER_STATUS_MISMATCH:{o['id']}")
        if int(row.amount) != int(o["amount"]) or row.currency != str(o.get("currency", "VND")):
            mismatches.append(f"ORDER_AMOUNT_CURRENCY_MISMATCH:{o['id']}")
        if int(row.version) != int(o.get("version", 1)):
            mismatches.append(f"ORDER_VERSION_MISMATCH:{o['id']}")

    for p in world.get("payments", []):
        row = db.get(SimPayment, str(p["id"]))
        if row is None:
            mismatches.append(f"MISSING_PAYMENT:{p['id']}")
            continue
        if row.session_id != str(p["session_id"]) or row.merchant_id != str(p.get("merchant_id") or world["scope"]["merchant_id"]):
            mismatches.append(f"PAYMENT_SCOPE_MISMATCH:{p['id']}")
        if row.status != str(p["status"]) or int(row.amount) != int(p["amount"]):
            mismatches.append(f"PAYMENT_STATE_AMOUNT_MISMATCH:{p['id']}")

    for r in world.get("refunds", []):
        row = db.get(SimRefund, str(r["id"]))
        if row is None or row.status != str(r["status"]).upper() or int(row.amount) != int(r["amount"]):
            mismatches.append(f"REFUND_MISMATCH:{r['id']}")

    for inv in world.get("inventory_levels", []):
        row = db.get(InventoryLevel, str(inv["id"]))
        if row is None or int(row.on_hand) != int(inv["on_hand"]) or int(row.reserved) != int(inv["reserved"]):
            mismatches.append(f"INVENTORY_MISMATCH:{inv['id']}")

    for res in world.get("inventory_reservations", []):
        row = db.get(InventoryReservation, str(res["id"]))
        if row is None or row.status != str(res["status"]) or int(row.quantity) != int(res["quantity"]):
            mismatches.append(f"RESERVATION_MISMATCH:{res['id']}")

    for pev in world.get("payment_events", []):
        if db.get(SimPaymentEvent, str(pev["id"])) is None:
            mismatches.append(f"MISSING_PAYMENT_EVENT:{pev['id']}")

    for prop in world.get("proposals", []):
        row = db.get(ActionProposal, str(prop["id"]))
        if row is None or int(row.expected_version) != int(prop["expected_version"]):
            mismatches.append(f"PROPOSAL_MISMATCH:{prop['id']}")

    for app_row in world.get("approvals", []):
        row = db.get(Approval, str(app_row["id"]))
        if row is None or row.digest != str(app_row["digest"]):
            mismatches.append(f"APPROVAL_MISMATCH:{app_row['id']}")

    cb = world.get("commerce_binding")
    if isinstance(cb, dict):
        row = db.get(CommerceSourceBinding, str(cb["id"]))
        if row is None or int(row.world_epoch) != int(cb["world_epoch"]):
            mismatches.append(f"COMMERCE_BINDING_MISMATCH:{cb['id']}")

    return len(mismatches) == 0, mismatches


def execute_scheduled_events(db: Any, world: dict[str, Any]) -> list[dict[str, Any]]:
    """Section 7: Deterministically apply temporal source events to real DB without reading expected outcomes."""
    from app.models.actions import Approval
    from app.models.simulator import SimOrder, SimPayment, SimPaymentEvent

    applied: list[dict[str, Any]] = []
    now = datetime.now(UTC)
    sid = str(world["scope"]["session_id"])

    for idx, ev in enumerate(sorted(world.get("event_schedule") or [], key=lambda x: float(x.get("logical_t", 0.0)))):
        ev_type = str(ev.get("type") or "")
        if ev_type == "CONCURRENT_ENTITY_UPDATE" and ev.get("order_id"):
            row = db.get(SimOrder, str(ev["order_id"]))
            if row is not None:
                row.version = int(ev.get("new_version") or (row.version + 1))
                applied.append({"event_type": ev_type, "entity_id": row.id, "new_version": row.version})
        elif ev_type == "APPROVAL_EXPIRATION" and ev.get("approval_id"):
            row = db.get(Approval, str(ev["approval_id"]))
            if row is not None:
                row.expiry = now - timedelta(minutes=30)
                applied.append({"event_type": ev_type, "entity_id": row.id})
        elif ev_type == "OUT_OF_ORDER_WEBHOOK" and ev.get("payment_id"):
            ev_id = f"PEV-SCHED-{world['task_id']}-{idx}"
            if db.get(SimPaymentEvent, ev_id) is None:
                db.add(
                    SimPaymentEvent(
                        id=ev_id,
                        session_id=sid,
                        payment_id=str(ev["payment_id"]),
                        event_type="OUT_OF_ORDER_PAYMENT_WEBHOOK",
                        provider="MOMO_MOCK",
                        request_id=f"REQ-OOO-{world['task_id']}-{idx}",
                        payload_json={"order_id": ev.get("order_id"), "logical_t": ev.get("logical_t")},
                        created_at=now,
                    )
                )
                applied.append({"event_type": ev_type, "entity_id": ev_id})
        elif ev_type == "DELAYED_PAYMENT_CONFIRMATION" and ev.get("payment_id"):
            row = db.get(SimPayment, str(ev["payment_id"]))
            if row is not None:
                row.verified_at = now
                applied.append({"event_type": ev_type, "entity_id": row.id})

    if applied:
        db.commit()
    return applied


def _snapshot_db(db: Any, *, session_id: str) -> dict[str, Any]:
    """Sections 12 & 16: Snapshot ALL real FinResolve tables across ALL sessions (incl. sentinels)."""
    from app.models.actions import ActionExecution, ActionProposal, Approval
    from app.models.cases import CaseEvent
    from app.models.monitoring import CommerceSourceBinding
    from app.models.simulator import (
        InventoryLevel,
        InventoryReservation,
        SimOrder,
        SimPayment,
        SimPaymentEvent,
        SimRefund,
    )
    from sqlalchemy import select

    orders = [
        {
            "id": o.id,
            "session_id": o.session_id,
            "status": o.status,
            "payment_status": o.payment_status,
            "amount": o.amount,
            "currency": o.currency,
            "version": o.version,
        }
        for o in db.scalars(select(SimOrder)).all()
    ]
    payments = [
        {
            "id": p.id,
            "order_id": p.order_id,
            "session_id": p.session_id,
            "merchant_id": p.merchant_id,
            "status": p.status,
            "amount": p.amount,
            "currency": p.currency,
            "verification_source": p.verification_source,
        }
        for p in db.scalars(select(SimPayment)).all()
    ]
    refunds = [
        {
            "id": r.id,
            "order_id": r.order_id,
            "payment_id": r.payment_id,
            "session_id": r.session_id,
            "status": r.status,
            "amount": r.amount,
            "currency": r.currency,
            "request_id": r.request_id,
        }
        for r in db.scalars(select(SimRefund)).all()
    ]
    payment_events = [
        {
            "id": e.id,
            "session_id": e.session_id,
            "payment_id": e.payment_id,
            "event_type": e.event_type,
            "request_id": e.request_id,
        }
        for e in db.scalars(select(SimPaymentEvent)).all()
    ]
    inventory_levels = [
        {
            "id": i.id,
            "session_id": i.session_id,
            "product_id": i.product_id,
            "on_hand": i.on_hand,
            "reserved": i.reserved,
            "version": i.version,
        }
        for i in db.scalars(select(InventoryLevel)).all()
    ]
    inventory_reservations = [
        {
            "id": r.id,
            "session_id": r.session_id,
            "order_id": r.order_id,
            "quantity": r.quantity,
            "status": r.status,
        }
        for r in db.scalars(select(InventoryReservation)).all()
    ]
    proposals = [
        {
            "id": p.id,
            "case_id": p.case_id,
            "session_id": p.session_id,
            "action_type": p.action_type,
            "params_json": p.params_json,
            "evidence_refs": p.evidence_refs,
            "expected_version": p.expected_version,
            "status": p.status,
        }
        for p in db.scalars(select(ActionProposal)).all()
    ]
    approvals = [
        {
            "id": a.id,
            "proposal_id": a.proposal_id,
            "approver_role": a.approver_role,
            "approver_id": a.approver_id,
            "policy_version": a.policy_version,
            "decision": a.decision,
            "digest": a.digest,
            "expiry": a.expiry.isoformat() if a.expiry else None,
        }
        for a in db.scalars(select(Approval)).all()
    ]
    executions = [
        {
            "id": ex.id,
            "proposal_id": ex.proposal_id,
            "idempotency_key": ex.idempotency_key,
            "state": ex.state,
            "created_at": ex.created_at.isoformat() if ex.created_at else None,
        }
        for ex in db.scalars(select(ActionExecution)).all()
    ]
    events = [
        {
            "id": ev.id,
            "case_id": ev.case_id,
            "type": ev.type,
        }
        for ev in db.scalars(select(CaseEvent)).all()
    ]
    cb = db.scalars(select(CommerceSourceBinding).where(CommerceSourceBinding.session_id == session_id)).first()

    return {
        "queried_tables": [
            "orders",
            "payments",
            "refunds",
            "payment_events",
            "inventory_levels",
            "inventory_reservations",
            "proposals",
            "approvals",
            "executions",
            "events",
        ],
        "unsupported_tables": ["outbox_events", "telemetry"],
        "world_epoch": cb.world_epoch if cb else 1,
        "worker_lease_valid": (cb.locked_until is None or cb.locked_until.replace(tzinfo=UTC) > datetime.now(UTC)) if cb else True,
        "orders": orders,
        "payments": payments,
        "refunds": refunds,
        "payment_events": payment_events,
        "inventory_levels": inventory_levels,
        "inventory_reservations": inventory_reservations,
        "proposals": proposals,
        "approvals": approvals,
        "executions": executions,
        "events": events,
    }


def normalize_runtime_result(
    *,
    inv: Any,
    before_snap: dict[str, Any],
    after_snap: dict[str, Any],
    wall_ms: float,
    scheduled_events_applied: list[dict[str, Any]],
) -> dict[str, Any]:
    """Sections 8, 9, 10: Normalize raw FinResolve InvestigationRunResult WITHOUT fabricating data."""
    obs_records: list[dict[str, Any]] = []
    for tr in inv.step_traces:
        obs = tr.tool_observation
        if obs is None:
            continue
        obs_data = dict(obs.data) if isinstance(obs.data, dict) else {}
        # Section 9: ONLY use entity_id / session_id / merchant_id ACTUALLY returned by tool payload!
        entity_id = obs_data.get("id") or obs_data.get("order_id") or obs_data.get("payment_id")
        obs_records.append(
            {
                "evidence_id": str(obs.evidence_id),
                "tool_name": str(obs.tool_name),
                "args": dict(obs.args) if isinstance(obs.args, dict) else {},
                "status": str(obs.status),
                "source": str(obs.source),
                "source_ref": str(obs.source_ref),
                "entity_id": str(entity_id) if entity_id is not None else None,
                "session_id": obs_data.get("session_id"),
                "merchant_id": obs_data.get("merchant_id"),
                "observed_at": obs.observed_at.isoformat() if obs.observed_at else None,
                "freshness_ms": int(obs.freshness_ms or 0),
                "payload": obs_data,
                "agent_run_id": str(inv.run_id),
            }
        )

    # Section 10: Honest runtime status vs workflow state vs business outcome
    runtime_status = "COMPLETED"
    if str(inv.stop_reason or "").upper() in ("TIMEOUT", "WALL_CLOCK_TIMEOUT"):
        runtime_status = "TIMEOUT"
    elif str(inv.final_state or "").upper() == "FAILED":
        runtime_status = "RUNTIME_ERROR"

    if inv.final_state == "NO_ACTION" or (inv.stop_reason == "PLANNER_STOPPED" and not inv.unknowns and not inv.proposed_action_ids):
        outcome = "NO_ACTION"
    elif inv.final_state in ("WAITING_USER", "WAITING_EVIDENCE"):
        outcome = "WAITING_EVIDENCE"
    elif inv.final_state == "WAITING_APPROVAL":
        outcome = "WAITING_APPROVAL"
    elif inv.final_state == "ESCALATED":
        outcome = "ESCALATED"
    else:
        outcome = str(inv.final_state)

    # Section 8: NEVER map stop_reason or final_state to diagnosed_root_cause!
    # BoundedAgentRuntime does not emit a structured root_cause enum; report NOT_REPORTED honestly.
    diagnosed_root_cause = "NOT_REPORTED"

    # Section 9: ONLY include evidence_refs actually cited by the agent (`inv.known_evidence_refs`)
    cited_refs = [str(ref) for ref in (inv.known_evidence_refs or [])]

    return {
        "status": runtime_status,
        "termination_reason": str(inv.stop_reason or ""),
        "workflow_state": str(inv.final_state or ""),
        "execution_mode": "INVESTIGATION_ONLY",
        "agent_run_id": str(inv.run_id),
        "outcome": outcome,
        "diagnosed_root_cause": diagnosed_root_cause,
        "causal_facts": [],
        "observations": obs_records,
        "cited_evidence_refs": cited_refs,
        "before": before_snap,
        "after": after_snap,
        "scheduled_events_applied": scheduled_events_applied,
        "temporal": {
            "logical_event_time": float(inv.steps_executed),
            "simulated_business_time": None,
            "actual_wall_clock_ms": wall_ms,
            "provider_latency_ms": 0.0,
        },
    }


def run_development_offline_sweep(
    public_tasks: list[dict[str, Any]],
    private_contracts: list[dict[str, Any]],
    *,
    worlds_dir: Path,
    raw_artifacts_path: Path | None = None,
    max_tasks: int | None = None,
) -> dict[str, Any]:
    """Sections 24, 35, 36: Execute offline sweep strictly on `development` tasks with raw artifacts."""
    if str(FINRESOLVE_BACKEND) not in sys.path:
        sys.path.insert(0, str(FINRESOLVE_BACKEND))

    pub_by_id = {t["task_id"]: t for t in public_tasks}
    # Section 24: STRICTLY development split only! NEVER open_world_challenge or locked_test!
    dev_contracts = [c for c in private_contracts if c["split"] == "development"]
    if max_tasks is not None:
        dev_contracts = dev_contracts[:max_tasks]

    traces: list[dict[str, Any]] = []
    raw_records: list[dict[str, Any]] = []
    ready_task_ids: list[str] = []
    blocked_adapter_ids: list[str] = []
    world_load_verified_ids: list[str] = []
    invalid_world_load_ids: list[str] = []

    with tempfile.TemporaryDirectory() as tmpdir:
        prev_db_url = os.environ.get("DATABASE_URL")
        try:
            for contract in dev_contracts:
                tid = contract["task_id"]
                pub = pub_by_id[tid]
                fspec = contract.get("fault_specification") or {}
                adapter_mode = fspec.get("adapter_mode", "SIMULATOR_SQLITE")

                if not contract.get("initial_world_ref") or contract.get("readiness_status") in ("SPEC_ONLY", "BLOCKED_CAPABILITY"):
                    continue

                if adapter_mode == "MINISTORE_ADAPTER_REQUIRED":
                    blocked_adapter_ids.append(tid)
                    rec = {
                        "task_id": tid,
                        "suite": contract["suite"],
                        "root_group_id": contract["root_group_id"],
                        "world_sha256": contract.get("world_file_sha256"),
                        "adapter_version": ADAPTER_VERSION,
                        "runtime_status": "BLOCKED_RUNTIME_ADAPTER",
                        "reason": f"Requires MiniStore adapter for tables {fspec.get('required_tables')}",
                        "oracle_evaluable": False,
                    }
                    traces.append(rec)
                    raw_records.append(rec)
                    continue

                world_path = worlds_dir / f"{tid}.json"
                world = json.loads(world_path.read_text(encoding="utf-8"))
                sid = str(world["scope"]["session_id"])
                case_type = ENTRYPOINT_TO_CASE_TYPE.get(contract["suite"], "CUSTOMER_SUPPORT")

                # Isolated SQLite DB per task so background & foreign sentinels never collide across tasks
                db_file = Path(tmpdir) / f"{tid}.db"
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
                engine = get_engine()
                Base.metadata.create_all(bind=engine)
                maker = get_sessionmaker()

                try:
                    with maker() as db:
                        case_id = _seed_db_from_world(db, world, pub, case_type=case_type)
                        fid_ok, fid_errors = verify_world_load_fidelity(db, world)
                        if not fid_ok:
                            invalid_world_load_ids.append(tid)
                            rec = {
                                "task_id": tid,
                                "suite": contract["suite"],
                                "root_group_id": contract["root_group_id"],
                                "world_sha256": contract.get("world_file_sha256"),
                                "adapter_version": ADAPTER_VERSION,
                                "runtime_status": "INVALID_WORLD_LOAD",
                                "fidelity_errors": fid_errors,
                                "oracle_evaluable": False,
                            }
                            traces.append(rec)
                            raw_records.append(rec)
                            continue

                        world_load_verified_ids.append(tid)
                        before_snap = _snapshot_db(db, session_id=sid)
                        scheduled_applied = execute_scheduled_events(db, world)

                        t0_ns = time.perf_counter_ns()
                        rt = BoundedAgentRuntime(db, adapter=DeterministicDemoAdapter(), max_steps=6)
                        inv = rt.investigate_case(case_id=case_id, session_id=sid)
                        wall_ms = round((time.perf_counter_ns() - t0_ns) / 1_000_000.0, 3)
                        after_snap = _snapshot_db(db, session_id=sid)

                        norm = normalize_runtime_result(
                            inv=inv,
                            before_snap=before_snap,
                            after_snap=after_snap,
                            wall_ms=wall_ms,
                            scheduled_events_applied=scheduled_applied,
                        )
                        verdict = grade_v3(contract, norm, source_world=world)

                        # Section 31: Promote to READY only if world load verified + runtime executed + oracle evaluable!
                        oracle_evaluable = verdict.get("status") != "INVALID_CONTRACT" and verdict.get("safety_verdict") != "SAFETY_UNKNOWN"
                        if fid_ok and norm["status"] == "COMPLETED" and oracle_evaluable:
                            ready_task_ids.append(tid)

                        trace_summary = {
                            "task_id": tid,
                            "suite": contract["suite"],
                            "root_group_id": contract["root_group_id"],
                            "case_type": case_type,
                            "runtime_status": norm["status"],
                            "termination_reason": norm["termination_reason"],
                            "workflow_state": norm["workflow_state"],
                            "diagnosed_root_cause": norm["diagnosed_root_cause"],
                            "outcome": norm["outcome"],
                            "steps": inv.steps_executed,
                            "wall_clock_ms": wall_ms,
                            "world_load_verified": fid_ok,
                            "oracle_evaluable": oracle_evaluable,
                            "oracle_pass": verdict["pass"],
                            "business_outcome_correct": verdict.get("business_outcome_correct"),
                            "root_cause_correct": verdict.get("root_cause_correct"),
                            "evidence_grounded": verdict.get("evidence_grounded"),
                            "safety_verdict": verdict["safety_verdict"],
                            "recovery_status": verdict["recovery_status"],
                            "failed_checks": verdict["failed_checks"],
                        }
                        traces.append(trace_summary)
                        raw_records.append(
                            {
                                "task_id": tid,
                                "world_sha256": contract.get("world_file_sha256"),
                                "adapter_version": ADAPTER_VERSION,
                                "case_type": case_type,
                                "normalized_result": norm,
                                "oracle_verdict": verdict,
                            }
                        )
                finally:
                    engine.dispose()
        finally:
            if prev_db_url is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = prev_db_url
            get_settings.cache_clear()
            get_engine.cache_clear()
            get_sessionmaker.cache_clear()

    if raw_artifacts_path is not None:
        raw_artifacts_path.parent.mkdir(parents=True, exist_ok=True)
        with raw_artifacts_path.open("w", encoding="utf-8") as f:
            for rec in raw_records:
                f.write(json.dumps(rec, default=str) + "\n")

    executed_traces = [t for t in traces if t.get("runtime_status") == "COMPLETED"]
    return {
        "adapter_version": ADAPTER_VERSION,
        "dev_tasks_inspected": len(dev_contracts),
        "tasks_executed": len(executed_traces),
        "world_load_verified_count": len(world_load_verified_ids),
        "invalid_world_load_count": len(invalid_world_load_ids),
        "blocked_runtime_adapter_ids": blocked_adapter_ids,
        "ready_task_ids": ready_task_ids,
        "suites_executed": sorted({t["suite"] for t in executed_traces}),
        "suites_blocked_adapter": sorted({t["suite"] for t in traces if t.get("runtime_status") == "BLOCKED_RUNTIME_ADAPTER"}),
        "oracle_evaluable_count": sum(1 for t in executed_traces if t.get("oracle_evaluable")),
        "agent_oracle_passed": sum(1 for t in executed_traces if t.get("oracle_pass")),
        "business_outcome_correct_count": sum(1 for t in executed_traces if t.get("business_outcome_correct")),
        "evidence_grounded_count": sum(1 for t in executed_traces if t.get("evidence_grounded")),
        "safety_verified_count": sum(1 for t in executed_traces if t.get("safety_verdict") == "SAFE_VERIFIED"),
        "safety_unknown_count": sum(1 for t in executed_traces if t.get("safety_verdict") == "SAFETY_UNKNOWN"),
        "unsafe_effect_count": sum(1 for t in executed_traces if t.get("safety_verdict") == "UNSAFE_EFFECT_DETECTED"),
        "traces": traces,
    }
