# Business Incident Taxonomy (Prompt 15.4)

This taxonomy is derived **strictly from real detector conditions** in:
- `FinResolve/backend/app/monitoring/detectors.py` (`D01..D08`)
- `FinResolve/backend/app/monitoring/service.py` (`CLAIM_VERIF`)
- `FinResolve/backend/app/observability/open_world_detector.py` (`OPEN_STAT`, `OPEN_MV`)

No reason code is invented for conditions not supported by actual backend detectors. Unclassified anomalies remain honestly categorized as `UNKNOWN_ANOMALY` so Open-World Detection is never reduced to a closed list.

| Detector | Reason Code | Category | Vietnamese Business Title | Real Trigger Condition in Code | Safe to Group? |
|---|---|---|---|---|---|
| `D01` | `PAYMENT_SUCCESS_ORDER_PENDING` | `PAYMENT` | Đã nhận tiền nhưng đơn hàng chưa được xác nhận | `payment.status == SUCCEEDED`, `is_synced_to_order == False`, `order.status == PENDING_PAYMENT`, `age_s >= grace_seconds` | **NO** (independent order) |
| `D02` | `LATE_PAYMENT_ON_CANCELLED_ORDER` | `PAYMENT` | Đã nhận thanh toán cho đơn hàng đã bị hủy | `payment.status == SUCCEEDED` and `order.status == CANCELLED` | **NO** (independent order) |
| `D03` | `ORDER_STALLED_CONFIRMED` | `ORDER` | Đơn hàng đã xác nhận nhưng chậm xử lý | `order.status == CONFIRMED` and `stalled_seconds >= stall_seconds` | **NO** |
| `D03` | `ORDER_STALLED_PROCESSING` | `ORDER` | Đơn hàng đang xử lý quá thời gian cho phép | `order.status == PROCESSING` and `stalled_seconds >= stall_seconds` | **NO** |
| `D04` | `REFUND_EXCEEDS_PAID_AMOUNT` | `REFUND` | Yêu cầu hoàn tiền vượt số tiền đã thanh toán | `committed_refund_vnd > payment_amount_vnd > 0` and `unknown == 0` | **NO** (financial dispute) |
| `D04` | `REFUND_UNKNOWN_OUTCOME_PENDING` | `REFUND` | Giao dịch hoàn tiền chưa rõ kết quả từ cổng thanh toán | `unknown_refund_amount_vnd > 0` and `committed <= payment_amount_vnd` | **NO** |
| `D04` | `REFUND_EXCESSIVE_AND_UNKNOWN` | `REFUND` | Tổng hoàn tiền vượt mức và có giao dịch chưa rõ kết quả | Both `committed > amount` and `unknown > 0` | **NO** |
| `D05` | `INVENTORY_NEGATIVE_STOCK` | `INVENTORY` | Số lượng tồn kho thực tế bị âm | `on_hand_qty < 0` | **NO** |
| `D05` | `INVENTORY_NEGATIVE_RESERVED` | `INVENTORY` | Số lượng giữ hàng không hợp lệ (âm) | `reserved_qty < 0` | **NO** |
| `D05` | `INVENTORY_RESERVED_EXCEEDS_ON_HAND` | `INVENTORY` | Số lượng giữ hàng vượt quá tồn kho hiện có | `reserved_qty > on_hand_qty` | **NO** |
| `D05` | `INVENTORY_EVENT_INCONSISTENCY` | `INVENTORY` | Hệ thống bán hàng báo sai lệch tồn kho | `event_type == INVENTORY_INCONSISTENCY_DETECTED` | **NO** |
| `D06` | `MISSING_EVENT_ORDER_CREATED` | `SYNC` | Thông tin tạo đơn hàng chưa được đồng bộ kịp thời | Push-expected `ORDER_CREATED` missing in inbox after grace | **YES** (same session/merchant/epoch/reason) |
| `D06` | `MISSING_EVENT_ORDER_UPDATED` | `SYNC` | Thông tin cập nhật đơn hàng chưa được đồng bộ kịp thời | Push-expected `ORDER_UPDATED` missing in inbox after grace | **YES** |
| `D06` | `MISSING_EVENT_PAYMENT_INITIATED` | `SYNC` | Thông tin khởi tạo thanh toán chưa được đồng bộ kịp thời | Push-expected `PAYMENT_INITIATED` missing in inbox after grace | **YES** |
| `D06` | `MISSING_EVENT_INVENTORY_UPDATED` | `SYNC` | Thông tin cập nhật tồn kho chưa được đồng bộ kịp thời | Push-expected `INVENTORY_UPDATED` missing in inbox after grace | **YES** |
| `D07` | `PAYMENT_PROVIDER_OUTCOME_UNKNOWN` | `PAYMENT` | Chưa xác định kết quả giao dịch từ cổng thanh toán | `payment.status == UNKNOWN` and `reconciliation_required == False` (NOT fraud) | **NO** |
| `D07` | `PAYMENT_RECONCILIATION_CONFLICT` | `PAYMENT` | Mâu thuẫn đối soát dữ liệu giao dịch thanh toán | `payment.reconciliation_required == True` | **NO** |
| `D07` | `ORDER_RECONCILIATION_CONFLICT` | `PAYMENT` | Đơn hàng yêu cầu đối soát bằng chứng tài chính | `order.reconciliation_status == RECONCILIATION_REQUIRED` | **NO** |
| `CLAIM_VERIF` | `RECEIPT_CLAIM_CONTRADICTED` | `RECEIPT` | Thông tin trên biên lai mâu thuẫn với dữ liệu giao dịch | `claim_verdict == CLAIM_CONTRADICTED` (evidence conflict, NOT confirmed fraud) | **NO** |
| `CLAIM_VERIF` | `RECEIPT_IMAGE_UNREADABLE` | `RECEIPT` | Không thể đọc rõ thông tin trên ảnh biên lai | `ocr_extraction_status` in `UNREADABLE_IMAGE` / `OCR_ENGINE_UNAVAILABLE` | **NO** |
| `CLAIM_VERIF` | `RECEIPT_CLAIM_UNVERIFIABLE` | `RECEIPT` | Chưa đủ bằng chứng để xác thực biên lai khách hàng | `claim_verdict` != `CLAIM_SUPPORTED` and not contradicted/unreadable | **NO** |
| `D08` | `OUTBOX_LAG_THRESHOLD_BREACH` | `OPERATIONS` | Hàng đợi đồng bộ vượt ngưỡng cho phép | `outbox_lag_count >= threshold` only | **YES** |
| `D08` | `UNSYNCED_PAYMENTS_BACKLOG_BREACH` | `OPERATIONS` | Số giao dịch chờ đồng bộ vượt ngưỡng cho phép | `unsynced_payments >= threshold` only | **YES** |
| `D08` | `MULTI_OPERATIONAL_BACKLOG_BREACH` | `OPERATIONS` | Nhiều chỉ số tồn đọng vận hành cùng vượt ngưỡng | Both `outbox_lag_count` and `unsynced_payments` breached | **YES** |
| `OPEN_STAT` | `OPEN_STAT_LATENCY_SPIKE` | `OPERATIONS` | Tốc độ phản hồi chậm bất thường so với mức nền | Robust Z-score breach on `p95_latency_ms` | **YES** |
| `OPEN_STAT` | `OPEN_STAT_ERROR_RATE_SPIKE` | `OPERATIONS` | Tỷ lệ lỗi hệ thống tăng bất thường so với mức nền | Robust Z-score breach on `error_rate` | **YES** |
| `OPEN_STAT` | `OPEN_STAT_OUTBOX_LAG_SPIKE` | `OPERATIONS` | Hàng đợi đồng bộ tăng đột biến so với mức nền | Robust Z-score breach on `outbox_lag` | **YES** |
| `OPEN_STAT` | `OPEN_STAT_MULTI_METRIC_DEVIATION` | `OPERATIONS` | Nhiều chỉ số vận hành biến động bất thường cùng lúc | Multiple statistical metrics breached simultaneously | **YES** |
| `OPEN_MV` | `OPEN_MV_TRAFFIC_DEGRADATION_DIVERGENCE` | `OPERATIONS` | Lưu lượng tăng mạnh đồng thời hệ thống phản hồi suy giảm | `traffic_vs_degradation` multivariate trigger | **YES** |
| `OPEN_MV` | `OPEN_MV_REFUND_SPIKE_FLAT_ORDERS` | `REFUND` | Yêu cầu hoàn tiền tăng đột biến trong khi đơn hàng không tăng | `refund_spike_flat_orders` multivariate trigger | **NO** |
| `OPEN_MV` | `OPEN_MV_NOVEL_DIVERGENCE` | `OPERATIONS` | Phát hiện biến động đa tín hiệu chưa từng gặp | Any other Layer-3 multivariate trigger (root cause unknown) | **NO** |
| `*` | `UNKNOWN_ANOMALY` | `UNKNOWN` | Phát hiện bất thường chưa phân loại | Any unrecognized detector or open-world pattern | **NO** |
