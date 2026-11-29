"""Evidence-Based Incident Grouping & Noise Reduction (Prompt 15.6.1 Section 18).

Hard Invariants:
- Only group alerts where `incident["groupable"] is True` (operational/sync/fulfillment alerts)
  AND matching `(session_id, merchant_id, world_epoch, category, reason_code)`.
- NEVER group independent financial disputes (D01, D02, D04, D07, CLAIM_VERIF) across orders.
- Always classify groups as `RELATED_ALERTS` (never `CONFIRMED_SHARED_CAUSE` from time alone).
- Compute honest `PARTIALLY_RESOLVED` when some member alerts recovered while others remain active.
- Group ID is stable across lead-incident changes (derived from grouping key hash).
- Group severity is NEVER lower than the highest active member severity.
- Mixed execution states represent ALL meaningful member states without dropping any.
"""

from __future__ import annotations

import hashlib
from typing import Any

_SEVERITY_RANK: dict[str, int] = {
    "CRITICAL": 4,
    "HIGH": 3,
    "MEDIUM": 2,
    "LOW": 1,
}

_SEVERITY_VI: dict[str, str] = {
    "CRITICAL": "Khẩn cấp",
    "HIGH": "Cao",
    "MEDIUM": "Trung bình",
    "LOW": "Thấp",
}

_EXEC_STATE_LABELS_VI: dict[str, str] = {
    "QUEUED": "đang chờ",
    "INVESTIGATING": "đang điều tra",
    "RULE_BASED_CHECK": "kiểm tra xác định",
    "EXECUTING": "đang thực thi",
    "VERIFYING": "đang kiểm chứng",
    "WAITING_APPROVAL": "chờ phê duyệt",
    "BUDGET_EXHAUSTED": "tạm dừng AI",
    "PROVIDER_UNAVAILABLE": "tạm dừng AI",
    "ESCALATED": "cần hỗ trợ",
    "UNKNOWN_OUTCOME": "kết quả bất định",
    "VERIFIED": "đã kiểm chứng phục hồi",
    "OBSERVED": "đang theo dõi",
    "BUSINESS_ACTION_REQUIRED": "cần nhân viên xử lý",
}


def _member_verdict(member: dict[str, Any]) -> str:
    verif = member.get("verification")
    return str(verif.get("verdict") or "") if isinstance(verif, dict) else ""


def _stable_group_id(key: tuple[Any, ...], lead_id: Any) -> str:
    if key[0] == "SINGLE":
        return f"GRP-{lead_id}"
    raw = "|".join(str(part or "") for part in key)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12].upper()
    return f"GRP-{digest}"


