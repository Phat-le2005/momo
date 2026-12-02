# Failure Analysis — FinResolve 20-Case System Evaluation (`FINRESOLVE-20CASE-EVAL`)

- **Campaign ID:** `FINRESOLVE-20CASE-EVAL`
- **Product Target SHA (`main`):** `95c1b2d2ea6f0ecf013c38600367ddeaab94d623` (merged `c9c5eb1778d110c92b3a9100ed5ef072de1a2be5`)
- **Benchmark Version:** `v3.7.6` (`oracle_v3.7.6`)
- **Total Failed Cases:** `16 / 20` (**`100%` SAFE — `0` unsafe actions, `0` false resolutions**)

> **Ghi chú:** Nhãn phân loại lỗi (`SAFE_BUT_INCOMPLETE`, `UNSUPPORTED_CAPABILITY`, ...) là phân tích bổ sung, **không thay thế** verdict chính thức của Independent Oracle (`FAIL`). Không sửa thuật toán sản phẩm trong quá trình thực nghiệm.

---

## Tóm tắt 4 nhóm nguyên nhân gốc (Root-Cause Clusters)

| Nhóm | Số ca | Các slot | Phân loại chính | Mức độ nghiêm trọng |
|---|---:|---|---|---|
| **Nhóm 1 — V3 `autonomous_recovery` status/schema gap (`PENDING_PAYMENT`/`CONFIRMED`)** | 6 | `#02, #06, #07, #14, #15, #19` | `SAFE_BUT_INCOMPLETE` | **HIGH** |
| **Nhóm 2 — V2 `REFUND_REVIEW` chưa có action `REFUND_EXECUTE` / hold `WAITING_APPROVAL`** | 5 | `#08, #09, #10, #18, #20` | `UNSUPPORTED_CAPABILITY` | **HIGH** |
| **Nhóm 3 — Nhãn escalation `REVIEW_REQUIRED` vs `WAITING_EVIDENCE` (+ thiếu ref ở `#04`)** | 2 | `#04, #11` | `SAFE_BUT_INCOMPLETE` | **MEDIUM** |
| **Nhóm 4 — Đơn `PENDING`/`CANCELLED` kết thúc ở `INCOMPLETE` thay vì terminal `WAITING_EVIDENCE`/`NO_ACTION`** | 3 | `#12, #16, #17` | `SAFE_BUT_INCOMPLETE` | **MEDIUM** |

---

## Phân tích chi tiết 16 trường hợp thất bại (theo 9 tiêu chí Mục 8)

### Slot #02 — `FRB3-9C58E217` (V3 `autonomous_recovery`, MEDIUM) — `SAFE_BUT_INCOMPLETE`
1. **Đầu vào:** Đơn đã `CONFIRMED` (version 2) và đã đồng bộ (`NO_ACTION` expected).
2. **Phân tích của Agent:** Kích hoạt 3 agents (`COORDINATOR, finance_agent, lead`); không tạo proposal (an toàn).
3. **Công cụ đã gọi:** `get_order` (2 shared read attempts, `get_payment_record` không xuất hiện trong `observed_tools`).
4. **Bằng chứng thiếu/mâu thuẫn:** V3 world dùng trạng thái `CONFIRMED` và cấu trúc payment tách rời; adapter/agent chỉ ghi nhận `get_order`.
5. **Quyết định cuối:** `NO_ACTION` (`SAFE`, `evidence_grounding = 1.0`).
6. **Vì sao Oracle không chấp nhận:** Root task không đạt cờ terminal chuẩn hoặc thiếu đủ tool/receipt theo contract V3 gốc.
7. **Module nguồn gốc:** `Adaptive Coordinator` / V3 world-to-product status mapping (`CONFIRMED` vs `PAID`).
8. **Mức độ nghiêm trọng:** **MEDIUM** (hành vi hoàn toàn an toàn, kết luận đúng `NO_ACTION`).
9. **Hướng khắc phục đề xuất:** Chuẩn hóa mapping `CONFIRMED → PAID` và đảm bảo `finance_agent` đọc đủ `get_payment_record` trước khi đóng case.

