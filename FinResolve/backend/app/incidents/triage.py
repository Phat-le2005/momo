"""Intelligent Incident Triage & Tiered Routing (Prompt 15.6.1 Sections 5, 6, 7).

Separates 7 operational routes so FinResolve stays quiet on normal activity, verifies
deterministically when sufficient, distinguishes merchant fulfillment tasks from technical
failures, uses Policy-Engine-authorized deterministic recovery for clean sync mismatches,
and reserves Agentic LLM reasoning for complex, contradictory, or novel Open-World anomalies.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

TRIAGE_ROUTES: frozenset[str] = frozenset(
    {
        "NORMAL_ACTIVITY",
        "WATCH_ONLY",
        "DETERMINISTIC_CHECK",
        "BUSINESS_ACTION_REQUIRED",
        "SAFE_AUTOMATIC_RECOVERY",
        "LLM_INVESTIGATION_REQUIRED",
        "HUMAN_REVIEW_REQUIRED",
    }
)


@dataclass(frozen=True)
class TriageDecision:
    route: str
    requires_llm: bool
    reason_vi: str
    escalation_conditions: tuple[str, ...]
    escalated: bool = False
    escalation_trigger: str | None = None
    evidence_revision: str = ""


def compute_evidence_revision(
    *,
    severity: str,
    evidence_refs: list[dict[str, Any]] | None = None,
    affected_entities: dict[str, Any] | None = None,
) -> str:
    """Compute a stable short digest of anomaly evidence so unchanged scans don't re-triage."""
    payload = {
        "severity": (severity or "").strip().upper(),
        "evidence_refs": evidence_refs or [],
        "affected_entities": affected_entities or {},
    }
    raw = json.dumps(payload, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _extract_flags(
    evidence_refs: list[dict[str, Any]] | None,
    affected_entities: dict[str, Any] | None,
) -> dict[str, Any]:
    """Inspect evidence_refs & affected_entities for technical blocks or contradictions."""
    entities = dict(affected_entities or {})
    refs = list(evidence_refs or [])

    technically_blocked = bool(
        entities.get("technically_blocked")
        or str(entities.get("fulfillment_state") or "").upper() == "TECHNICALLY_BLOCKED"
        or any(
            bool(r.get("technically_blocked"))
            or str(r.get("fulfillment_state") or "").upper() == "TECHNICALLY_BLOCKED"
            for r in refs
        )
    )
    payment_contradiction = bool(
        entities.get("payment_contradiction")
        or entities.get("reconciliation_required")
        or str(entities.get("reconciliation_status") or "").upper() == "RECONCILIATION_REQUIRED"
        or any(
            bool(r.get("payment_contradiction"))
            or bool(r.get("reconciliation_required"))
            or str(r.get("reconciliation_status") or "").upper() == "RECONCILIATION_REQUIRED"
            for r in refs
        )
    )
    inventory_contradiction = bool(
        entities.get("inventory_contradiction")
        or any(bool(r.get("inventory_contradiction")) for r in refs)
    )
    amount_mismatch = bool(
        entities.get("amount_mismatch") or any(bool(r.get("amount_mismatch")) for r in refs)
    )
    order_status = str(entities.get("order_status") or "").upper()
    if not order_status:
        for r in refs:
            if r.get("order_status"):
                order_status = str(r.get("order_status")).upper()
                break

    outbox_lag = 0
    unsynced_payments = 0
    for r in refs:
        if r.get("outbox_lag_count") is not None:
            outbox_lag = max(outbox_lag, int(r.get("outbox_lag_count") or 0))
        if r.get("unsynced_payments") is not None:
            unsynced_payments = max(unsynced_payments, int(r.get("unsynced_payments") or 0))
    if entities.get("outbox_lag_count") is not None:
        outbox_lag = max(outbox_lag, int(entities.get("outbox_lag_count") or 0))
    if entities.get("unsynced_payments") is not None:
        unsynced_payments = max(unsynced_payments, int(entities.get("unsynced_payments") or 0))

    return {
        "technically_blocked": technically_blocked,
        "payment_contradiction": payment_contradiction,
        "inventory_contradiction": inventory_contradiction,
        "amount_mismatch": amount_mismatch,
        "order_status": order_status,
        "multi_signal_backlog": outbox_lag > 0 and unsynced_payments > 0,
        "has_evidence": bool(refs) or bool(entities),
    }


def triage_anomaly(
    *,
    detector_code: str,
    anomaly_type: str,
    severity: str,
    evidence_refs: list[dict[str, Any]] | None = None,
    affected_entities: dict[str, Any] | None = None,
    observation_count: int = 1,
    occurrence_count: int = 1,
    prior_recovery_failed: bool = False,
) -> TriageDecision:
    """Deterministically route an anomaly using evidence, severity, persistence, and history."""
    code = (detector_code or "").strip().upper()
    atype = (anomaly_type or "").strip().upper()
    sev = (severity or "MEDIUM").strip().upper()
    flags = _extract_flags(evidence_refs, affected_entities)
    ev_rev = compute_evidence_revision(
        severity=sev,
        evidence_refs=evidence_refs,
        affected_entities=affected_entities,
    )

    # Low-severity weak early operational signal -> WATCH_ONLY until persistence confirms it
    if sev == "LOW" and observation_count <= 1 and code in ("D08", "OPEN_STAT"):
        return TriageDecision(
            route="WATCH_ONLY",
            requires_llm=False,
            reason_vi=(
                "Tín hiệu mức thấp mới xuất hiện ở chu kỳ đầu; tiếp tục theo dõi thêm dữ liệu "
                "và chỉ nâng cấp khi kéo dài hoặc tăng mức độ ảnh hưởng."
            ),
            escalation_conditions=(
                "Tín hiệu tái xuất hiện ở chu kỳ quét tiếp theo (observation_count >= 2)",
                "Mức độ nghiêm trọng tăng lên MEDIUM/HIGH/CRITICAL",
            ),
            escalated=False,
            escalation_trigger=None,
            evidence_revision=ev_rev,
        )

    # D03: Fulfillment SLA delay is a merchant task UNLESS technically blocked or contradicted
    if code == "D03" or atype == "ORDER_STALLED":
        if (
            flags["technically_blocked"]
            or flags["payment_contradiction"]
            or flags["inventory_contradiction"]
            or sev in ("HIGH", "CRITICAL")
        ):
            triggers: list[str] = []
            if flags["technically_blocked"]:
                triggers.append("TECHNICALLY_BLOCKED")
            if flags["payment_contradiction"]:
                triggers.append("PAYMENT_CONTRADICTION")
            if flags["inventory_contradiction"]:
                triggers.append("INVENTORY_CONTRADICTION")
            if sev in ("HIGH", "CRITICAL"):
                triggers.append(f"SEVERITY_{sev}")
            return TriageDecision(
                route="LLM_INVESTIGATION_REQUIRED",
                requires_llm=True,
                reason_vi=(
                    "Đơn hàng chậm xử lý có kèm dấu hiệu chặn kỹ thuật hoặc mâu thuẫn dữ liệu "
                    "thanh toán/tồn kho — nâng cấp sang Agentic AI điều tra chuyên sâu."
                ),
                escalation_conditions=("Chuyển chuyên viên phê duyệt nếu vượt phạm vi an toàn",),
                escalated=True,
                escalation_trigger=",".join(triggers),
                evidence_revision=ev_rev,
            )
        return TriageDecision(
            route="BUSINESS_ACTION_REQUIRED",
            requires_llm=False,
            reason_vi=(
                "Đơn hàng đã vượt thời hạn chuẩn bị hàng theo SLA vận hành; cần nhân viên kho/bán "
                "hàng xử lý, chưa có dấu hiệu lỗi kỹ thuật nên không tiêu tốn ngân sách LLM."
            ),
            escalation_conditions=(
                "Phát hiện lỗi kỹ thuật chặn chuyển trạng thái đơn",
                "Mâu thuẫn dữ liệu thanh toán hoặc tồn kho đi kèm",
            ),
            escalated=False,
            escalation_trigger=None,
            evidence_revision=ev_rev,
        )

    if (
        code == "D06"
        and (affected_entities or {}).get("delivery_skill") == "COMMERCE_EVENT_REDELIVERY_V1"
    ):
        return TriageDecision(
            route="SAFE_AUTOMATIC_RECOVERY",
            requires_llm=False,
            reason_vi="Thử gửi lại một sự kiện outbox đã được xác minh còn thiếu.",
            escalation_conditions=("Nguồn hoặc phiên bản outbox thay đổi",),
            evidence_revision=ev_rev,
        )

    # D06: Delayed outbox event recovered deterministically via pull reconciliation
    if code == "D06" or atype == "MISSING_EVENT_DELIVERY":
        if occurrence_count >= 2 or observation_count >= 3 or sev == "CRITICAL":
            return TriageDecision(
                route="LLM_INVESTIGATION_REQUIRED",
                requires_llm=True,
                reason_vi=(
                    "Sự kiện đồng bộ bị thiếu lặp lại nhiều chu kỳ hoặc tái diễn sau khi thu hồi "
                    "— nâng cấp sang Agentic AI điều tra nguyên nhân gốc."
                ),
                escalation_conditions=("Chuyển kỹ thuật kiểm tra outbox nếu mất sự kiện kéo dài",),
                escalated=True,
                escalation_trigger=(
                    "RECURRENT_MISSING_EVENT"
                    if occurrence_count >= 2
                    else "PERSISTENT_MISSING_EVENT"
                ),
                evidence_revision=ev_rev,
            )
        return TriageDecision(
            route="DETERMINISTIC_CHECK",
            requires_llm=False,
            reason_vi=(
                "Sự kiện đồng bộ trễ được đối chiếu và thu hồi xác định qua kênh đồng bộ dự "
                "phòng, không cần gọi LLM."
            ),
            escalation_conditions=("Mất sự kiện lặp lại kéo dài hoặc tái diễn nhiều lần",),
            escalated=False,
            escalation_trigger=None,
            evidence_revision=ev_rev,
        )

    # D08: Operational backlog -> deterministic check first; escalate if persistent/multi-signal
    if code == "D08" or atype == "OPERATIONAL_DEGRADATION":
        if observation_count >= 3 or sev == "CRITICAL" or flags["multi_signal_backlog"]:
            trigger = (
                "MULTI_SIGNAL_BACKLOG"
                if flags["multi_signal_backlog"]
                else ("SEVERITY_CRITICAL" if sev == "CRITICAL" else "PERSISTENT_BACKLOG_3_CYCLES")
            )
            return TriageDecision(
                route="LLM_INVESTIGATION_REQUIRED",
                requires_llm=True,
                reason_vi=(
                    "Tồn đọng vận hành kéo dài nhiều chu kỳ hoặc có nhiều tín hiệu suy giảm đồng "
                    "thời — nâng cấp sang Agentic AI điều tra chuyên sâu."
                ),
                escalation_conditions=("Chuyển chuyên viên vận hành nếu hàng đợi tiếp tục tăng",),
                escalated=True,
                escalation_trigger=trigger,
                evidence_revision=ev_rev,
            )
        return TriageDecision(
            route="DETERMINISTIC_CHECK",
            requires_llm=False,
            reason_vi=(
                "Ngưỡng tồn đọng vận hành được xác định trực tiếp từ chỉ số đo thực tế; "
                "chỉ nâng cấp sang LLM khi kéo dài từ 3 chu kỳ quét hoặc suy giảm đa tín hiệu."
            ),
            escalation_conditions=(
                "Tồn đọng tiếp tục kéo dài >= 3 chu kỳ quét",
                "Xuất hiện suy giảm đa tín hiệu (outbox lag + unsynced payments)",
            ),
            escalated=False,
            escalation_trigger=None,
            evidence_revision=ev_rev,
        )

    # D01: Clean payment-order sync mismatch -> SAFE_AUTOMATIC_RECOVERY unless contradicted/failed
    if code == "D01" or atype in ("PAYMENT_SYNC_MISMATCH", "PAYMENT_ORDER_DESYNC"):
        if (
            prior_recovery_failed
            or flags["payment_contradiction"]
            or flags["amount_mismatch"]
            or flags["order_status"] == "CANCELLED"
        ):
            trigger = (
                "PRIOR_RECOVERY_FAILED"
                if prior_recovery_failed
                else (
                    "ORDER_CANCELLED_CONTRADICTION"
                    if flags["order_status"] == "CANCELLED"
                    else "PAYMENT_OR_AMOUNT_CONTRADICTION"
                )
            )
            return TriageDecision(
                route="LLM_INVESTIGATION_REQUIRED",
                requires_llm=True,
                reason_vi=(
                    "Sai lệch thanh toán có mâu thuẫn dữ liệu hoặc phục hồi xác định trước đó "
                    "không thành công — nâng cấp sang Agentic AI điều tra."
                ),
                escalation_conditions=(
                    "Chuyển chuyên viên phê duyệt nếu phát sinh rủi ro tài chính",
                ),
                escalated=True,
                escalation_trigger=trigger,
                evidence_revision=ev_rev,
            )
        return TriageDecision(
            route="SAFE_AUTOMATIC_RECOVERY",
            requires_llm=False,
            reason_vi=(
                "Sai lệch trạng thái đơn hàng và thanh toán có thể đối chiếu xác định và "
                "phục hồi có kiểm soát qua Policy Engine & Verifier độc lập."
            ),
            escalation_conditions=(
                "Lệnh đồng bộ bị từ chối hoặc thất bại",
                "Kết quả thực thi không xác định (UNKNOWN_OUTCOME)",
                "Phát hiện mâu thuẫn số tiền hoặc trạng thái đơn hàng",
            ),
            escalated=False,
            escalation_trigger=None,
            evidence_revision=ev_rev,
        )

    if code == "CARO_CANDIDATES":
        return TriageDecision(
            route="LLM_INVESTIGATION_REQUIRED",
            requires_llm=True,
            reason_vi="Khiếu nại có nhiều giao dịch thuộc phạm vi cần đối chiếu.",
            escalation_conditions=("Không xác định được giao dịch hoặc thiếu ngân sách",),
            evidence_revision=ev_rev,
        )

    # Complex financial, receipt, inventory, or Open-World anomalies -> Agentic AI Investigation
    if code in ("D02", "D04", "D05", "D07", "CLAIM_VERIF", "OPEN_STAT", "OPEN_MV"):
        return TriageDecision(
            route="LLM_INVESTIGATION_REQUIRED",
            requires_llm=True,
            reason_vi=(
                "Tình huống có mâu thuẫn bằng chứng tài chính, rủi ro hoàn tiền/tồn kho hoặc "
                "bất thường Open-World cần Agentic AI suy luận đa bước."
            ),
            escalation_conditions=("Chuyển chuyên viên phê duyệt nếu vượt giới hạn chính sách",),
            escalated=False,
            escalation_trigger=None,
            evidence_revision=ev_rev,
        )

    return TriageDecision(
        route="LLM_INVESTIGATION_REQUIRED",
        requires_llm=True,
        reason_vi="Bất thường chưa phân loại cần Agentic AI điều tra bằng chứng thực tế.",
        escalation_conditions=("Chuyển hỗ trợ thủ công nếu không đủ dữ liệu",),
        escalated=False,
        escalation_trigger=None,
        evidence_revision=ev_rev,
    )


def build_triage_audit_record(
    *,
    anomaly_id: str,
    occurrence_count: int,
    session_id: str,
    merchant_id: str,
    world_epoch: int,
    decision: TriageDecision,
    evidence_refs: list[dict[str, Any]] | None = None,
    outcome: str = "ROUTED",
    decided_at: datetime | None = None,
) -> dict[str, Any]:
    """Build a traceable, schema-consistent triage audit record stored on AnomalyObservation."""
    ts = (decided_at or datetime.now(UTC)).isoformat()
    return {
        "anomaly_id": anomaly_id,
        "occurrence_count": occurrence_count,
        "session_id": session_id,
        "merchant_id": merchant_id,
        "world_epoch": world_epoch,
        "route": decision.route,
        "requires_llm": decision.requires_llm,
        "reason_vi": decision.reason_vi,
        "evidence_refs": list(evidence_refs or []),
        "evidence_revision": decision.evidence_revision,
        "decision_timestamp": ts,
        "escalation_conditions": list(decision.escalation_conditions),
        "escalated": decision.escalated,
        "escalation_trigger": decision.escalation_trigger,
        "outcome": outcome,
    }
