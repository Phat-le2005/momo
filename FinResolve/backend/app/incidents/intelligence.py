"""Structured Business Incident Intelligence Projection (Prompt 15.4).

Transforms authoritative PostgreSQL records (AnomalyObservation, Case, Evidence,
RecoveryCommand, ActionProposal, SupervisorJob) into a customer-centric, strictly
truthful Business Incident read model in Vietnamese.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.incidents.taxonomy import classify_anomaly
from app.models.actions import ActionProposal
from app.models.cases import Case
from app.models.monitoring import AnomalyObservation
from app.models.open_world import RecoveryCommand

SEVERITY_LABELS_VI: dict[str, str] = {
    "CRITICAL": "Nghiêm trọng",
    "HIGH": "Ưu tiên cao",
    "MEDIUM": "Trung bình",
    "LOW": "Thấp",
}

LIFECYCLE_LABELS_VI: dict[str, str] = {
    "OBSERVED": "Mới phát hiện",
    "INVESTIGATING": "AI đang kiểm tra",
    "RECOVERY_PENDING": "Đang chờ xử lý",
    "RECOVERED": "Đã phục hồi",
    "ESCALATED": "Cần nhân viên hỗ trợ",
    "WAITING_APPROVAL": "Cần bạn xác nhận",
    "CLOSED": "Đã đóng",
}

VERIFICATION_LABELS_VI: dict[str, str] = {
    "VERIFIED_RECOVERY": "Đã kiểm chứng phục hồi",
    "STILL_INCONSISTENT": "Vẫn còn sai lệch sau kiểm tra",
    "INSUFFICIENT_EVIDENCE": "Chưa đủ bằng chứng xác minh",
    "SOURCE_UNAVAILABLE": "Không kết nối được nguồn dữ liệu để xác minh",
    "UNKNOWN_OUTCOME": "Chưa xác định kết quả",
    "ESCALATED": "Đã chuyển nhân viên hỗ trợ",
}

RECOVERY_COMMAND_LABELS_VI: dict[str, str] = {
    "SYNC_ORDER_PAYMENT_STATUS": "Đồng bộ lại trạng thái đơn hàng từ thanh toán đã xác nhận",
    "REQUEST_ORDER_SYNC": "Đề xuất đồng bộ lại đơn hàng đã thanh toán",
    "REPLAY_OUTBOX_EVENT": "Gửi lại thông tin đang chờ đồng bộ",
    "HOLD_ORDER": "Tạm giữ đơn hàng để kiểm tra an toàn",
    "REFUND_EXECUTE": "Thực hiện hoàn tiền có kiểm soát",
}

RECOVERY_STATE_LABELS_VI: dict[str, str] = {
    "PROPOSED": "Đã đề xuất",
    "AUTHORIZED": "Đã được cấp phép",
    "EXECUTING": "Đang thực thi",
    "VERIFYING": "Đang kiểm chứng lại",
    "VERIFIED": "Đã thực thi và kiểm chứng",
    "REJECTED": "Bị từ chối bởi chính sách an toàn",
    "FAILED": "Thực thi không thành công",
    "UNKNOWN_OUTCOME": "Chưa xác định kết quả thực thi",
    "MANUAL_REVIEW": "Chuyển kiểm tra thủ công",
}

POLICY_DECISION_LABELS_VI: dict[str, str] = {
    "ALLOW": "Cho phép thực thi tự động",
    "APPROVAL_REQUIRED": "Yêu cầu người quản lý phê duyệt",
    "DENY": "Bị chặn bởi Policy Engine",
    "PENDING": "Đang chờ đánh giá chính sách",
}

EXECUTION_CERTAINTY_LABELS_VI: dict[str, str] = {
    "COMMAND_EXECUTION_VERIFIED": "Đã xác nhận thực thi bằng dữ liệu đọc lại",
    "COMMAND_EXECUTED_CONFIRMED": "Hệ thống nguồn xác nhận đã nhận lệnh",
    "COMMAND_EXECUTION_UNKNOWN": "Chưa chắc chắn lệnh đã được áp dụng",
    "UNKNOWN": "Chưa xác định độ chắc chắn",
    "NOT_EXECUTED": "Chưa thực thi",
}


def label_severity_vi(severity: str | None) -> str:
    return SEVERITY_LABELS_VI.get((severity or "").strip().upper(), "Trung bình")


def label_lifecycle_state_vi(state: str | None) -> str:
    return LIFECYCLE_LABELS_VI.get((state or "").strip().upper(), "Đang theo dõi")


def label_verification_verdict_vi(verdict: str | None) -> str:
    if not verdict:
        return "Chưa có xác minh cuối cùng"
    return VERIFICATION_LABELS_VI.get(verdict.strip().upper(), "Đang chờ kết quả kiểm chứng")


def label_recovery_command_vi(command: str | None) -> str:
    return RECOVERY_COMMAND_LABELS_VI.get(
        (command or "").strip().upper(), "Hành động khắc phục có kiểm soát"
    )


def label_recovery_state_vi(state: str | None) -> str:
    return RECOVERY_STATE_LABELS_VI.get((state or "").strip().upper(), "Đang cập nhật")


def label_policy_decision_vi(decision: str | None) -> str:
    norm = (decision or "").strip().upper()
    if norm.startswith("DENY"):
        return "Bị chặn bởi Policy Engine"
    return POLICY_DECISION_LABELS_VI.get(norm, "Chưa có quyết định chính sách")


def label_execution_certainty_vi(certainty: str | None) -> str:
    return EXECUTION_CERTAINTY_LABELS_VI.get(
        (certainty or "").strip().upper(), "Chưa xác định độ chắc chắn"
    )


def _fmt_vnd(value: Any) -> str:
    if isinstance(value, (int, float)):
        return f"{int(round(value)):,} ₫".replace(",", ".")
    return "Chưa có dữ liệu"


def _extract_observed_facts(
    *,
    anom: AnomalyObservation,
    reason_code: str,
) -> list[dict[str, Any]]:
    """Build structured, human-readable comparison facts from real evidence_refs & entities."""
    facts: list[dict[str, Any]] = []
    refs = [r for r in (anom.evidence_refs_json or []) if isinstance(r, dict)]
    ent = anom.affected_entities_json or {}
    obs_ts = anom.last_observed_at.isoformat()

    def _add(
        name_vi: str,
        observed_value: Any,
        expected: Any = None,
        unit: str | None = None,
        source: str = "MINI_STORE_COMMERCE_HTTP",
        evidence_ref: str | None = None,
        verification_level: str = "OBSERVED_FACT",
    ) -> None:
        if observed_value is None:
            return
        facts.append(
            {
                "name_vi": name_vi,
                "observed_value": observed_value,
                "expected_or_threshold": expected,
                "unit": unit,
                "source": source,
                "observed_at": obs_ts,
                "evidence_ref": evidence_ref,
                "verification_level": verification_level,
            }
        )

    for ref in refs:
        src = str(ref.get("source") or "MINI_STORE_COMMERCE_HTTP")
        ep = str(ref.get("endpoint") or ref.get("event_id") or "")

        # D01 / D02 Payment & Order status comparison
        if "payment_status" in ref:
            _add("Trạng thái thanh toán", ref.get("payment_status"), "SUCCEEDED", None, src, ep)
        if "is_synced_to_order" in ref:
            _add(
                "Đã đồng bộ vào đơn hàng",
                "Chưa đồng bộ" if ref.get("is_synced_to_order") is False else "Đã đồng bộ",
                "Đã đồng bộ",
                None,
                src,
                ep,
            )
        if "order_status" in ref:
            expected_os = "CONFIRMED" if reason_code == "PAYMENT_SUCCESS_ORDER_PENDING" else None
            _add("Trạng thái đơn hàng", ref.get("order_status"), expected_os, None, src, ep)
        if "amount_vnd" in ref and ref.get("amount_vnd") is not None:
            _add("Số tiền giao dịch", _fmt_vnd(ref.get("amount_vnd")), None, "VND", src, ep)
        if "age_seconds" in ref and ref.get("age_seconds") is not None:
            _add("Thời gian chờ đồng bộ", f"{ref.get('age_seconds')} giây", None, "giây", src, ep)
        if "stalled_seconds" in ref and ref.get("stalled_seconds") is not None:
            _add(
                "Thời gian đơn bị dừng", f"{ref.get('stalled_seconds')} giây", None, "giây", src, ep
            )

        # D04 Refund accounting
        if "refunded_amount_vnd" in ref:
            paid_vnd = ent.get("payment_amount_vnd")
            committed_vnd = ent.get("committed_refund_vnd")
            if paid_vnd is not None:
                _add("Số tiền thanh toán ban đầu", _fmt_vnd(paid_vnd), None, "VND", src, ep)
            _add("Đã hoàn tiền", _fmt_vnd(ref.get("refunded_amount_vnd")), None, "VND", src, ep)
            _add(
                "Đang chờ hoàn tiền",
                _fmt_vnd(ref.get("pending_refund_amount_vnd")),
                None,
                "VND",
                src,
                ep,
            )
            unk_raw = ref.get("unknown_refund_amount_vnd")
            if isinstance(unk_raw, (int, float)) and unk_raw > 0:
                _add(
                    "Hoàn tiền chưa rõ kết quả",
                    _fmt_vnd(unk_raw),
                    "0 ₫",
                    "VND",
                    src,
                    ep,
                )
            if isinstance(paid_vnd, (int, float)) and isinstance(committed_vnd, (int, float)):
                _add(
                    "Tổng giá trị cam kết hoàn",
                    _fmt_vnd(committed_vnd),
                    f"<= {_fmt_vnd(paid_vnd)}",
                    "VND",
                    src,
                    ep,
                )
                if committed_vnd > paid_vnd:
                    _add(
                        "Số tiền vượt mức cho phép",
                        _fmt_vnd(committed_vnd - paid_vnd),
                        "0 ₫",
                        "VND",
                        src,
                        ep,
                    )

        # D05 Inventory
        if "on_hand_qty" in ref:
            _add("Tồn kho thực tế", ref.get("on_hand_qty"), ">= 0", "sản phẩm", src, ep)
        if "reserved_qty" in ref:
            _add(
                "Số lượng đang giữ cho đơn",
                ref.get("reserved_qty"),
                f"<= {ref.get('on_hand_qty')}" if ref.get("on_hand_qty") is not None else ">= 0",
                "sản phẩm",
                src,
                ep,
            )

        # D06 Event delivery
        if "event_type" in ref and ref.get("event_id"):
            _add(
                "Loại sự kiện chậm đồng bộ",
                ref.get("event_type"),
                "Đã nhận qua push",
                None,
                src,
                ep,
            )

        # D07 Reconciliation
        if "reconciliation_required" in ref:
            _add(
                "Yêu cầu đối soát tài chính",
                "Có" if ref.get("reconciliation_required") else "Không",
                "Không",
                None,
                src,
                ep,
            )
        if ref.get("provider_response_code"):
            _add(
                "Mã phản hồi cổng thanh toán",
                ref.get("provider_response_code"),
                None,
                None,
                src,
                ep,
            )

        # D08 Operational backlog
        if "outbox_lag_count" in ref:
            _add(
                "Hàng đợi đồng bộ (Outbox Lag)",
                ref.get("outbox_lag_count"),
                "< 10",
                "sự kiện",
                src,
                ep,
            )
        if "unsynced_payments" in ref:
            _add(
                "Giao dịch chưa đồng bộ",
                ref.get("unsynced_payments"),
                "< 5",
                "giao dịch",
                src,
                ep,
            )

        # CLAIM_VERIF Receipt comparison
        if ref.get("source") == "PAYMENT_RECEIPT_CLAIM_VERIFIER":
            extracted = ref.get("extracted_claim") or {}
            auth_cmp = ref.get("authoritative_comparison") or {}
            discrepancies = ref.get("discrepancies") or []
            if isinstance(extracted, dict) and extracted.get("claimed_amount_vnd"):
                _add(
                    "Số tiền đọc từ biên lai",
                    _fmt_vnd(extracted.get("claimed_amount_vnd")),
                    _fmt_vnd(auth_cmp.get("authoritative_amount_vnd"))
                    if isinstance(auth_cmp, dict) and auth_cmp.get("authoritative_amount_vnd")
                    else None,
                    "VND",
                    src,
                    "OCR_CLAIM",
                    "CLAIM",
                )
            if isinstance(extracted, dict) and extracted.get("claimed_txn_ref"):
                _add(
                    "Mã giao dịch trên biên lai",
                    extracted.get("claimed_txn_ref"),
                    auth_cmp.get("authoritative_txn_ref") if isinstance(auth_cmp, dict) else None,
                    None,
                    src,
                    "OCR_CLAIM",
                    "CLAIM",
                )
            if discrepancies:
                _add(
                    "Điểm mâu thuẫn phát hiện",
                    f"{len(discrepancies)} điểm không khớp",
                    "0 điểm mâu thuẫn",
                    None,
                    src,
                    "CLAIM_VERIFIER",
                )

        # OPEN_STAT Statistical baseline deviations
        if isinstance(ref.get("metrics"), list):
            for m in ref["metrics"]:
                if not isinstance(m, dict):
                    continue
                m_name = str(m.get("metric") or "")
                m_label = {
                    "p95_latency_ms": "Độ trễ phản hồi (p95)",
                    "error_rate": "Tỷ lệ lỗi hệ thống",
                    "outbox_lag": "Hàng đợi đồng bộ",
                }.get(m_name, m_name)
                m_unit = {"p95_latency_ms": "ms", "error_rate": "%", "outbox_lag": "sự kiện"}.get(
                    m_name
                )
                _add(
                    m_label,
                    m.get("observed"),
                    f"Mức nền: {m.get('baseline_median')} (Z={m.get('robust_z_score')})",
                    m_unit,
                    src,
                    m_name,
                    "DERIVED_STAT",
                )

    return facts


def _build_business_impact(
    *,
    anom: AnomalyObservation,
    category: str,
) -> dict[str, Any]:
    """Quantify impact conservatively without fabricating financial loss."""
    ent = anom.affected_entities_json or {}
    refs = [r for r in (anom.evidence_refs_json or []) if isinstance(r, dict)]
    order_count = 1 if anom.affected_order_id else 0
    payment_count = 1 if anom.affected_payment_id else 0

    observed_amount: int | None = None
    for candidate in (
        ent.get("payment_amount_vnd"),
        *(r.get("amount_vnd") for r in refs),
    ):
        if isinstance(candidate, (int, float)) and candidate > 0:
            observed_amount = int(round(candidate))
            break

    if category in ("PAYMENT", "REFUND", "RECEIPT") and (order_count or payment_count):
        amt_part = (
            f" (giá trị giao dịch liên quan: {_fmt_vnd(observed_amount)})"
            if observed_amount
            else ""
        )
        return {
            "status": "CONFIRMED" if observed_amount is not None else "POTENTIAL",
            "status_vi": (
                "Ảnh hưởng đã xác nhận trên đối tượng cụ thể"
                if observed_amount is not None
                else "Ảnh hưởng tiềm năng (chưa đủ dữ liệu giá trị)"
            ),
            "summary_vi": (
                f"Ảnh hưởng trực tiếp đến {order_count} đơn hàng và {payment_count} giao dịch "
                f"thanh toán{amt_part}. Chưa tự động quy đổi thành tổn thất tài chính thực tế."
            ),
            "affected_order_count": order_count,
            "affected_payment_count": payment_count,
            "observed_transaction_value_vnd": observed_amount,
        }

    if category in ("OPERATIONS", "SYNC"):
        outbox = next((r.get("outbox_lag_count") for r in refs if "outbox_lag_count" in r), None)
        unsynced = next(
            (r.get("unsynced_payments") for r in refs if "unsynced_payments" in r), None
        )
        if outbox is not None or unsynced is not None:
            return {
                "status": "CONFIRMED",
                "status_vi": "Ảnh hưởng vận hành đã quan sát được",
                "summary_vi": (
                    f"Tồn đọng đồng bộ: {outbox if outbox is not None else 0} sự kiện "
                    f"hàng đợi và {unsynced if unsynced is not None else 0} giao dịch chờ đồng bộ."
                ),
                "affected_order_count": order_count,
                "affected_payment_count": payment_count,
                "observed_transaction_value_vnd": observed_amount,
            }
        return {
            "status": "POTENTIAL",
            "status_vi": "Ảnh hưởng tiềm năng đến tốc độ vận hành",
            "summary_vi": (
                "Biến động vận hành có thể làm chậm trải nghiệm khách hàng; "
                "chưa đo được tổn thất doanh thu cụ thể."
            ),
            "affected_order_count": order_count,
            "affected_payment_count": payment_count,
            "observed_transaction_value_vnd": observed_amount,
        }

    return {
        "status": "INSUFFICIENT_DATA",
        "status_vi": "Chưa đủ dữ liệu để định lượng ảnh hưởng",
        "summary_vi": (
            "Cần thêm bằng chứng đối chiếu để xác định mức độ ảnh hưởng kinh doanh cụ thể."
        ),
        "affected_order_count": order_count,
        "affected_payment_count": payment_count,
        "observed_transaction_value_vnd": observed_amount,
    }


def _build_root_cause(
    *,
    anom: AnomalyObservation,
    title_vi: str,
) -> dict[str, Any]:
    """Strictly distinguish symptom, suspected hypothesis, and confirmed root cause.

    HARD INVARIANT: `VERIFIED_RECOVERY` proves state recovery, NEVER root cause confirmation!
    """
    return {
        "status": "UNKNOWN",
        "status_vi": "Chưa xác minh nguyên nhân gốc",
        "observed_symptom_vi": title_vi,
        "hypothesis_vi": None,
        "confirmed_cause_vi": None,
        "note_vi": (
            "Hệ thống đã xác nhận triệu chứng từ dữ liệu thực tế"
            + (
                " và đã kiểm chứng trạng thái phục hồi, nhưng chưa tự suy diễn nguyên nhân gốc."
                if anom.verification_verdict == "VERIFIED_RECOVERY"
                else "; nguyên nhân gốc chưa được chứng minh."
            )
        ),
    }


EXECUTION_STATE_LABELS_VI: dict[str, str] = {
    "MONITORING": "Đang giám sát",
    "DETECTED": "Đã phát hiện sự cố",
    "QUEUED": "Đang chờ điều tra",
    "INVESTIGATING": "AI thực sự đang điều tra",
    "RULE_BASED_CHECK": "Đang kiểm tra bằng quy tắc",
    "WAITING_APPROVAL": "Cần người có quyền xác nhận",
    "EXECUTING": "Đang thực hiện hành động",
    "VERIFYING": "Đang kiểm chứng kết quả",
    "VERIFIED": "Đã kiểm chứng phục hồi",
    "BUDGET_EXHAUSTED": "Tạm dừng phân tích nâng cao (hết ngân sách)",
    "PROVIDER_UNAVAILABLE": "Không thể kết nối mô hình AI",
    "INTERRUPTED": "Điều tra bị gián đoạn",
    "MANUAL_SUPPORT": "Cần nhân viên hỗ trợ",
    "UNKNOWN": "Chưa đủ thông tin xác định",
}


def resolve_truthful_execution_state(
    *,
    lifecycle_state: str | None,
    verification_verdict: str | None,
    active_job_status: str | None,
    has_pending_approval: bool,
    has_unknown_cmd: bool,
    has_executing_cmd: bool = False,
    has_verifying_cmd: bool = False,
    llm_budget_exhausted: bool = False,
    llm_execution_state: str | None = None,
    worker_online: bool = True,
) -> tuple[str, str]:
    """Derive truthful AI execution state from real job/budget/worker/command signals.

    HARD INVARIANTS (Prompt 15.5 Section 7):
    - Lifecycle `INVESTIGATING` alone NEVER proves AI is running.
    - `QUEUED` NEVER maps to `INVESTIGATING`.
    - `BUDGET_EXHAUSTED` NEVER displays as active AI investigation.
    """
    ls = (lifecycle_state or "").strip().upper()
    vv = (verification_verdict or "").strip().upper()
    job = (active_job_status or "").strip().upper()
    llm_st = (llm_execution_state or "").strip().upper()

    if ls == "RECOVERED" and vv == "VERIFIED_RECOVERY":
        return "VERIFIED", EXECUTION_STATE_LABELS_VI["VERIFIED"]
    if has_unknown_cmd or vv == "UNKNOWN_OUTCOME" or ls == "ESCALATED":
        return "MANUAL_SUPPORT", EXECUTION_STATE_LABELS_VI["MANUAL_SUPPORT"]
    if has_pending_approval or ls == "WAITING_APPROVAL":
        return "WAITING_APPROVAL", EXECUTION_STATE_LABELS_VI["WAITING_APPROVAL"]
    if has_executing_cmd:
        return "EXECUTING", EXECUTION_STATE_LABELS_VI["EXECUTING"]
    if has_verifying_cmd:
        return "VERIFYING", EXECUTION_STATE_LABELS_VI["VERIFYING"]

    if job == "RUNNING" and worker_online:
        if llm_budget_exhausted or llm_st == "BUDGET_EXHAUSTED":
            return "BUDGET_EXHAUSTED", EXECUTION_STATE_LABELS_VI["BUDGET_EXHAUSTED"]
        if llm_st == "DEMO_RULES_FALLBACK":
            return "RULE_BASED_CHECK", EXECUTION_STATE_LABELS_VI["RULE_BASED_CHECK"]
        return "INVESTIGATING", EXECUTION_STATE_LABELS_VI["INVESTIGATING"]

    if job == "QUEUED":
        if llm_budget_exhausted or llm_st == "BUDGET_EXHAUSTED":
            return "BUDGET_EXHAUSTED", EXECUTION_STATE_LABELS_VI["BUDGET_EXHAUSTED"]
        return "QUEUED", EXECUTION_STATE_LABELS_VI["QUEUED"]

    if llm_budget_exhausted or llm_st == "BUDGET_EXHAUSTED":
        return "BUDGET_EXHAUSTED", EXECUTION_STATE_LABELS_VI["BUDGET_EXHAUSTED"]
    if llm_st == "PROVIDER_UNAVAILABLE":
        return "PROVIDER_UNAVAILABLE", EXECUTION_STATE_LABELS_VI["PROVIDER_UNAVAILABLE"]

    if job in ("FAILED", "CANCELLED") or ls in ("INVESTIGATING", "RECOVERY_PENDING"):
        return "INTERRUPTED", EXECUTION_STATE_LABELS_VI["INTERRUPTED"]
    if ls == "OBSERVED":
        return "DETECTED", EXECUTION_STATE_LABELS_VI["DETECTED"]
    return "UNKNOWN", EXECUTION_STATE_LABELS_VI["UNKNOWN"]


def _build_recommended_action(
    *,
    anom: AnomalyObservation,
    reason_code: str,
    has_pending_approval: bool,
    has_unknown_cmd: bool,
    execution_state: str,
) -> dict[str, Any]:
    """Build reason-code-specific, policy-truthful next-step guidance."""
    ls = (anom.lifecycle_state or "").upper()
    vv = (anom.verification_verdict or "").upper()

    if ls == "RECOVERED" and vv == "VERIFIED_RECOVERY":
        return {
            "bucket": "COMPLETED",
            "actor": "NONE",
            "actor_label_vi": "Không cần thao tác",
            "action_vi": "Sự cố đã được kiểm chứng phục hồi — bạn chỉ cần theo dõi nếu tái diễn",
            "reason_vi": (
                "Bộ kiểm chứng độc lập đã đọc lại dữ liệu nguồn và xác nhận trạng thái ổn định."
            ),
            "preconditions": [],
            "requires_approval": False,
            "priority": "LOW",
            "can_ai_handle": True,
        }

    if has_unknown_cmd or vv == "UNKNOWN_OUTCOME":
        return {
            "bucket": "MANUAL_SUPPORT",
            "actor": "OPERATOR",
            "actor_label_vi": "Nhân viên vận hành",
            "action_vi": "Kiểm tra trực tiếp trạng thái trên hệ thống bán hàng trước khi thử lại",
            "reason_vi": (
                "Lệnh phục hồi trước đó chưa xác định được kết quả; hệ thống tự động khóa thao "
                "tác lặp lại để tránh tác động trùng."
            ),
            "preconditions": ["Đọc lại trạng thái đơn hàng & thanh toán trên MiniStore"],
            "requires_approval": True,
            "priority": "CRITICAL",
            "can_ai_handle": False,
        }

    if has_pending_approval or ls == "WAITING_APPROVAL":
        return {
            "bucket": "NEEDS_DECISION",
            "actor": "MANAGER",
            "actor_label_vi": "Quản lý cửa hàng",
            "action_vi": (
                "Xem bằng chứng đối chiếu và phê duyệt hoặc từ chối đề xuất xử lý trong hồ sơ"
            ),
            "reason_vi": (
                "Policy Engine yêu cầu xác nhận của người quản lý trước khi thực hiện hành động "
                "ảnh hưởng tài chính."
            ),
            "preconditions": ["Kiểm tra khớp số tiền, mã đơn hàng và mã giao dịch"],
            "requires_approval": True,
            "priority": "HIGH",
            "can_ai_handle": False,
        }

    if reason_code in ("REFUND_EXCEEDS_PAID_AMOUNT", "REFUND_EXCESSIVE_AND_UNKNOWN"):
        return {
            "bucket": "NEEDS_DECISION",
            "actor": "FINANCE_OPERATOR",
            "actor_label_vi": "Nhân viên tài chính",
            "action_vi": (
                "Kiểm tra yêu cầu hoàn tiền trước khi phê duyệt vì tổng giá trị vượt số tiền đã "
                "thanh toán"
            ),
            "reason_vi": (
                "Không được phép tự động hoàn tiền vượt quá số tiền khách hàng đã thanh toán."
            ),
            "preconditions": ["Đối chiếu danh sách giao dịch hoàn tiền đã thực hiện và đang chờ"],
            "requires_approval": True,
            "priority": "CRITICAL",
            "can_ai_handle": False,
        }

    if reason_code in (
        "RECEIPT_CLAIM_CONTRADICTED",
        "RECEIPT_IMAGE_UNREADABLE",
        "RECEIPT_CLAIM_UNVERIFIABLE",
    ):
        return {
            "bucket": "NEEDS_INFO"
            if reason_code != "RECEIPT_CLAIM_CONTRADICTED"
            else "MANUAL_SUPPORT",
            "actor": "OPERATOR",
            "actor_label_vi": "Nhân viên CSKH / Đối soát",
            "action_vi": (
                "Yêu cầu khách hàng cung cấp lại ảnh biên lai rõ nét hoặc mã giao dịch chính xác"
                if reason_code != "RECEIPT_CLAIM_CONTRADICTED"
                else "Đối chiếu biên lai khách hàng với sao kê cổng thanh toán trước khi phản hồi"
            ),
            "reason_vi": (
                "Hệ thống không tự động xác nhận hoặc từ chối khiếu nại khi biên lai chưa khớp "
                "dữ liệu giao dịch."
            ),
            "preconditions": ["Kiểm tra mã tham chiếu giao dịch từ ngân hàng/ví MoMo"],
            "requires_approval": True,
            "priority": "HIGH",
            "can_ai_handle": False,
        }

    if reason_code == "LATE_PAYMENT_ON_CANCELLED_ORDER":
        return {
            "bucket": "NEEDS_DECISION",
            "actor": "MANAGER",
            "actor_label_vi": "Quản lý cửa hàng",
            "action_vi": (
                "Kiểm tra lý do hủy đơn và quyết định hoàn tiền hoặc tạo đơn mới cho khách"
            ),
            "reason_vi": (
                "Đơn hàng đã hủy không bao giờ được tự động khôi phục để tránh giao nhầm hàng."
            ),
            "preconditions": ["Xác nhận tiền đã vào tài khoản merchant"],
            "requires_approval": True,
            "priority": "CRITICAL",
            "can_ai_handle": False,
        }

    if ls == "ESCALATED":
        return {
            "bucket": "MANUAL_SUPPORT",
            "actor": "OPERATOR",
            "actor_label_vi": "Nhân viên vận hành",
            "action_vi": "Mở hồ sơ điều tra để xem toàn bộ bằng chứng và xử lý thủ công",
            "reason_vi": "AI Guardian đã chuyển chuyên viên xem xét để đảm bảo an toàn nghiệp vụ.",
            "preconditions": [],
            "requires_approval": False,
            "priority": "HIGH",
            "can_ai_handle": False,
        }

    if execution_state in ("INVESTIGATING", "RULE_BASED_CHECK", "EXECUTING", "VERIFYING"):
        return {
            "bucket": "AI_HANDLING",
            "actor": "AI_GUARDIAN",
            "actor_label_vi": "AI Guardian",
            "action_vi": (
                "AI Guardian đang thực sự điều tra và đối chiếu dữ liệu xác thực"
                if execution_state == "INVESTIGATING"
                else "Hệ thống đang kiểm tra theo quy tắc an toàn hoặc xác minh kết quả"
            ),
            "reason_vi": "Phiên xử lý đang chạy thực tế; bạn chưa cần thao tác thủ công.",
            "preconditions": [],
            "requires_approval": False,
            "priority": "MEDIUM",
            "can_ai_handle": True,
        }

    if execution_state == "QUEUED":
        return {
            "bucket": "QUEUED",
            "actor": "AI_GUARDIAN",
            "actor_label_vi": "Đang chờ AI xử lý",
            "action_vi": "Sự cố đã được phát hiện và đang chờ đến lượt điều tra",
            "reason_vi": "Hồ sơ nằm trong hàng đợi xử lý; chưa bắt đầu phiên suy luận.",
            "preconditions": [],
            "requires_approval": False,
            "priority": "MEDIUM",
            "can_ai_handle": True,
        }

    if execution_state == "BUDGET_EXHAUSTED":
        return {
            "bucket": "PAUSED",
            "actor": "OPERATOR",
            "actor_label_vi": "Tạm dừng phân tích AI",
            "action_vi": (
                "Phân tích nâng cao đang tạm dừng do đạt giới hạn sử dụng. "
                "Xem bảng dữ liệu đối chiếu để xử lý thủ công nếu cần"
            ),
            "reason_vi": (
                "Ngân sách LLM của phiên đã đạt giới hạn an toàn; các cơ chế giám sát xác định "
                "vẫn tiếp tục theo dõi."
            ),
            "preconditions": [],
            "requires_approval": False,
            "priority": "HIGH",
            "can_ai_handle": False,
        }

    if execution_state == "INTERRUPTED":
        return {
            "bucket": "MANUAL_SUPPORT",
            "actor": "OPERATOR",
            "actor_label_vi": "Nhân viên vận hành",
            "action_vi": (
                "Quá trình điều tra chưa hoàn tất. Xem nguyên nhân gián đoạn và hướng xử lý "
                "tiếp theo"
            ),
            "reason_vi": "Không có tiến trình điều tra nào đang chạy cho hồ sơ này.",
            "preconditions": [],
            "requires_approval": False,
            "priority": "HIGH",
            "can_ai_handle": False,
        }

    return {
        "bucket": "MANUAL_SUPPORT",
        "actor": "OPERATOR",
        "actor_label_vi": "Nhân viên vận hành",
        "action_vi": "Xem bảng dữ liệu đối chiếu và theo dõi diễn biến tiếp theo",
        "reason_vi": "Sự cố mới được ghi nhận; chưa có lệnh phục hồi nào được thực thi.",
        "preconditions": [],
        "requires_approval": False,
        "priority": "MEDIUM",
        "can_ai_handle": False,
    }


def _build_before_after(
    *,
    anom: AnomalyObservation,
    reason_code: str,
) -> list[dict[str, str]] | None:
    """Only emit Before/After rows when VERIFIED_RECOVERY exists on this exact occurrence."""
    if anom.lifecycle_state != "RECOVERED" or anom.verification_verdict != "VERIFIED_RECOVERY":
        return None
    if reason_code == "PAYMENT_SUCCESS_ORDER_PENDING":
        return [
            {
                "field_vi": "Trạng thái thanh toán",
                "before_vi": "Đã thanh toán thành công",
                "after_vi": "Đã thanh toán thành công",
            },
            {
                "field_vi": "Trạng thái đơn hàng",
                "before_vi": "Chờ thanh toán (chưa xác nhận)",
                "after_vi": "Đã xác nhận đồng bộ",
            },
            {
                "field_vi": "Kiểm chứng độc lập",
                "before_vi": "Phát hiện sai lệch",
                "after_vi": "Đã kiểm chứng phục hồi",
            },
        ]
    return [
        {
            "field_vi": "Trạng thái sự cố",
            "before_vi": "Phát hiện bất thường",
            "after_vi": "Đã kiểm chứng phục hồi",
        },
        {
            "field_vi": "Thời điểm xác minh",
            "before_vi": anom.first_observed_at.isoformat(),
            "after_vi": (
                anom.verified_recovered_at.isoformat()
                if anom.verified_recovered_at
                else anom.last_observed_at.isoformat()
            ),
        },
    ]


def build_business_incident(
    *,
    anom: AnomalyObservation,
    linked_case: Case | None = None,
    recovery_commands: list[RecoveryCommand] | None = None,
    approvals: list[ActionProposal] | None = None,
    active_job_status: str | None = None,
    evidence_count: int = 0,
    source_available: bool = True,
    freshness: str = "FRESH",
    llm_budget_exhausted: bool = False,
    llm_execution_state: str | None = None,
    worker_online: bool = True,
) -> dict[str, Any]:
    """Project an AnomalyObservation + related authoritative records into a Business Incident."""
    cls = classify_anomaly(
        detector_code=anom.detector_code,
        anomaly_type=anom.anomaly_type,
        affected_order_id=anom.affected_order_id,
        affected_payment_id=anom.affected_payment_id,
        affected_entities=anom.affected_entities_json or {},
        evidence_refs=anom.evidence_refs_json or [],
    )
    occurrence_id = f"{anom.id}:occ:{anom.occurrence_count}"

    # Strictly classify recovery command linkage (DIRECT_ANOMALY_ID vs CASE_FALLBACK)
    projected_cmds: list[dict[str, Any]] = []
    has_unknown_cmd = False
    has_executing_cmd = False
    has_verifying_cmd = False
    for rc in recovery_commands or []:
        is_direct = rc.anomaly_id == anom.id
        if rc.state == "UNKNOWN_OUTCOME" or rc.execution_certainty in (
            "UNKNOWN",
            "COMMAND_EXECUTION_UNKNOWN",
        ):
            has_unknown_cmd = True
        if rc.state == "EXECUTING":
            has_executing_cmd = True
        if rc.state == "VERIFYING":
            has_verifying_cmd = True
        projected_cmds.append(
            {
                "id": rc.id,
                "anomaly_id": rc.anomaly_id,
                "case_id": rc.case_id,
                "command": rc.command,
                "command_vi": label_recovery_command_vi(rc.command),
                "state": rc.state,
                "state_vi": label_recovery_state_vi(rc.state),
                "policy_decision": rc.policy_decision,
                "policy_decision_vi": label_policy_decision_vi(rc.policy_decision),
                "execution_certainty": rc.execution_certainty,
                "execution_certainty_vi": label_execution_certainty_vi(rc.execution_certainty),
                "linkage_confidence": "DIRECT_ANOMALY_ID" if is_direct else "CASE_FALLBACK",
                "http_status": rc.http_status,
                "created_at": rc.created_at.isoformat(),
                "updated_at": rc.updated_at.isoformat(),
            }
        )

    pending_approvals = [a for a in (approvals or []) if a.status == "PROPOSED"]
    execution_state, execution_state_vi = resolve_truthful_execution_state(
        lifecycle_state=anom.lifecycle_state,
        verification_verdict=anom.verification_verdict,
        active_job_status=active_job_status,
        has_pending_approval=len(pending_approvals) > 0,
        has_unknown_cmd=has_unknown_cmd,
        has_executing_cmd=has_executing_cmd,
        has_verifying_cmd=has_verifying_cmd,
        llm_budget_exhausted=llm_budget_exhausted,
        llm_execution_state=llm_execution_state,
        worker_online=worker_online,
    )

    observed_facts = _extract_observed_facts(anom=anom, reason_code=cls.reason_code)
    affected_entities: list[dict[str, str]] = []
    if anom.affected_order_id:
        affected_entities.append(
            {
                "type": "ORDER",
                "id": anom.affected_order_id,
                "label_vi": f"Đơn hàng {anom.affected_order_id}",
            }
        )
    if anom.affected_payment_id:
        affected_entities.append(
            {
                "type": "PAYMENT",
                "id": anom.affected_payment_id,
                "label_vi": f"Giao dịch {anom.affected_payment_id}",
            }
        )
    variant_id = (anom.affected_entities_json or {}).get("variant_id")
    if variant_id:
        affected_entities.append(
            {"type": "INVENTORY", "id": str(variant_id), "label_vi": f"Sản phẩm {variant_id}"}
        )

    return {
        "incident_id": anom.id,
        "anomaly_id": anom.id,
        "occurrence_id": occurrence_id,
        "occurrence_count": anom.occurrence_count,
        "is_recurring": anom.occurrence_count > 1,
        "session_id": anom.session_id,
        "merchant_id": anom.merchant_id,
        "world_epoch": anom.world_epoch,
        "detector_code": anom.detector_code,
        "anomaly_type": anom.anomaly_type,
        "category": cls.category,
        "category_label_vi": cls.category_label_vi,
        "reason_code": cls.reason_code,
        "title_vi": cls.title_vi,
        "summary_vi": cls.summary_vi,
        "groupable": cls.groupable,
        "evidence_view_type": cls.evidence_view_type,
        "severity": anom.severity,
        "severity_vi": label_severity_vi(anom.severity),
        "lifecycle_state": anom.lifecycle_state,
        "lifecycle_state_vi": label_lifecycle_state_vi(anom.lifecycle_state),
        "execution_state": execution_state,
        "execution_state_vi": execution_state_vi,
        "affected_order_id": anom.affected_order_id,
        "affected_payment_id": anom.affected_payment_id,
        "affected_entities": affected_entities,
        "observed_facts": observed_facts,
        "business_impact": _build_business_impact(anom=anom, category=cls.category),
        "root_cause": _build_root_cause(anom=anom, title_vi=cls.title_vi),
        "recommended_action": _build_recommended_action(
            anom=anom,
            reason_code=cls.reason_code,
            has_pending_approval=len(pending_approvals) > 0,
            has_unknown_cmd=has_unknown_cmd,
            execution_state=execution_state,
        ),
        "investigation": {
            "linked_case_id": anom.linked_case_id,
            "case_state": linked_case.state if linked_case else None,
            "active_job_status": active_job_status,
            "execution_state": execution_state,
            "execution_state_vi": execution_state_vi,
            "pending_approval_count": len(pending_approvals),
        },
        "resolution": {
            "recovery_source": anom.recovery_source,
            "recovery_commands": projected_cmds,
            "verified_recovered_at": (
                anom.verified_recovered_at.isoformat() if anom.verified_recovered_at else None
            ),
        },
        "verification": {
            "verdict": anom.verification_verdict,
            "verdict_vi": label_verification_verdict_vi(anom.verification_verdict),
        },
        "before_after": _build_before_after(anom=anom, reason_code=cls.reason_code),
        "data_quality": {
            "freshness": freshness,
            "completeness": "COMPLETE" if observed_facts else "PARTIAL",
            "evidence_available": bool(evidence_count > 0 or observed_facts),
            "evidence_count": evidence_count,
            "source_available": source_available,
        },
        "first_observed_at": anom.first_observed_at.isoformat(),
        "last_observed_at": anom.last_observed_at.isoformat(),
        "observed_at": datetime.now(UTC).isoformat(),
    }


def build_executive_summary_vi(
    *,
    active_count: int,
    needs_user_count: int,
    ai_handling_count: int,
    verified_recovered_count: int,
    telemetry_available: bool,
    freshness: str,
    queued_count: int = 0,
    budget_exhausted: bool = False,
) -> str:
    """Generate one concise, strictly truthful Vietnamese executive summary sentence."""
    if not telemetry_available or freshness == "STALE":
        return (
            "Guardian chưa có đủ dữ liệu mới từ hệ thống bán hàng để xác nhận tình trạng hiện "
            "tại của cửa hàng."
        )
    if active_count == 0:
        if verified_recovered_count > 0:
            return (
                f"Hiện chưa ghi nhận sự cố mới đang mở; AI Guardian đã kiểm chứng phục hồi "
                f"{verified_recovered_count} sự cố trong phiên này."
            )
        return (
            "Cửa hàng đang vận hành bình thường trong phạm vi dữ liệu đã quan sát; "
            "chưa phát hiện sự cố mới."
        )
    if budget_exhausted:
        return (
            f"Đang có {active_count} sự cố hoạt động. Phân tích AI nâng cao đang tạm dừng do "
            "đạt giới hạn ngân sách phiên; bộ giám sát xác định vẫn tiếp tục theo dõi."
        )
    if needs_user_count > 0:
        return (
            f"Đang có {active_count} sự cố đang hoạt động, trong đó {needs_user_count} sự cố cần "
            "bạn quyết định hoặc kiểm tra trực tiếp."
        )
    if ai_handling_count > 0:
        return (
            f"Đang có {active_count} sự cố hoạt động và AI Guardian đang thực sự xử lý "
            f"{ai_handling_count} hồ sơ theo quy trình an toàn."
        )
    if queued_count > 0:
        return (
            f"Đang có {active_count} sự cố hoạt động, trong đó {queued_count} hồ sơ đang chờ "
            "đến lượt điều tra."
        )
    return f"Đang ghi nhận {active_count} sự cố cần theo dõi trong phiên làm việc hiện tại."
