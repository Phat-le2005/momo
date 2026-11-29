"""Deterministic Business Incident Taxonomy derived from real detector conditions (Prompt 15.4).

Every reason code here maps 1-to-1 to conditions actually emitted by:
- `app/monitoring/detectors.py` (D01..D08)
- `app/monitoring/service.py` (CLAIM_VERIF)
- `app/observability/open_world_detector.py` (OPEN_STAT, OPEN_MV)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class IncidentClassification:
    category: str  # PAYMENT | ORDER | REFUND | INVENTORY | SYNC | RECEIPT | OPERATIONS | UNKNOWN
    category_label_vi: str
    reason_code: str
    title_vi: str
    summary_vi: str
    groupable: bool
    evidence_view_type: str  # PAYMENT | REFUND | RECEIPT | INVENTORY | OPERATIONAL | GENERIC


CATEGORY_LABELS_VI: dict[str, str] = {
    "PAYMENT": "Thanh toán",
    "ORDER": "Đơn hàng",
    "REFUND": "Hoàn tiền",
    "INVENTORY": "Tồn kho",
    "SYNC": "Đồng bộ dữ liệu",
    "RECEIPT": "Đối chiếu biên lai",
    "OPERATIONS": "Vận hành hệ thống",
    "UNKNOWN": "Bất thường chưa phân loại",
}


def _first_ev(evidence_refs: list[dict[str, Any]], key: str) -> Any:
    for item in evidence_refs:
        if isinstance(item, dict) and key in item and item[key] is not None:
            return item[key]
    return None


def _fmt_vnd(amount: Any) -> str | None:
    if isinstance(amount, (int, float)) and amount > 0:
        return f"{int(round(amount)):,} ₫".replace(",", ".")
    return None


def _fmt_duration(seconds: Any) -> str | None:
    if not isinstance(seconds, (int, float)) or seconds < 0:
        return None
    secs = int(round(seconds))
    if secs < 60:
        return f"{secs} giây"
    days, rem_day = divmod(secs, 86400)
    hours, rem_hour = divmod(rem_day, 3600)
    mins, rem_sec = divmod(rem_hour, 60)
    if days > 0:
        parts = [f"{days} ngày"]
        if hours > 0:
            parts.append(f"{hours} giờ")
        if mins > 0:
            parts.append(f"{mins} phút")
        return " ".join(parts)
    if hours > 0:
        parts = [f"{hours} giờ"]
        if mins > 0:
            parts.append(f"{mins} phút")
        return " ".join(parts)
    if rem_sec == 0:
        return f"{mins} phút"
    return f"{mins} phút {rem_sec} giây"


def classify_anomaly(
    *,
    detector_code: str,
    anomaly_type: str,
    affected_order_id: str | None,
    affected_payment_id: str | None,
    affected_entities: dict[str, Any],
    evidence_refs: list[dict[str, Any]],
) -> IncidentClassification:
    """Classify an AnomalyObservation into a specific business reason code and Vietnamese copy."""
    code = (detector_code or "").strip().upper()
    atype = (anomaly_type or "").strip().upper()
    entities = affected_entities or {}
    refs = [r for r in (evidence_refs or []) if isinstance(r, dict)]

    # --- D01: Payment Confirmed Without Order Sync ---
    if code == "D01" or atype in ("PAYMENT_SYNC_MISMATCH", "PAYMENT_ORDER_DESYNC"):
        age_txt = _fmt_duration(_first_ev(refs, "age_seconds"))
        order_ref = affected_order_id or str(entities.get("order_id") or "")
        pay_ref = affected_payment_id or str(entities.get("payment_id") or "")
        extra = f" (đã chờ {age_txt})" if age_txt else ""
        return IncidentClassification(
            category="PAYMENT",
            category_label_vi=CATEGORY_LABELS_VI["PAYMENT"],
            reason_code="PAYMENT_SUCCESS_ORDER_PENDING",
            title_vi="Đã nhận tiền nhưng đơn hàng chưa được xác nhận",
            summary_vi=(
                f"Giao dịch {pay_ref or 'thanh toán'} đã ghi nhận thành công nhưng đơn hàng "
                f"{order_ref or 'liên quan'} vẫn đang ở trạng thái chờ thanh toán{extra}."
            ),
            groupable=False,
            evidence_view_type="PAYMENT",
        )

    # --- D02: Late Payment On Cancelled Order ---
    if code == "D02" or atype == "LATE_PAYMENT_ON_CANCELLED_ORDER":
        amt_txt = _fmt_vnd(_first_ev(refs, "amount_vnd"))
        order_ref = affected_order_id or str(entities.get("order_id") or "")
        amt_part = f" số tiền {amt_txt}" if amt_txt else ""
        return IncidentClassification(
            category="PAYMENT",
            category_label_vi=CATEGORY_LABELS_VI["PAYMENT"],
            reason_code="LATE_PAYMENT_ON_CANCELLED_ORDER",
            title_vi="Đã nhận thanh toán cho đơn hàng đã bị hủy",
            summary_vi=(
                f"Hệ thống nhận được giao dịch thành công{amt_part} cho đơn hàng "
                f"{order_ref or 'đã hủy'}. Đơn hàng không được tự động khôi phục và cần kiểm tra "
                "đối soát hoặc hoàn tiền."
            ),
            groupable=False,
            evidence_view_type="PAYMENT",
        )

    # --- D03: Stalled Order ---
    if code == "D03" or atype == "ORDER_STALLED":
        order_status = str(
            entities.get("order_status") or _first_ev(refs, "status") or "CONFIRMED"
        ).upper()
        age_txt = _fmt_duration(_first_ev(refs, "stalled_seconds"))
        order_ref = affected_order_id or str(entities.get("order_id") or "")
        if order_status == "PROCESSING":
            reason_code = "ORDER_STALLED_PROCESSING"
            title = "Đơn hàng đang xử lý quá thời gian cho phép"
            status_vi = "đang xử lý"
        else:
            reason_code = "ORDER_STALLED_CONFIRMED"
            title = "Đơn hàng đã xác nhận nhưng chậm xử lý"
            status_vi = "đã xác nhận"
        dur_part = f" trong {age_txt}" if age_txt else ""
        return IncidentClassification(
            category="ORDER",
            category_label_vi=CATEGORY_LABELS_VI["ORDER"],
            reason_code=reason_code,
            title_vi=title,
            summary_vi=(
                f"Đơn hàng {order_ref or 'cần kiểm tra'} giữ nguyên trạng thái {status_vi}"
                f"{dur_part}, vượt thời hạn xử lý theo cấu hình hiện tại (công việc vận hành, "
                "chưa kết luận lỗi kỹ thuật)."
            ),
            groupable=True,
            evidence_view_type="OPERATIONAL",
        )

    # --- D04: Refund Anomaly ---
    if code == "D04" or atype == "REFUND_ANOMALY":
        paid = int(entities.get("payment_amount_vnd") or 0)
        committed = int(entities.get("committed_refund_vnd") or 0)
        unknown_amt = int(_first_ev(refs, "unknown_refund_amount_vnd") or 0)
        is_excessive = committed > paid > 0
        has_unknown = unknown_amt > 0

        if is_excessive and has_unknown:
            reason_code = "REFUND_EXCESSIVE_AND_UNKNOWN"
            title = "Tổng hoàn tiền vượt mức và có giao dịch chưa rõ kết quả"
        elif is_excessive:
            reason_code = "REFUND_EXCEEDS_PAID_AMOUNT"
            title = "Yêu cầu hoàn tiền vượt số tiền đã thanh toán"
        else:
            reason_code = "REFUND_UNKNOWN_OUTCOME_PENDING"
            title = "Giao dịch hoàn tiền chưa rõ kết quả từ cổng thanh toán"

        paid_txt = _fmt_vnd(paid)
        comm_txt = _fmt_vnd(committed)
        if is_excessive and paid_txt and comm_txt:
            excess_txt = _fmt_vnd(committed - paid)
            summary = (
                f"Tổng giá trị hoàn tiền ghi nhận ({comm_txt}) vượt số tiền đã thanh toán "
                f"({paid_txt}), chênh lệch {excess_txt}. Cần đối soát tài chính trước khi duyệt."
            )
        elif has_unknown:
            unk_txt = _fmt_vnd(unknown_amt) or f"{unknown_amt} ₫"
            summary = (
                f"Có giao dịch hoàn tiền giá trị {unk_txt} đang ở trạng thái chưa xác định kết quả "
                "từ cổng thanh toán. Chưa kết luận gian lận; cần kiểm tra đối soát."
            )
        else:
            summary = (
                "Phát hiện chênh lệch trong hạch toán hoàn tiền của giao dịch. "
                "Cần kiểm tra đối chiếu trước khi thực hiện bước tiếp theo."
            )
        return IncidentClassification(
            category="REFUND",
            category_label_vi=CATEGORY_LABELS_VI["REFUND"],
            reason_code=reason_code,
            title_vi=title,
            summary_vi=summary,
            groupable=False,
            evidence_view_type="REFUND",
        )

    # --- D05: Inventory Inconsistency ---
    if code == "D05" or atype == "INVENTORY_INCONSISTENCY":
        on_hand = _first_ev(refs, "on_hand_qty")
        reserved = _first_ev(refs, "reserved_qty")
        variant_id = str(entities.get("variant_id") or _first_ev(refs, "variant_id") or "")
        sku = str(entities.get("sku") or "")
        prod_label = f"SKU {sku}" if sku else (f"sản phẩm {variant_id}" if variant_id else "kho")
        if isinstance(on_hand, int) and on_hand < 0:
            reason_code = "INVENTORY_NEGATIVE_STOCK"
            title = "Số lượng tồn kho thực tế bị âm"
            summary = f"Tồn kho thực tế của {prod_label} đang là {on_hand} (nhỏ hơn 0)."
        elif isinstance(reserved, int) and reserved < 0:
            reason_code = "INVENTORY_NEGATIVE_RESERVED"
            title = "Số lượng giữ hàng không hợp lệ (âm)"
            summary = f"Số lượng đang giữ cho đơn hàng của {prod_label} là {reserved} (âm)."
        elif isinstance(on_hand, int) and isinstance(reserved, int) and reserved > on_hand:
            reason_code = "INVENTORY_RESERVED_EXCEEDS_ON_HAND"
            title = "Số lượng giữ hàng vượt quá tồn kho hiện có"
            summary = (
                f"{prod_label} đang giữ {reserved} sản phẩm nhưng tồn kho thực tế chỉ có "
                f"{on_hand} sản phẩm."
            )
        else:
            reason_code = "INVENTORY_EVENT_INCONSISTENCY"
            title = "Hệ thống bán hàng báo sai lệch tồn kho"
            summary = f"Ghi nhận cảnh báo sai lệch tồn kho liên quan đến {prod_label}."
        return IncidentClassification(
            category="INVENTORY",
            category_label_vi=CATEGORY_LABELS_VI["INVENTORY"],
            reason_code=reason_code,
            title_vi=title,
            summary_vi=summary,
            groupable=False,
            evidence_view_type="INVENTORY",
        )

    # --- D06: Missing / Delayed Event Delivery ---
    if code == "D06" or atype == "MISSING_EVENT_DELIVERY":
        ev_type = str(entities.get("event_type") or _first_ev(refs, "event_type") or "").upper()
        age_txt = _fmt_duration(_first_ev(refs, "age_seconds"))
        mapping: dict[str, tuple[str, str, str]] = {
            "ORDER_CREATED": (
                "MISSING_EVENT_ORDER_CREATED",
                "Thông tin tạo đơn hàng chưa được đồng bộ kịp thời",
                "sự kiện tạo đơn hàng",
            ),
            "ORDER_UPDATED": (
                "MISSING_EVENT_ORDER_UPDATED",
                "Thông tin cập nhật đơn hàng chưa được đồng bộ kịp thời",
                "sự kiện cập nhật đơn hàng",
            ),
            "PAYMENT_INITIATED": (
                "MISSING_EVENT_PAYMENT_INITIATED",
                "Thông tin khởi tạo thanh toán chưa được đồng bộ kịp thời",
                "sự kiện khởi tạo thanh toán",
            ),
            "INVENTORY_UPDATED": (
                "MISSING_EVENT_INVENTORY_UPDATED",
                "Thông tin cập nhật tồn kho chưa được đồng bộ kịp thời",
                "sự kiện cập nhật tồn kho",
            ),
        }
        reason_code, title, ev_vi = mapping.get(
            ev_type,
            (
                "MISSING_EVENT_DELIVERY_GENERIC",
                "Thông tin vận hành chưa được đồng bộ kịp thời",
                "sự kiện nghiệp vụ",
            ),
        )
        age_part = f" sau {age_txt}" if age_txt else ""
        return IncidentClassification(
            category="SYNC",
            category_label_vi=CATEGORY_LABELS_VI["SYNC"],
            reason_code=reason_code,
            title_vi=title,
            summary_vi=(
                f"Hệ thống chưa nhận được {ev_vi} từ cửa hàng qua kênh đẩy tự động{age_part}. "
                "Bộ giám sát đã đối chiếu và thu hồi qua kênh đồng bộ dự phòng."
            ),
            groupable=True,
            evidence_view_type="OPERATIONAL",
        )

    # --- D07: Financial Evidence Conflict / Provider Unknown ---
    if code == "D07" or atype in (
        "FINANCIAL_EVIDENCE_CONFLICT",
        "PAYMENT_PROVIDER_OUTCOME_UNKNOWN",
    ):
        if atype == "PAYMENT_PROVIDER_OUTCOME_UNKNOWN":
            return IncidentClassification(
                category="PAYMENT",
                category_label_vi=CATEGORY_LABELS_VI["PAYMENT"],
                reason_code="PAYMENT_PROVIDER_OUTCOME_UNKNOWN",
                title_vi="Chưa xác định kết quả giao dịch từ cổng thanh toán",
                summary_vi=(
                    f"Giao dịch {affected_payment_id or 'thanh toán'} đang ở trạng thái chưa rõ "
                    "kết quả từ cổng thanh toán. Đây không phải kết luận gian lận; cần kiểm tra "
                    "đối soát."
                ),
                groupable=False,
                evidence_view_type="PAYMENT",
            )
        if affected_payment_id:
            return IncidentClassification(
                category="PAYMENT",
                category_label_vi=CATEGORY_LABELS_VI["PAYMENT"],
                reason_code="PAYMENT_RECONCILIATION_CONFLICT",
                title_vi="Mâu thuẫn đối soát dữ liệu giao dịch thanh toán",
                summary_vi=(
                    f"Giao dịch {affected_payment_id} được đánh dấu cần đối soát bằng chứng tài "
                    "chính trước khi cập nhật trạng thái đơn hàng."
                ),
                groupable=False,
                evidence_view_type="PAYMENT",
            )
        return IncidentClassification(
            category="PAYMENT",
            category_label_vi=CATEGORY_LABELS_VI["PAYMENT"],
            reason_code="ORDER_RECONCILIATION_CONFLICT",
            title_vi="Đơn hàng yêu cầu đối soát bằng chứng tài chính",
            summary_vi=(
                f"Đơn hàng {affected_order_id or 'liên quan'} có dấu hiệu mâu thuẫn dữ liệu thanh "
                "toán và cần đối soát thủ công."
            ),
            groupable=False,
            evidence_view_type="PAYMENT",
        )

    # --- CLAIM_VERIF: Customer Payment Receipt Claim ---
    if code == "CLAIM_VERIF" or atype == "SUSPICIOUS_PAYMENT_RECEIPT_CLAIM":
        verdict = str(entities.get("claim_verdict") or _first_ev(refs, "verdict") or "").upper()
        ocr_status = str(entities.get("ocr_extraction_status") or "").upper()
        if ocr_status in (
            "UNREADABLE_IMAGE",
            "OCR_ENGINE_UNAVAILABLE",
            "UNREADABLE_OR_OCR_UNAVAILABLE",
        ):
            return IncidentClassification(
                category="RECEIPT",
                category_label_vi=CATEGORY_LABELS_VI["RECEIPT"],
                reason_code="RECEIPT_IMAGE_UNREADABLE",
                title_vi="Không thể đọc rõ thông tin trên ảnh biên lai",
                summary_vi=(
                    "Hệ thống chưa đọc được đầy đủ thông tin trên ảnh biên lai khách hàng gửi lên. "
                    "Chưa đủ cơ sở kết luận đúng hay sai; cần nhân viên kiểm tra trực tiếp."
                ),
                groupable=False,
                evidence_view_type="RECEIPT",
            )
        if verdict == "CLAIM_CONTRADICTED":
            return IncidentClassification(
                category="RECEIPT",
                category_label_vi=CATEGORY_LABELS_VI["RECEIPT"],
                reason_code="RECEIPT_CLAIM_CONTRADICTED",
                title_vi="Thông tin trên biên lai mâu thuẫn với dữ liệu giao dịch",
                summary_vi=(
                    "Đối chiếu dữ liệu đọc từ biên lai với giao dịch thực tế tại hệ thống cho thấy "
                    "có điểm không khớp. Đây là mâu thuẫn bằng chứng (chưa tự động kết luận gian "
                    "lận), cần nhân viên rà soát."
                ),
                groupable=False,
                evidence_view_type="RECEIPT",
            )
        return IncidentClassification(
            category="RECEIPT",
            category_label_vi=CATEGORY_LABELS_VI["RECEIPT"],
            reason_code="RECEIPT_CLAIM_UNVERIFIABLE",
            title_vi="Chưa đủ bằng chứng để xác thực biên lai khách hàng",
            summary_vi=(
                "Chưa tìm thấy giao dịch đối chiếu khớp hoàn toàn với biên lai khách hàng gửi. "
                "Cần kiểm tra bổ sung thông tin thanh toán."
            ),
            groupable=False,
            evidence_view_type="RECEIPT",
        )

    # --- D08: Operational Backlog Threshold Breach ---
    if code == "D08" or atype == "OPERATIONAL_DEGRADATION":
        outbox = _first_ev(refs, "outbox_lag_count")
        unsynced = _first_ev(refs, "unsynced_payments")
        has_outbox = isinstance(outbox, (int, float)) and outbox >= 10
        has_unsynced = isinstance(unsynced, (int, float)) and unsynced >= 5
        if has_outbox and has_unsynced:
            return IncidentClassification(
                category="OPERATIONS",
                category_label_vi=CATEGORY_LABELS_VI["OPERATIONS"],
                reason_code="MULTI_OPERATIONAL_BACKLOG_BREACH",
                title_vi="Nhiều chỉ số tồn đọng vận hành cùng vượt ngưỡng",
                summary_vi=(
                    f"Hàng đợi đồng bộ đang tồn {int(outbox)} thông tin và có {int(unsynced)} "
                    "giao dịch thanh toán chưa đồng bộ, cả hai đều vượt ngưỡng cảnh báo."
                ),
                groupable=True,
                evidence_view_type="OPERATIONAL",
            )
        if has_unsynced:
            return IncidentClassification(
                category="OPERATIONS",
                category_label_vi=CATEGORY_LABELS_VI["OPERATIONS"],
                reason_code="UNSYNCED_PAYMENTS_BACKLOG_BREACH",
                title_vi="Số giao dịch chờ đồng bộ vượt ngưỡng cho phép",
                summary_vi=(
                    f"Hiện có {int(unsynced)} giao dịch thanh toán chưa được đồng bộ sang đơn "
                    "hàng, vượt ngưỡng vận hành bình thường."
                ),
                groupable=True,
                evidence_view_type="OPERATIONAL",
            )
        outbox_txt = (
            f"{int(outbox)} thông tin" if isinstance(outbox, (int, float)) else "vượt ngưỡng"
        )
        return IncidentClassification(
            category="OPERATIONS",
            category_label_vi=CATEGORY_LABELS_VI["OPERATIONS"],
            reason_code="OUTBOX_LAG_THRESHOLD_BREACH",
            title_vi="Hàng đợi đồng bộ vượt ngưỡng cho phép",
            summary_vi=(
                f"Hàng đợi đồng bộ dữ liệu của cửa hàng đang tồn đọng {outbox_txt}, "
                "có thể làm chậm quá trình cập nhật trạng thái đơn hàng."
            ),
            groupable=True,
            evidence_view_type="OPERATIONAL",
        )

    # --- OPEN_STAT: Layer-2 Adaptive Statistical Deviation ---
    if code == "OPEN_STAT" or atype == "UNKNOWN_OPERATIONAL_ANOMALY":
        dev_metrics = entities.get("deviating_metrics")
        metrics_list = dev_metrics if isinstance(dev_metrics, list) else []
        if len(metrics_list) > 1:
            return IncidentClassification(
                category="OPERATIONS",
                category_label_vi=CATEGORY_LABELS_VI["OPERATIONS"],
                reason_code="OPEN_STAT_MULTI_METRIC_DEVIATION",
                title_vi="Nhiều chỉ số vận hành biến động bất thường cùng lúc",
                summary_vi=(
                    "Phát hiện nhiều chỉ số vận hành lệch mạnh so với mức nền bình thường của cửa "
                    "hàng. Chưa xác định được nguyên nhân gốc."
                ),
                groupable=True,
                evidence_view_type="OPERATIONAL",
            )
        first_m = str(metrics_list[0]).lower() if metrics_list else ""
        if first_m == "p95_latency_ms":
            return IncidentClassification(
                category="OPERATIONS",
                category_label_vi=CATEGORY_LABELS_VI["OPERATIONS"],
                reason_code="OPEN_STAT_LATENCY_SPIKE",
                title_vi="Tốc độ phản hồi chậm bất thường so với mức nền",
                summary_vi=(
                    "Độ trễ phản hồi (p95) tăng đột biến so với mức nền quan sát trước đó. "
                    "Chưa xác định được nguyên nhân gốc."
                ),
                groupable=True,
                evidence_view_type="OPERATIONAL",
            )
        if first_m == "error_rate":
            return IncidentClassification(
                category="OPERATIONS",
                category_label_vi=CATEGORY_LABELS_VI["OPERATIONS"],
                reason_code="OPEN_STAT_ERROR_RATE_SPIKE",
                title_vi="Tỷ lệ lỗi hệ thống tăng bất thường so với mức nền",
                summary_vi=(
                    "Tỷ lệ yêu cầu lỗi của hệ thống bán hàng tăng cao bất thường so với mức nền. "
                    "Chưa xác định được nguyên nhân gốc."
                ),
                groupable=True,
                evidence_view_type="OPERATIONAL",
            )
        if first_m == "outbox_lag":
            return IncidentClassification(
                category="OPERATIONS",
                category_label_vi=CATEGORY_LABELS_VI["OPERATIONS"],
                reason_code="OPEN_STAT_OUTBOX_LAG_SPIKE",
                title_vi="Hàng đợi đồng bộ tăng đột biến so với mức nền",
                summary_vi=(
                    "Số lượng bản ghi chờ đồng bộ tăng mạnh bất thường so với mức nền đã học. "
                    "Chưa xác định được nguyên nhân gốc."
                ),
                groupable=True,
                evidence_view_type="OPERATIONAL",
            )

    # --- OPEN_MV: Layer-3 Multivariate Novelty ---
    if code == "OPEN_MV" or atype == "UNKNOWN_BUSINESS_ANOMALY":
        triggers = entities.get("triggers")
        trig_joined = " ".join(str(t) for t in triggers) if isinstance(triggers, list) else ""
        if "traffic_vs_degradation" in trig_joined:
            return IncidentClassification(
                category="OPERATIONS",
                category_label_vi=CATEGORY_LABELS_VI["OPERATIONS"],
                reason_code="OPEN_MV_TRAFFIC_DEGRADATION_DIVERGENCE",
                title_vi="Lưu lượng tăng mạnh đồng thời hệ thống phản hồi suy giảm",
                summary_vi=(
                    "Phát hiện lưu lượng truy cập tăng cao trong khi độ trễ hoặc tỷ lệ lỗi cũng "
                    "tăng bất thường. Chưa có bằng chứng khẳng định nguyên nhân gốc."
                ),
                groupable=True,
                evidence_view_type="OPERATIONAL",
            )
        if "refund_spike_flat_orders" in trig_joined:
            return IncidentClassification(
                category="REFUND",
                category_label_vi=CATEGORY_LABELS_VI["REFUND"],
                reason_code="OPEN_MV_REFUND_SPIKE_FLAT_ORDERS",
                title_vi="Yêu cầu hoàn tiền tăng đột biến trong khi đơn hàng không tăng",
                summary_vi=(
                    "Số lượng hoàn tiền tăng mạnh bất thường so với mức nền trong khi lưu lượng "
                    "đơn hàng giữ nguyên. Chưa xác định nguyên nhân gốc; cần rà soát."
                ),
                groupable=False,
                evidence_view_type="OPERATIONAL",
            )
        return IncidentClassification(
            category="OPERATIONS",
            category_label_vi=CATEGORY_LABELS_VI["OPERATIONS"],
            reason_code="OPEN_MV_NOVEL_DIVERGENCE",
            title_vi="Phát hiện biến động đa tín hiệu chưa từng gặp",
            summary_vi=(
                "Nhiều chỉ số kinh doanh và vận hành biến động lệch pha so với mức nền bình "
                "thường. Chưa xác định được nguyên nhân."
            ),
            groupable=False,
            evidence_view_type="OPERATIONAL",
        )

    # --- Honest Open-World Fallback (never forces unknown anomalies into fixed buckets) ---
    target_hint = (
        affected_order_id or affected_payment_id or str(entities.get("service_name") or "")
    )
    target_txt = f" tại {target_hint}" if target_hint else ""
    return IncidentClassification(
        category="UNKNOWN",
        category_label_vi=CATEGORY_LABELS_VI["UNKNOWN"],
        reason_code="UNKNOWN_ANOMALY",
        title_vi=f"Phát hiện bất thường chưa phân loại{target_txt}",
        summary_vi=(
            f"Hệ thống ghi nhận dấu hiệu bất thường{target_txt} nhưng chưa thuộc danh mục lỗi "
            "đã biết và chưa xác định được nguyên nhân."
        ),
        groupable=False,
        evidence_view_type="GENERIC",
    )