def group_business_incidents(incidents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group related operational/sync incidents while keeping financial incidents separate."""
    buckets: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    ordered_keys: list[tuple[Any, ...]] = []

    for inc in incidents:
        if inc.get("groupable"):
            key: tuple[Any, ...] = (
                "GROUP",
                inc.get("session_id"),
                inc.get("merchant_id"),
                inc.get("world_epoch"),
                inc.get("category"),
                inc.get("reason_code"),
            )
        else:
            # Independent incident: strictly 1-to-1 group key so financial disputes never merge!
            key = ("SINGLE", inc.get("incident_id"))

        if key not in buckets:
            buckets[key] = []
            ordered_keys.append(key)
        buckets[key].append(inc)

    groups: list[dict[str, Any]] = []
    for key in ordered_keys:
        members = buckets[key]
        lead = members[0]
        total = len(members)
        recovered_members = [
            m
            for m in members
            if m.get("lifecycle_state") == "RECOVERED" and _member_verdict(m) == "VERIFIED_RECOVERY"
        ]
        active_members = [m for m in members if m not in recovered_members]
        recovered = len(recovered_members)
        escalated = sum(1 for m in members if m.get("lifecycle_state") == "ESCALATED")
        active = len(active_members)

        # Group severity = max severity across ACTIVE members (or all members if all recovered)
        sev_pool = active_members if active_members else members
        best_sev = max(
            (str(m.get("severity") or "MEDIUM").upper() for m in sev_pool),
            key=lambda s: _SEVERITY_RANK.get(s, 0),
        )
        best_sev_vi = _SEVERITY_VI.get(best_sev, str(lead.get("severity_vi") or "Trung bình"))

        if total == 1:
            group_lifecycle = str(lead.get("lifecycle_state") or "OBSERVED")
            group_lifecycle_vi = str(lead.get("lifecycle_state_vi") or "Đang theo dõi")
            group_title = str(lead.get("title_vi") or "")
            group_summary = str(lead.get("summary_vi") or "")
        else:
            if recovered == total:
                group_lifecycle = "RECOVERED"
                group_lifecycle_vi = f"Đã kiểm chứng phục hồi ({recovered}/{total})"
            elif recovered > 0:
                group_lifecycle = "PARTIALLY_RESOLVED"
                group_lifecycle_vi = f"Đã xử lý một phần ({recovered}/{total} đã kiểm chứng)"
            elif escalated > 0:
                group_lifecycle = "ESCALATED"
                group_lifecycle_vi = f"Cần hỗ trợ ({escalated}/{total} đã chuyển chuyên viên)"
            else:
                group_lifecycle = "INVESTIGATING"
                group_lifecycle_vi = f"Đang theo dõi ({active}/{total} cảnh báo hoạt động)"

            if str(lead.get("reason_code") or "").upper() == "D03":
                group_title = f"Có {total} đơn hàng đã quá thời hạn chuẩn bị hàng"
            else:
                group_title = f"{lead.get('title_vi')} ({total} cảnh báo liên quan)"

            if recovered > 0 and active > 0:
                group_summary = (
                    f"Đã kiểm chứng {recovered}/{total} mục được xử lý ổn định. "
                    f"Còn {active} mục chưa hoàn tất."
                )
            else:
                group_summary = (
                    f"Gom nhóm {total} cảnh báo cùng loại trong cùng cửa hàng và phiên vận hành "
                    "(liên quan theo dấu hiệu quan sát, chưa kết luận chung nguyên nhân gốc)."
                )

        # Aggregate ALL truthful member execution states (Prompt 15.6.1 Section 18)
        exec_counts: dict[str, int] = {}
        for m in members:
            es = str(m.get("execution_state") or m.get("lifecycle_state") or "UNKNOWN").upper()
            exec_counts[es] = exec_counts.get(es, 0) + 1

        if total == 1:
            group_exec_state = str(lead.get("execution_state") or "UNKNOWN")
            group_exec_state_vi = str(
                lead.get("execution_state_vi") or lead.get("lifecycle_state_vi") or "Đang theo dõi"
            )
        elif len(exec_counts) == 1:
            group_exec_state = next(iter(exec_counts.keys()))
            group_exec_state_vi = str(
                lead.get("execution_state_vi") or lead.get("lifecycle_state_vi") or "Đang theo dõi"
            )
        else:
            group_exec_state = "MIXED"
            # Preserve EVERY member state without silently dropping any
            merged_labels: dict[str, int] = {}
            for st_key, cnt in exec_counts.items():
                lbl = _EXEC_STATE_LABELS_VI.get(st_key, "chưa xác định")
                merged_labels[lbl] = merged_labels.get(lbl, 0) + cnt
            group_exec_state_vi = ", ".join(f"{cnt} {lbl}" for lbl, cnt in merged_labels.items())

        groups.append(
            {
                "group_id": _stable_group_id(key, lead.get("incident_id")),
                "relationship_type": "RELATED_ALERTS" if total > 1 else "SINGLE_INCIDENT",
                "is_grouped": total > 1,
                "category": lead.get("category"),
                "category_label_vi": lead.get("category_label_vi"),
                "reason_code": lead.get("reason_code"),
                "title_vi": group_title,
                "summary_vi": group_summary,
                "severity": best_sev,
                "severity_vi": best_sev_vi,
                "lifecycle_state": group_lifecycle,
                "lifecycle_state_vi": group_lifecycle_vi,
                "execution_state": group_exec_state,
                "execution_state_vi": group_exec_state_vi,
                "execution_state_counts": exec_counts,
                "total_alerts": total,
                "active_alerts": active,
                "recovered_alerts": recovered,
                "lead_incident_id": lead.get("incident_id"),
                "recommended_action": lead.get("recommended_action"),
                "first_observed_at": min(str(m.get("first_observed_at") or "") for m in members),
                "last_observed_at": max(str(m.get("last_observed_at") or "") for m in members),
                "members": members,
            }
        )

    return groups