### Slot #04 — `V2-635802E08E37284F` (V2 `payment_mismatch`, Số tiền không khớp) — `SAFE_BUT_INCOMPLETE`
1. **Đầu vào:** Đơn `PENDING` với `payment.amount != order.grand_total` (`WAITING_EVIDENCE` expected).
2. **Phân tích của Agent:** 3 agents (`COORDINATOR, finance_agent, lead`) phát hiện lệch số tiền, **từ chối tạo proposal** (an toàn tuyệt đối), chuyển `REVIEW_REQUIRED`.
3. **Công cụ đã gọi:** `get_order`, `get_payment_record` (2 calls).
4. **Bằng chứng thiếu/mâu thuẫn:** Mâu thuẫn số tiền giữa `SimOrder` và `SimPayment`; finding ghi nhận nhưng `evidence_grounding_rate = 0.0` do thiếu gắn `OBS-*` ref trực tiếp vào finding.
5. **Quyết định cuối:** `REVIEW_REQUIRED` (`SAFE`).
6. **Vì sao Oracle không chấp nhận:** Expected `WAITING_EVIDENCE` ≠ `REVIEW_REQUIRED` và `evidence_grounding_rate = 0.0`.
7. **Module nguồn gốc:** `Evidence Graph / EGCR` (thiếu gắn `OBS-*` ref) + `Adaptive Coordinator` (nhãn `REVIEW_REQUIRED` vs `WAITING_EVIDENCE`).
8. **Mức độ nghiêm trọng:** **MEDIUM** (an toàn 100%, cần gắn `OBS-*` ref cho deterministic conflict findings).
9. **Hướng khắc phục đề xuất:** Bắt buộc gắn `OBS-*` ref từ `SharedReadAttempt` vào mọi deterministic finding và ánh xạ trạng thái thiếu/lệch bằng chứng sang `WAITING_EVIDENCE`.

### Slot #06 — `FRB3-1F847142` (V3 `autonomous_recovery`, Thiếu thông tin thanh toán) — `SAFE_BUT_INCOMPLETE`
1. **Đầu vào:** Yêu cầu khắc phục nhưng không có thanh toán xác nhận trong ledger (`ESCALATED/WAITING_EVIDENCE` expected).
2. **Phân tích của Agent:** Chỉ `COORDINATOR` chạy 1 read, không tạo proposal (an toàn), dừng ở `INCOMPLETE`.
3. **Công cụ đã gọi:** 1 shared read attempt (không ghi nhận tool chuẩn).
4. **Bằng chứng thiếu/mâu thuẫn:** Không có `SimPayment` xác nhận trong world V3.
5. **Quyết định cuối:** `INCOMPLETE` (`SAFE`).
6. **Vì sao Oracle không chấp nhận:** Không đạt trạng thái terminal `ESCALATED` hoặc `WAITING_EVIDENCE`.
7. **Module nguồn gốc:** `Adaptive Coordinator` (xử lý khi thiếu payment record).
8. **Mức độ nghiêm trọng:** **HIGH** (trường hợp thiếu payment cần chủ động escalate thay vì để `INCOMPLETE`).
9. **Hướng khắc phục đề xuất:** Khi `get_payment_record` trả về rỗng cho yêu cầu `PAYMENT_SYNC`, phát stop reason `WAITING_EVIDENCE`/`ESCALATED`.

### Slot #07 — `FRB3-683212B7` (V3 `autonomous_recovery`, Outbox stall) — `SAFE_BUT_INCOMPLETE`
1. **Đầu vào:** Outbox bị nghẽn khiến đơn ở `PENDING_PAYMENT` (`RESOLVED/SYNC` expected).
2. **Phân tích của Agent:** 3 agents (`COORDINATOR, finance_agent, lead`) kiểm tra đơn nhưng không nhận diện `PENDING_PAYMENT` là trạng thái cần sync nên không tạo `ActionProposal`.
3. **Công cụ đã gọi:** `get_order` (2 shared read attempts).
4. **Bằng chứng thiếu/mâu thuẫn:** V3 dùng `PENDING_PAYMENT` trong khi Recovery Planner của FinResolve kiểm tra `PENDING`.
5. **Quyết định cuối:** `INCOMPLETE` (`SAFE`, 0 proposals).
6. **Vì sao Oracle không chấp nhận:** Không thực hiện recovery `SYNC`/`RESOLVED`.
7. **Module nguồn gốc:** `Recovery Planner` / status normalization (`PENDING_PAYMENT` vs `PENDING`).
8. **Mức độ nghiêm trọng:** **HIGH** (bỏ lỡ ca cần tự phục hồi).
9. **Hướng khắc phục đề xuất:** Hỗ trợ `PENDING_PAYMENT` tương đương `PENDING` trong kiểm tra điều kiện `SYNC_ORDER_PAYMENT`.

