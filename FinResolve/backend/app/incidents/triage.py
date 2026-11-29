"""Intelligent Incident Triage & Tiered Routing (Prompt 15.6 Section 5 & 6).

Separates 4 operational tiers so FinResolve stays quiet when healthy, uses deterministic
verification/recovery when sufficient, and reserves Agentic LLM reasoning for complex,
contradictory, or novel Open-World anomalies.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TriageDecision:
    route: str
    requires_llm: bool
    reason_vi: str
    escalation_conditions: tuple[str, ...]


def triage_anomaly(
    *,
    detector_code: str,
    anomaly_type: str,
    severity: str,
    evidence_refs: list[dict[str, Any]] | None = None,
    affected_entities: dict[str, Any] | None = None,
) -> TriageDecision:
    """Deterministically route an anomaly to the lightest safe operational tier."""
    code = (detector_code or "").strip().upper()
    atype = (anomaly_type or "").strip().upper()
    _ = severity, evidence_refs, affected_entities

    # D03: Fulfillment delay is primarily a merchant business task unless technically blocked
    if code == "D03" or atype == "ORDER_STALLED":
        return TriageDecision(
            route="BUSINESS_ACTION_REQUIRED",
            requires_llm=False,
            reason_vi=(
                "Đơn hàng chậm xử lý thuộc công việc vận hành giao nhận; nhắc nhân viên xử lý "
                "trước khi tốn ngân sách điều tra AI."
            ),
            escalation_conditions=(
                "Phát hiện lỗi kỹ thuật chặn chuyển trạng thái đơn",
                "Mâu thuẫn dữ liệu thanh toán hoặc tồn kho đi kèm",
            ),
        )

    # D06: Delayed outbox event recovered deterministically via pull reconciliation
    if code == "D06" or atype == "MISSING_EVENT_DELIVERY":
        return TriageDecision(
            route="DETERMINISTIC_CHECK",
            requires_llm=False,
            reason_vi=(
                "Sự kiện đồng bộ trễ được đối chiếu và thu hồi xác định qua kênh đồng bộ dự "
                "phòng, không cần gọi LLM."
            ),
            escalation_conditions=("Mất sự kiện lặp lại kéo dài hoặc không thể thu hồi",),
        )

    # D08: Operational backlog threshold breach -> deterministic monitoring first
    if code == "D08" or atype == "OPERATIONAL_DEGRADATION":
        return TriageDecision(
            route="DETERMINISTIC_CHECK",
            requires_llm=False,
            reason_vi=(
                "Ngưỡng tồn đọng vận hành được xác định trực tiếp từ chỉ số đo thực tế; "
                "chỉ nâng cấp sang LLM khi kéo dài hoặc kèm suy giảm đa tín hiệu."
            ),
            escalation_conditions=("Tồn đọng tiếp tục tăng sau 2 chu kỳ quét",),
        )

    # D01: Clean payment-order sync mismatch -> eligible for controlled automatic recovery
    if code == "D01" or atype in ("PAYMENT_SYNC_MISMATCH", "PAYMENT_ORDER_DESYNC"):
        return TriageDecision(
            route="SAFE_AUTOMATIC_RECOVERY",
            requires_llm=False,
            reason_vi=(
                "Sai lệch trạng thái đơn hàng và thanh toán có thể đối chiếu xác định và "
                "phục hồi có kiểm soát qua Policy Engine."
            ),
            escalation_conditions=(
                "Lệnh đồng bộ bị từ chối hoặc thất bại",
                "Kết quả thực thi không xác định (UNKNOWN_OUTCOME)",
            ),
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
        )

    return TriageDecision(
        route="LLM_INVESTIGATION_REQUIRED",
        requires_llm=True,
        reason_vi="Bất thường chưa phân loại cần Agentic AI điều tra bằng chứng thực tế.",
        escalation_conditions=("Chuyển hỗ trợ thủ công nếu không đủ dữ liệu",),
    )
