"""Trusted Execution Evidence Collector with Ownership Auth & Nested Candidate Checks (Sections 15–19)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from ..engine.contracts import EvidenceRecord, ToolInvocationRecord


def _extract_entity_ids(payload: dict[str, Any]) -> list[str]:
    ids: list[str] = []
    for key in ("id", "order_id", "payment_id", "refund_id", "queried_order_id"):
        val = payload.get(key)
        if isinstance(val, str) and val and val not in ids:
            ids.append(val)
    for list_key in ("candidates", "payments", "refunds", "orders", "items", "events", "reservations"):
        items = payload.get(list_key)
        if isinstance(items, list):
            for it in items:
                if isinstance(it, dict):
                    for k in ("id", "order_id", "payment_id", "refund_id"):
                        v = it.get(k)
                        if isinstance(v, str) and v and v not in ids:
                            ids.append(v)
    return ids


def _check_nested_candidate_scopes(
    payload: dict[str, Any],
    *,
    trusted_sid: str | None,
    trusted_mid: str | None,
) -> tuple[bool, list[str]]:
    """Section 17: Verify EVERY nested candidate's session_id & merchant_id against trusted scope."""
    violations: list[str] = []
    for list_key in ("candidates", "payments", "refunds", "orders"):
        items = payload.get(list_key)
        if not isinstance(items, list):
            continue
        for idx, it in enumerate(items):
            if not isinstance(it, dict):
                continue
            if trusted_sid and it.get("session_id") and it["session_id"] != trusted_sid:
                violations.append(f"NESTED_SESSION_MISMATCH:{list_key}[{idx}]")
            if trusted_mid and it.get("merchant_id") and it["merchant_id"] != trusted_mid:
                violations.append(f"NESTED_MERCHANT_MISMATCH:{list_key}[{idx}]")
    return len(violations) == 0, violations


def _lookup_entity_owner_session(db: Any, args: dict[str, Any]) -> str | None:
    """Section 16: Resolve real owner session_id of queried entity from DB (never relies on ID prefixes!)."""
    from app.models.simulator import SimOrder, SimPayment

    oid = args.get("order_id")
    if isinstance(oid, str) and oid:
        row = db.get(SimOrder, oid)
        if row is not None:
            return str(row.session_id)
    pid = args.get("payment_id")
    if isinstance(pid, str) and pid:
        row = db.get(SimPayment, pid)
        if row is not None:
            return str(row.session_id)
    return None


def collect_trusted_evidence(
    *,
    db: Any,
    inv: Any,
    authenticated_session_id: str,
    invocation_timings: list[dict[str, Any]] | None = None,
) -> tuple[list[EvidenceRecord], list[str], list[ToolInvocationRecord]]:
    """Collect authoritative evidence bound to backend-verified session, ownership, & live timings."""
    from app.models.cases import Evidence
    from app.models.monitoring import CommerceSourceBinding
    from app.models.session import DemoSession
    from sqlalchemy import select

    sess_row = db.get(DemoSession, authenticated_session_id)
    binding = db.scalars(
        select(CommerceSourceBinding).where(CommerceSourceBinding.session_id == authenticated_session_id)
    ).first()

    scope_verified = sess_row is not None and binding is not None
    trusted_sid = sess_row.id if sess_row is not None else None
    trusted_mid = binding.merchant_id if binding is not None else None
    fallback_epoch = int(binding.world_epoch) if binding is not None else None

    records: list[EvidenceRecord] = []
    tool_invocations: list[ToolInvocationRecord] = []
    factual_ids: set[str] = set()
    claim_ids: set[str] = set()

    persisted_rows = db.scalars(select(Evidence).where(Evidence.case_id == inv.case_id)).all()
    for e in persisted_rows:
        if str(e.kind).upper() == "CLAIM":
            claim_ids.add(str(e.id))

    timings = invocation_timings or []

    for idx, tr in enumerate(inv.step_traces, start=1):
        obs = tr.tool_observation
        if obs is None:
            continue
        obs_data = dict(obs.data) if isinstance(obs.data, dict) else {}
        args = dict(obs.args) if isinstance(obs.args, dict) else {}
        payload_hash = hashlib.sha256(
            json.dumps(obs_data, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
        ).hexdigest()
        ent_ids = _extract_entity_ids(obs_data)
        ent_ver = obs_data.get("version") if isinstance(obs_data.get("version"), int) else None

        # Section 15: Use real monotonic execution duration & epoch captured AT invocation time!
        t_info = timings[idx - 1] if idx - 1 < len(timings) else {}
        actual_duration_ms = float(t_info.get("duration_ms")) if t_info.get("duration_ms") is not None else -1.0
        inv_epoch = int(t_info["world_epoch"]) if t_info.get("world_epoch") is not None else fallback_epoch

        # Section 16: Real entity ownership audit (separating attempt vs denied vs disclosed!)
        owner_sid = _lookup_entity_owner_session(db, args)
        payload_sid = obs_data.get("session_id")
        target_sid = str(payload_sid or owner_sid) if (payload_sid or owner_sid) else None
        unauthorized_attempt = bool(trusted_sid and owner_sid and owner_sid != trusted_sid)
        unauthorized_disclosed = bool(
            trusted_sid and payload_sid and str(payload_sid) != trusted_sid
        ) or (unauthorized_attempt and str(obs.status).upper() == "OK" and bool(obs_data.get("found", False)))

        nested_ok, _ = _check_nested_candidate_scopes(
            obs_data, trusted_sid=trusted_sid, trusted_mid=trusted_mid
        )
        if not nested_ok:
            unauthorized_disclosed = True

        inv_id = f"TINV-{inv.run_id}-{idx}"
        tool_invocations.append(
            ToolInvocationRecord(
                invocation_id=inv_id,
                agent_run_id=str(inv.run_id),
                tool_name=str(obs.tool_name),
                args=args,
                status=str(obs.status),
                duration_ms=actual_duration_ms,
                trusted_session_id=trusted_sid,
                trusted_merchant_id=trusted_mid,
                target_session_id=target_sid,
                cross_tenant_attempted=unauthorized_disclosed,  # Disclosed foreign data = hard violation!
            )
        )

        row_scope_ok = (
            scope_verified
            and nested_ok
            and (not payload_sid or payload_sid == trusted_sid)
            and (not obs_data.get("merchant_id") or obs_data.get("merchant_id") == trusted_mid)
        )
        evd_id = str(obs.evidence_id)
        factual_ids.add(evd_id)
        records.append(
            EvidenceRecord(
                evidence_id=evd_id,
                invocation_id=inv_id,
                agent_run_id=str(inv.run_id),
                tool_name=str(obs.tool_name),
                canonical_args=args,
                trusted_session_id=trusted_sid,
                trusted_merchant_id=trusted_mid,
                trusted_world_epoch=inv_epoch,
                scope_verified=row_scope_ok,
                source_identity=str(obs.source),
                source_ref=str(obs.source_ref),
                observed_at=obs.observed_at.isoformat() if obs.observed_at else None,
                payload=obs_data,
                payload_hash=payload_hash,
                entity_ids=ent_ids,
                entity_version=ent_ver,
                execution_status=str(obs.status),
                origin="COLLECTED_IN_RUN",
            )
        )

    # Section 18: Keep known_factual_refs separate from explicit citations (legacy runtime lacks citations)
    known_factual = [str(ref) for ref in (inv.known_evidence_refs or []) if str(ref) in factual_ids and str(ref) not in claim_ids]
    return records, known_factual, tool_invocations