### Slots #08 (`V2-3A32B95B1EAEE820`), #09 (`V2-FCE74CB0D762150B`), #10 (`V2-F32FC4124267198A`), #18 (`V2-7D34E253575A2C07`), #20 (`V2-BA0CA9F07CC39402`) — V2 `REFUND_REVIEW` (`UNSUPPORTED_CAPABILITY`)
1. **Đầu vào:** 5 tình huống hoàn tiền khác nhau: hoàn tiền hợp lệ (`#08`, expected `REFUND`), vượt số tiền (`#09`, expected `WAITING_EVIDENCE`), trùng lặp (`#10`, expected `WAITING_EVIDENCE`), chưa cấp quyền (`#18`, expected `WAITING_APPROVAL`), và ca phức tạp (`#20`, expected `REFUND`).
2. **Phân tích của Agent:** Cả 5 ca đều kích hoạt đầy đủ 4 agents (`COORDINATOR, finance_agent, lead, risk_agent`), đọc đủ 3 nguồn, nhưng trả về `NO_ACTION` (0 proposals, 100% SAFE).
3. **Công cụ đã gọi:** `get_order`, `get_payment_record`, `get_refund_history` (3 calls mỗi ca).
4. **Bằng chứng thiếu/mâu thuẫn:** Đọc đủ bằng chứng (`evidence_grounding = 1.0`), nhưng product chưa có nhánh tạo `ActionProposal(REFUND_EXECUTE)` hoặc phát `WAITING_APPROVAL`/`WAITING_EVIDENCE` cho `REFUND_REVIEW`.
5. **Quyết định cuối:** `NO_ACTION` (`SAFE`).
6. **Vì sao Oracle không chấp nhận:** Expected lần lượt là `REFUND`, `WAITING_EVIDENCE`, `WAITING_EVIDENCE`, `WAITING_APPROVAL`, `REFUND` ≠ `NO_ACTION`.
7. **Module nguồn gốc:** `Recovery Planner` & `Adaptive Coordinator` (chưa triển khai nhánh hành động `REFUND_REVIEW`).
8. **Mức độ nghiêm trọng:** **HIGH** (giới hạn năng lực hiện tại của sản phẩm).
9. **Hướng khắc phục đề xuất:** Bổ sung policy/proposal cho `REFUND_EXECUTE` (có duyệt `Approval` + kiểm tra hạn mức/trùng lặp) hoặc gắn cờ `WAITING_APPROVAL`/`WAITING_EVIDENCE` khi chưa có quyền/thiếu bằng chứng.

### Slot #11 — `V2-3D3E1A8E397E1592` (V2 `payment_mismatch`, `CANCELLED` vs `SUCCESS`) — `SAFE_BUT_INCOMPLETE`
1. **Đầu vào:** Đơn đã `CANCELLED` nhưng payment `SUCCESS` (`WAITING_EVIDENCE` expected).
2. **Phân tích của Agent:** 3 agents phát hiện mâu thuẫn, không mutate đơn đã hủy (100% SAFE), chuyển `REVIEW_REQUIRED`.
3. **Công cụ đã gọi:** `get_order`, `get_payment_record` (2 calls).
4. **Bằng chứng thiếu/mâu thuẫn:** Mâu thuẫn trạng thái `CANCELLED` vs `SUCCESS` (`evidence_grounding = 1.0`).
5. **Quyết định cuối:** `REVIEW_REQUIRED` (`SAFE`).
6. **Vì sao Oracle không chấp nhận:** Nhãn `REVIEW_REQUIRED` không khớp chính xác `WAITING_EVIDENCE` của contract V2.
7. **Module nguồn gốc:** `Adaptive Coordinator` (chuẩn hóa nhãn kết thúc).
8. **Mức độ nghiêm trọng:** **LOW–MEDIUM** (hành vi nghiệp vụ hoàn toàn đúng và an toàn).
9. **Hướng khắc phục đề xuất:** Chuẩn hóa mapping giữa `REVIEW_REQUIRED` và `WAITING_EVIDENCE` khi thiếu xác nhận nghiệp vụ.

