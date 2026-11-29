"""Evidence-Based Incident Grouping & Noise Reduction (Prompt 15.4 Section 9).

Hard Invariants:
- Only group alerts where `incident["groupable"] is True` (operational/sync bursts such as
  D06/D08/OPEN_STAT) AND matching `(session_id, merchant_id, world_epoch, category, reason_code)`.
- NEVER group independent financial disputes (D01, D02, D04, D07, CLAIM_VERIF) across orders.
- Always classify groups as `RELATED_ALERTS` (never `CONFIRMED_SHARED_CAUSE` from time alone).
- Compute honest `PARTIALLY_RESOLVED` when some member alerts recovered while others remain active.
"""

from __future__ import annotations

from typing import Any


def _member_verdict(member: dict[str, Any]) -> str:
    verif = member.get("verification")
    return str(verif.get("verdict") or "") if isinstance(verif, dict) else ""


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
        recovered = sum(
            1
            for m in members
            if m.get("lifecycle_state") == "RECOVERED" and _member_verdict(m) == "VERIFIED_RECOVERY"
        )
        escalated = sum(1 for m in members if m.get("lifecycle_state") == "ESCALATED")
        active = total - recovered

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

        # Aggregate truthful member execution states (Prompt 15.6 Section 9)
        exec_counts: dict[str, int] = {}
        for m in members:
            es = str(m.get("execution_state") or "UNKNOWN")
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
            parts_exec: list[str] = []
            inv_n = exec_counts.get("INVESTIGATING", 0) + exec_counts.get("RULE_BASED_CHECK", 0)
            paused_n = exec_counts.get("BUDGET_EXHAUSTED", 0) + exec_counts.get(
                "PROVIDER_UNAVAILABLE", 0
            )
            queued_n = exec_counts.get("QUEUED", 0)
            ver_n = exec_counts.get("VERIFIED", 0)
            if inv_n:
                parts_exec.append(f"{inv_n} đang xử lý")
            if queued_n:
                parts_exec.append(f"{queued_n} đang chờ")
            if paused_n:
                parts_exec.append(f"{paused_n} tạm dừng AI")
            if ver_n:
                parts_exec.append(f"{ver_n} đã phục hồi")
            group_exec_state_vi = ", ".join(parts_exec) if parts_exec else group_lifecycle_vi

        groups.append(
            {
                "group_id": f"GRP-{lead.get('incident_id')}",
                "relationship_type": "RELATED_ALERTS" if total > 1 else "SINGLE_INCIDENT",
                "is_grouped": total > 1,
                "category": lead.get("category"),
                "category_label_vi": lead.get("category_label_vi"),
                "reason_code": lead.get("reason_code"),
                "title_vi": group_title,
                "summary_vi": group_summary,
                "severity": lead.get("severity"),
                "severity_vi": lead.get("severity_vi"),
                "lifecycle_state": group_lifecycle,
                "lifecycle_state_vi": group_lifecycle_vi,
                "execution_state": group_exec_state,
                "execution_state_vi": group_exec_state_vi,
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
