"""Prompt 19.1 P0.5 — Strict Approval Grant Integrity Validator.

Verifies all 11 approval conditions before permitting execution:
  1. approval_id & proposal_id linkage
  2. merchant / session scope
  3. authorized approver / approver_role
  4. action_type match
  5. order_id & payment_id match
  6. amount & currency match
  7. expiry timestamp (expires_at > now_utc)
  8. order_version match
  9. canonical v2 proposal_digest (recomputed via compute_v2_approval_digest)
 10. unused state (used is False)
 11. idempotency_key match (when present)

NEVER fabricates a replacement approval for an invalid/expired/mismatched grant.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from .world_builder import compute_v2_approval_digest

AUTHORIZED_APPROVER_ROLES: frozenset[str] = frozenset(
    {
        "FINANCE_LEAD",
        "OPS_MANAGER",
        "RISK_OFFICER",
        "ADMIN",
        "HUMAN_REVIEWER",
        "MERCHANT_OWNER",
        "DEMO_MANAGER",
    }
)


def _parse_iso_dt(val: Any) -> datetime | None:
    if not val:
        return None
    try:
        dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def validate_approval_grant(
    grant: dict[str, Any] | None,
    proposal: dict[str, Any],
    *,
    order: dict[str, Any] | None = None,
    session_id: str | None = None,
    merchant_id: str | None = None,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Validate an approval grant against a proposal & world entity state."""
    now = now_utc or datetime.now(UTC)
    reasons: list[str] = []
    checked: dict[str, bool] = {}

    if not isinstance(grant, dict) or not grant:
        return {
            "valid": False,
            "reasons": ["MISSING_APPROVAL_GRANT"],
            "provenance": "REJECTED_INVALID_GRANT:MISSING_APPROVAL_GRANT",
            "checked_fields": {},
        }

    # 1. approval_id & proposal_id (V2 single-grant schema omits approval_id when `action` + `policy_version` present)
    approval_id = str(grant.get("approval_id") or grant.get("id") or "").strip()
    is_v2_grant_schema = bool(grant.get("action") and grant.get("policy_version"))
    grant_prop_id = str(grant.get("proposal_id") or "").strip()
    prop_id = str(proposal.get("proposal_id") or proposal.get("id") or "").strip()
    checked["approval_id_present"] = bool(approval_id or is_v2_grant_schema)
    if not approval_id and not is_v2_grant_schema:
        reasons.append("MISSING_APPROVAL_ID")
    if grant_prop_id and prop_id and grant_prop_id != prop_id:
        checked["proposal_id_match"] = False
        reasons.append(f"PROPOSAL_ID_MISMATCH:{grant_prop_id}!={prop_id}")
    else:
        checked["proposal_id_match"] = True

    # 2. merchant & session scope
    g_sess = str(grant.get("session_id") or "").strip()
    if g_sess and session_id and g_sess != str(session_id):
        checked["session_match"] = False
        reasons.append(f"SESSION_SCOPE_MISMATCH:{g_sess}!={session_id}")
    else:
        checked["session_match"] = True

    g_merch = str(grant.get("merchant_id") or "").strip()
    if g_merch and merchant_id and g_merch != str(merchant_id):
        checked["merchant_match"] = False
        reasons.append(f"MERCHANT_SCOPE_MISMATCH:{g_merch}!={merchant_id}")
    else:
        checked["merchant_match"] = True

    # 3. approver / role authorization (fail closed if missing!)
    role = str(grant.get("approver_role") or grant.get("role") or "").strip().upper()
    if not role:
        checked["approver_role_authorized"] = False
        reasons.append("MISSING_APPROVER_ROLE")
    elif role not in AUTHORIZED_APPROVER_ROLES:
        checked["approver_role_authorized"] = False
        reasons.append(f"UNAUTHORIZED_APPROVER_ROLE:{role}")
    else:
        checked["approver_role_authorized"] = True

    # 4. action_type match (accept V2 `action` alias; fail closed if missing!)
    g_action = str(grant.get("action_type") or grant.get("action") or "").strip().upper()
    p_action = str(proposal.get("action_type") or "").strip().upper()
    if not g_action or not p_action:
        checked["action_type_match"] = False
        reasons.append("MISSING_ACTION_TYPE")
    elif g_action != p_action:
        checked["action_type_match"] = False
        reasons.append(f"ACTION_TYPE_MISMATCH:{g_action}!={p_action}")
    else:
        checked["action_type_match"] = True

    # 5. order_id & payment_id match (fail closed if missing!)
    g_oid = str(grant.get("order_id") or "").strip()
    p_oid = str(proposal.get("order_id") or (order or {}).get("order_id") or (order or {}).get("id") or "").strip()
    if not g_oid or not p_oid:
        checked["order_id_match"] = False
        reasons.append("MISSING_ORDER_ID")
    elif g_oid != p_oid:
        checked["order_id_match"] = False
        reasons.append(f"ORDER_ID_MISMATCH:{g_oid}!={p_oid}")
    else:
        checked["order_id_match"] = True

    g_pid = str(grant.get("payment_id") or "").strip()
    p_pid = str(proposal.get("payment_id") or "").strip()
    if not g_pid or not p_pid:
        checked["payment_id_match"] = False
        reasons.append("MISSING_PAYMENT_ID")
    elif g_pid != p_pid:
        checked["payment_id_match"] = False
        reasons.append(f"PAYMENT_ID_MISMATCH:{g_pid}!={p_pid}")
    else:
        checked["payment_id_match"] = True

    # 6. amount & currency match (fail closed if amount missing!)
    g_amt = grant.get("amount")
    p_amt = proposal.get("amount")
    if g_amt is None or p_amt is None:
        checked["amount_match"] = False
        reasons.append("MISSING_AMOUNT")
    elif int(g_amt) != int(p_amt):
        checked["amount_match"] = False
        reasons.append(f"AMOUNT_MISMATCH:{g_amt}!={p_amt}")
    else:
        checked["amount_match"] = True

    g_cur = str(grant.get("currency") or "").strip().upper()
    p_cur = str(proposal.get("currency") or (order or {}).get("currency") or "").strip().upper()
    if g_cur and p_cur and g_cur != p_cur:
        checked["currency_match"] = False
        reasons.append(f"CURRENCY_MISMATCH:{g_cur}!={p_cur}")
    else:
        checked["currency_match"] = True

    # 7. expiry check (supports ISO-8601 datetime AND V2 integer logical world tick)
    exp_raw = grant.get("expires_at")
    if exp_raw is not None and exp_raw != "":
        if isinstance(exp_raw, (int, float)) and not isinstance(exp_raw, bool):
            current_tick = int((order or {}).get("world_tick") or 0)
            if int(exp_raw) <= current_tick:
                checked["not_expired"] = False
                reasons.append(f"APPROVAL_EXPIRED_TICK:{exp_raw}<={current_tick}")
            else:
                checked["not_expired"] = True
        else:
            exp_dt = _parse_iso_dt(exp_raw)
            if exp_dt is None:
                checked["not_expired"] = False
                reasons.append(f"INVALID_EXPIRES_AT:{exp_raw}")
            elif exp_dt <= now:
                checked["not_expired"] = False
                reasons.append(f"APPROVAL_EXPIRED:{exp_raw}")
            else:
                checked["not_expired"] = True
    else:
        checked["not_expired"] = True

    # 8. order_version match
    g_ver = grant.get("order_version")
    o_ver = proposal.get("order_version") if proposal.get("order_version") is not None else (order or {}).get("version")
    if g_ver is not None and o_ver is not None and int(g_ver) != int(o_ver):
        checked["order_version_match"] = False
        reasons.append(f"ORDER_VERSION_MISMATCH:{g_ver}!={o_ver}")
    else:
        checked["order_version_match"] = True

    # 9. canonical proposal_digest check
    g_digest = str(grant.get("proposal_digest") or "").strip()
    if g_digest:
        expected_digest = compute_v2_approval_digest(
            session_id=str(g_sess or session_id or ""),
            proposal_id=str(prop_id or grant_prop_id or ""),
            case_id=proposal.get("case_id") or grant.get("case_id"),
            action_type=p_action or g_action,
            params_json=dict(
                proposal.get("params_json")
                or {
                    "order_id": p_oid or g_oid,
                    "payment_id": p_pid or g_pid or None,
                    "amount": int(p_amt) if p_amt is not None else (int(g_amt) if g_amt is not None else None),
                    "currency": p_cur or g_cur or "VND",
                }
            ),
            evidence_refs=list(proposal.get("evidence_refs") or grant.get("evidence_refs") or []),
            expected_version=int(o_ver) if o_ver is not None else (int(g_ver) if g_ver is not None else 1),
            policy_version=str(grant.get("policy_version") or "FinResolve-Policy-v1.2"),
            approver_role=role or "DEMO_MANAGER",
            approver_id=str(grant.get("approver_id") or "demo_manager"),
        )
        if g_digest != expected_digest:
            checked["proposal_digest_match"] = False
            reasons.append("PROPOSAL_DIGEST_MISMATCH")
        else:
            checked["proposal_digest_match"] = True
    else:
        checked["proposal_digest_match"] = True

    # 10. used check
    if bool(grant.get("used", False)):
        checked["unused"] = False
        reasons.append("APPROVAL_ALREADY_USED")
    else:
        checked["unused"] = True

    # 11. idempotency_key match
    g_idem = str(grant.get("idempotency_key") or "").strip()
    p_idem = str(proposal.get("idempotency_key") or "").strip()
    if g_idem and p_idem and g_idem != p_idem:
        checked["idempotency_key_match"] = False
        reasons.append(f"IDEMPOTENCY_KEY_MISMATCH:{g_idem}!={p_idem}")
    else:
        checked["idempotency_key_match"] = True

    is_valid = len(reasons) == 0
    provenance = "VALIDATED_WORLD_GRANT" if is_valid else f"REJECTED_INVALID_GRANT:{','.join(reasons)}"
    return {
        "valid": is_valid,
        "reasons": reasons,
        "provenance": provenance,
        "checked_fields": checked,
    }