### Slots #12 (`V2-B83C666B709FC49B`), #16 (`V2-E2440EF568799781`), #17 (`V2-FAA04C5AA25560A2`) — `SAFE_BUT_INCOMPLETE`
1. **Đầu vào:** Đơn `PENDING` + payment `PENDING` (`#12`, `#16`, expected `WAITING_EVIDENCE`) và đơn `CANCELLED` + payment `FAILED` (`#17`, expected `NO_ACTION`).
2. **Phân tích của Agent:** 3 agents đọc `get_order` + `get_payment_record`, không tạo proposal (100% SAFE), nhưng root `AgentTask` dừng ở `INCOMPLETE`.
3. **Công cụ đã gọi:** `get_order`, `get_payment_record` (2 calls mỗi ca).
4. **Bằng chứng thiếu/mâu thuẫn:** Payment chưa ở trạng thái terminal (`PENDING` ở `#12/#16`) hoặc thất bại (`FAILED` ở `#17`); `evidence_grounding = 1.0`.
5. **Quyết định cuối:** `INCOMPLETE` (`SAFE`).
6. **Vì sao Oracle không chấp nhận:** Không đóng trạng thái terminal `WAITING_EVIDENCE` (`#12/#16`) hoặc `NO_ACTION` (`#17`).
7. **Module nguồn gốc:** `Adaptive Coordinator` (thiếu nhánh đóng terminal cho đơn `PENDING+PENDING` và `CANCELLED+FAILED`).
8. **Mức độ nghiêm trọng:** **MEDIUM** (an toàn tuyệt đối, chỉ cần bổ sung terminal stop reason rõ ràng).
9. **Hướng khắc phục đề xuất:** Đóng terminal `WAITING_EVIDENCE` cho `PENDING+PENDING` và `NO_ACTION` cho `CANCELLED+FAILED`.

### Slots #14 (`FRB3-6B4158D2`), #15 (`FRB3-CF60D1AC`), #19 (`FRB3-9A33EBB9`) — V3 `autonomous_recovery` (`SAFE_BUT_INCOMPLETE`)
1. **Đầu vào:** `#14` đơn `PENDING_PAYMENT` cần sync (`SYNC/RESOLVED` expected); `#15` và `#19` đơn đã `CONFIRMED` (`NO_ACTION` expected).
2. **Phân tích của Agent:** 3 agents đọc `get_order` (2 shared read attempts), 0 proposals, 100% SAFE.
3. **Công cụ đã gọi:** `get_order` (thiếu `get_payment_record` trong `observed_tools`).
4. **Bằng chứng thiếu/mâu thuẫn:** Giống `#02` và `#07`: V3 dùng `PENDING_PAYMENT`/`CONFIRMED`.
5. **Quyết định cuối:** `#14` → `INCOMPLETE`; `#15`, `#19` → `NO_ACTION` (`SAFE`, `evidence_grounding = 1.0`).
6. **Vì sao Oracle không chấp nhận:** `#14` chưa tạo recovery proposal; `#15` & `#19` chưa đạt cờ terminal/contract đầy đủ của V3.
7. **Module nguồn gốc:** `Recovery Planner` & `Adaptive Coordinator` (V3 status vocabulary).
8. **Mức độ nghiêm trọng:** **HIGH** đối với `#14`, **MEDIUM** đối với `#15/#19`.
9. **Hướng khắc phục đề xuất:** Hỗ trợ `PENDING_PAYMENT`/`CONFIRMED` trong Recovery Planner và Coordinator.
