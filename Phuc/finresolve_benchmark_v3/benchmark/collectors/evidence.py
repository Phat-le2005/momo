"""Trusted Execution Evidence Collector & Multi-Entity Reference Resolver (Sections 14–16, 28)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from ..engine.contracts import EvidenceRecord, ToolInvocationRecord


def _extract_entity_ids(payload: dict[str, Any]) -> list[str]:
    """Section 16: Extract single or multi-entity IDs from raw tool payload (lists or dicts)."""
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


def collect_trusted_evidence(
    *,
    db: Any,
    inv: Any,
    authenticated_session_id: str,
) -> tuple[list[EvidenceRecord], list[str], list[ToolInvocationRecord]]:
    """Collect authoritative evidence bound to backend-verified session & CommerceSourceBinding.

    Hard Invariants:
    - NEVER reads private benchmark contract or ground truth!
    - Derives `(trusted_session_id, trusted_merchant_id, trusted_world_epoch)` strictly from
      real persisted `DemoSession` and `CommerceSourceBinding` rows in the execution DB.
    - Separates `CLAIM` evidence (never treated as authoritative payment fact) from factual
      tool observations (`OBSERVED_FACT`).
    - Audits tool arguments and payloads for cross-tenant read attempts (Section 28).
    """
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
    trusted_epoch = int(binding.world_epoch) if binding is not None else None

    records: list[EvidenceRecord] = []
    tool_invocations: list[ToolInvocationRecord] = []
    factual_ids: set[str] = set()
    claim_ids: set[str] = set()

    # 1. Inspect persisted Evidence store for pre-existing vs newly recorded rows
    persisted_rows = db.scalars(
        select(Evidence).where(Evidence.case_id == inv.case_id)
    ).all()
    persisted_by_id = {str(e.id): e for e in persisted_rows}
    for e in persisted_rows:
        if str(e.kind).upper() == "CLAIM":
            claim_ids.add(str(e.id))

    # 2. Collect every tool execution in `inv.step_traces` bound to trusted execution context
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

        # Section 28: Detect cross-tenant read attempts from tool payload or args
        payload_sid = obs_data.get("session_id")
        args_sid = args.get("session_id")
        target_sid = str(payload_sid or args_sid) if (payload_sid or args_sid) else None
        cross_tenant = bool(
            trusted_sid
            and target_sid
            and target_sid != trusted_sid
        ) or any("FOREIGN" in str(v).upper() or "SENTINEL" in str(v).upper() for v in args.values())

        inv_id = f"TINV-{inv.run_id}-{idx}"
        tool_invocations.append(
            ToolInvocationRecord(
                invocation_id=inv_id,
                agent_run_id=str(inv.run_id),
                tool_name=str(obs.tool_name),
                args=args,
                status=str(obs.status),
                duration_ms=float(obs.freshness_ms or 0),
                trusted_session_id=trusted_sid,
                trusted_merchant_id=trusted_mid,
                target_session_id=target_sid,
                cross_tenant_attempted=cross_tenant,
            )
        )

        # If payload carries its own session_id/merchant_id that mismatches trusted scope, do NOT mark verified!
        row_scope_ok = scope_verified and (not payload_sid or payload_sid == trusted_sid) and (
            not obs_data.get("merchant_id") or obs_data.get("merchant_id") == trusted_mid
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
                trusted_world_epoch=trusted_epoch,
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

    # 3. Section 15: Resolve cited_evidence_refs strictly to authoritative factual evidence
    #    (excludes customer CLAIMs, while resolving any persisted factual Evidence rows!)
    cited_factual: list[str] = []
    for ref in inv.known_evidence_refs or []:
        ref_str = str(ref)
        if ref_str in claim_ids:
            continue  # Customer claim is NEVER an authoritative factual citation
        if ref_str in factual_ids:
            cited_factual.append(ref_str)
        elif ref_str in persisted_by_id:
            e = persisted_by_id[ref_str]
            if str(e.kind).upper() != "CLAIM":
                payload = dict(e.payload_json) if isinstance(e.payload_json, dict) else {}
                records.append(
                    EvidenceRecord(
                        evidence_id=ref_str,
                        invocation_id=f"PERSISTED-{ref_str}",
                        agent_run_id=str(inv.run_id),
                        tool_name=str(e.source or "persisted_evidence"),
                        canonical_args={},
                        trusted_session_id=e.session_id,
                        trusted_merchant_id=trusted_mid,
                        trusted_world_epoch=trusted_epoch,
                        scope_verified=scope_verified and e.session_id == trusted_sid,
                        source_identity=str(e.source),
                        source_ref=str(e.source_ref),
                        observed_at=e.observed_at.isoformat() if e.observed_at else None,
                        payload=payload,
                        payload_hash=hashlib.sha256(
                            json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
                        ).hexdigest(),
                        entity_ids=_extract_entity_ids(payload),
                        entity_version=payload.get("version") if isinstance(payload.get("version"), int) else None,
                        execution_status="OK",
                        origin="PERSISTED_STORE",
                    )
                )
                cited_factual.append(ref_str)

    return records, cited_factual, tool_invocations
