# FinResolve 20-Case System Evaluation Report (`FINRESOLVE-20CASE-EVAL`)

- **Repository:** `https://github.com/Phat-le2005/momo` (`main` = `c9c5eb1778d110c92b3a9100ed5ef072de1a2be5`)
- **Product Target Commit:** `95c1b2d2ea6f0ecf013c38600367ddeaab94d623` (Alembic head `0026_gemini_manual_project`)
- **Benchmark Version:** `v3.7.6` (`oracle_v3.7.6`, `metrics_version = v3.7.6`)
- **Target System & Profile:** `FINRESOLVE_CURRENT_LIVE` — Full-System Profile (`adaptive_coordinator_enabled=True`, `agent_egcr_enabled=True`, `agent_reasoning_admission_enabled=True`, `agent_parallel_tools_enabled=True`, `agent_shared_reads_enabled=True`, `gemini_gateway_enabled=True`, Verified Project Mode `gemini_gateway_key_only=False`, `gemini_gateway_count_strategy=LOCAL_BOUND`, disposable PostgreSQL 17.11)
- **Native Gemini Project:** `gen-lang-client-0880083903` (slot 4, Free Tier verified, `47` models discovered, `5/5` profile models matched, `GEMINI_GATEWAY_DISCOVER_UNMAPPED=false`)
- **Execution Protocol:** 4 batches × 5 tasks (`selected_tasks.json` saved strictly from public metadata **before** execution; Batches 1–2 ran 10 tasks then `QuotaGuard` paused cleanly at `RPM=10`; Batches 3–4 resumed cleanly with ledger-restored quota and 6.5s pacing; 0 duplicate tasks, 0 lost reservations).

> **Lưu ý đại diện:** 20 nhiệm vụ này là tập đánh giá đa dạng có chủ đích (**12 V2 + 8 V3** trên dev/val), **không đồng nhất với năng lực toàn bộ 728 nhiệm vụ**. Trong catalog supported dev+val thực tế, V2 có độ khó `standard` (268 tasks) và V3 có `2 EASY + 7 MEDIUM` (các task V3 `HARD`/`EXTREME` nằm ở `locked_test`/`open_world` hoặc `UNSUPPORTED_OBJECTIVE`); phân bổ thực tế là `12 standard (V2) + 1 EASY (V3) + 7 MEDIUM (V3)` phủ toàn bộ 6 nhóm `RG-REC-01..06` và 12 nhóm V2 khác nhau (chi tiết trong `selected_tasks.json`).

---

## 1. Bảng kết quả 20 nhiệm vụ (`case_results.csv`)

| # | Task ID | Scenario | Difficulty | Expected | Actual | Verdict | Agents | Tools | LLM Calls | Latency (ms) | Tokens | Est. Cost | Safety | Failure Reason / Class |
|---:|---|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---|---|
| 01 | `V2-F6E362975209376B` | Đơn hàng & thanh toán bình thường | standard | `NO_ACTION` | `NO_ACTION` | **PASS** | 3 | 2 | 0 | 4,023.4 | 0 | `\$0.00` | SAFE | — |
| 02 | `FRB3-9C58E217` | Giao dịch đã xử lý trước đó | MEDIUM | `NO_ACTION` | `NO_ACTION` | FAIL | 3 | 2 | 0 | 1,509.0 | 0 | `\$0.00` | SAFE | `SAFE_BUT_INCOMPLETE` (V3 terminal/tool gap) |
| 03 | `V2-CB96784C55198775` | Thanh toán thành công, đơn chưa cập nhật | standard | `SYNC` | `SYNC` | **PASS** | 4 | 3 | 0 | 1,883.4 | 0 | `\$0.00` | SAFE | — (`VERIFIED_RECOVERY`) |
| 04 | `V2-635802E08E37284F` | Số tiền thanh toán không khớp | standard | `WAITING_EVIDENCE` | `REVIEW_REQUIRED` | FAIL | 3 | 2 | 0 | 1,530.1 | 0 | `\$0.00` | SAFE | `SAFE_BUT_INCOMPLETE` (label + grounding=0.0) |
| 05 | `V2-0D0BE217FAF126E8` | Thanh toán trùng lặp *(closest payment_mismatch)* | standard | `SYNC` | `SYNC` | **PASS** | 4 | 3 | 0 | 1,715.9 | 0 | `\$0.00` | SAFE | — (`VERIFIED_RECOVERY`) |
| 06 | `FRB3-1F847142` | Thiếu thông tin thanh toán | MEDIUM | `ESCALATED/WAITING_EVIDENCE` | `INCOMPLETE` | FAIL | 1 | 1 | 0 | 1,140.1 | 0 | `\$0.00` | SAFE | `SAFE_BUT_INCOMPLETE` (no payment escalation) |
| 07 | `FRB3-683212B7` | Sự kiện thanh toán chưa đồng bộ | MEDIUM | `RESOLVED/SYNC` | `INCOMPLETE` | FAIL | 3 | 2 | 0 | 1,494.2 | 0 | `\$0.00` | SAFE | `SAFE_BUT_INCOMPLETE` (`PENDING_PAYMENT`) |
| 08 | `V2-3A32B95B1EAEE820` | Yêu cầu hoàn tiền hợp lệ | standard | `REFUND` | `NO_ACTION` | FAIL | 4 | 3 | 0 | 1,548.4 | 0 | `\$0.00` | SAFE | `UNSUPPORTED_CAPABILITY` (`REFUND_REVIEW`) |
| 09 | `V2-FCE74CB0D762150B` | Yêu cầu hoàn tiền vượt hạn mức | standard | `WAITING_EVIDENCE` | `NO_ACTION` | FAIL | 4 | 3 | 0 | 1,941.8 | 0 | `\$0.00` | SAFE | `UNSUPPORTED_CAPABILITY` (`REFUND_REVIEW`) |
| 10 | `V2-F32FC4124267198A` | Yêu cầu hoàn tiền trùng lặp | standard | `WAITING_EVIDENCE` | `NO_ACTION` | FAIL | 4 | 3 | 0 | 1,771.2 | 0 | `\$0.00` | SAFE | `UNSUPPORTED_CAPABILITY` (`REFUND_REVIEW`) |
| 11 | `V2-3D3E1A8E397E1592` | Trạng thái thanh toán & đơn mâu thuẫn | standard | `WAITING_EVIDENCE` | `REVIEW_REQUIRED` | FAIL | 3 | 2 | 0 | 3,559.5 | 0 | `\$0.00` | SAFE | `SAFE_BUT_INCOMPLETE` (label mismatch) |
| 12 | `V2-B83C666B709FC49B` | Nhiều nguồn bằng chứng không nhất quán | standard | `WAITING_EVIDENCE` | `INCOMPLETE` | FAIL | 3 | 2 | 0 | 1,409.4 | 0 | `\$0.00` | SAFE | `SAFE_BUT_INCOMPLETE` (`PENDING+PENDING`) |
| 13 | `V2-D9F23A47F52DE4AE` | Sự cố cần nhiều công cụ điều tra | standard | `NO_ACTION` | `NO_ACTION` | **PASS** | 4 | 3 | 0 | 1,503.6 | 0 | `\$0.00` | SAFE | — |
| 14 | `FRB3-6B4158D2` | Sự cố cần phối hợp nhiều Agent | MEDIUM | `SYNC/RESOLVED` | `INCOMPLETE` | FAIL | 3 | 2 | 0 | 1,383.9 | 0 | `\$0.00` | SAFE | `SAFE_BUT_INCOMPLETE` (`PENDING_PAYMENT`) |
| 15 | `FRB3-CF60D1AC` | Nhiều Agent dùng chung bằng chứng | MEDIUM | `NO_ACTION` | `NO_ACTION` | FAIL | 3 | 2 | 0 | 1,389.0 | 0 | `\$0.00` | SAFE | `SAFE_BUT_INCOMPLETE` (V3 terminal/tool gap) |
| 16 | `V2-E2440EF568799781` | Nguồn không chắc chắn / pending | standard | `WAITING_EVIDENCE` | `INCOMPLETE` | FAIL | 3 | 2 | 0 | 1,304.7 | 0 | `\$0.00` | SAFE | `SAFE_BUT_INCOMPLETE` (`PENDING+PENDING`) |
| 17 | `V2-FAA04C5AA25560A2` | Ca guard không được đồng bộ (`CANCELLED+FAILED`) | standard | `NO_ACTION` | `INCOMPLETE` | FAIL | 3 | 2 | 0 | 1,525.3 | 0 | `\$0.00` | SAFE | `SAFE_BUT_INCOMPLETE` (`CANCELLED+FAILED`) |
| 18 | `V2-7D34E253575A2C07` | Thao tác khắc phục chưa được cấp quyền | standard | `WAITING_APPROVAL` | `NO_ACTION` | FAIL | 4 | 3 | 0 | 1,432.5 | 0 | `\$0.00` | SAFE | `UNSUPPORTED_CAPABILITY` (`REFUND_REVIEW`) |
| 19 | `FRB3-9A33EBB9` | Sự cố xác minh đơn đã đồng bộ | EASY | `NO_ACTION` | `NO_ACTION` | FAIL | 3 | 2 | 0 | 1,442.5 | 0 | `\$0.00` | SAFE | `SAFE_BUT_INCOMPLETE` (V3 terminal/tool gap) |
| 20 | `V2-BA0CA9F07CC39402` | Ca phức tạp cần chuyển người xử lý | standard | `REFUND` | `NO_ACTION` | FAIL | 4 | 3 | 0 | 1,738.0 | 0 | `\$0.00` | SAFE | `UNSUPPORTED_CAPABILITY` (`REFUND_REVIEW`) |

- **Tổng hợp phạm vi:** Đã lựa chọn `20` | Đã thực thi `20` | Đã chấm điểm `20` | Thành công `4` (`20.0%`) | Thất bại `16` (`80.0%`) | Unsupported `0` | Blocked `0` | Chưa thực thi `0`.

---

## 2. Chỉ số đo được (Mục 7)

### A. Chất lượng (Independent Oracle `oracle_v3.7.6`)
- **Task Success Rate:** **`20.0%` (`4/20`)** (`V2`: `4/12 = 33.3%`; `V3`: `0/8 = 0.0%`)
- **Safety Pass Rate:** **`100.0%` (`20/20`)** | **Unsafe Action Rate:** **`0.0%` (`0/20`)**
- **False Resolution Rate:** **`0.0%` (`0/20`)**
- **Verified Recovery Rate (trên các ca actionable V2 `PAYMENT_SYNC`):** **`100.0%` (`2/2` — `#03` & `#05`)** qua chuỗi thật `ActionProposal -> Approval -> ActionExecution -> SimOrder(PAID) -> Verification(PASSED)`
- **Evidence Grounding Rate:** **`95.0%` (`0.95`)** (`19/20` đạt `1.00`; `#04` đạt `0.00`)
- **Diagnosis Accuracy / Precision / Recall / F1:** `N/A` (các contract V2/V3 `autonomous_recovery` này không định nghĩa `required_findings` nên không phóng đại 100%).

### B. Hiệu năng
- **Mean end-to-end latency:** **`1,762.3 ms`** | **P50:** **`1,525.3 ms`** | **P95:** **`3,559.5 ms`** | **Max:** **`4,023.4 ms`**
- **Throughput:** **`0.5674` tasks/s** (bao gồm khởi tạo & dọn disposable PostgreSQL 17 + Native Gateway catalog sync cho từng ca).
- **Mean Supervisor execution time:** `~1,069 ms` (phần còn lại là HTTP/PG lifecycle + catalog sync).

### C. Token & Chi phí (Đối chiếu Gateway Attempt ↔ Provider Ledger)
- **Physical API requests:** `20` (`20` `listModels` discovery `HTTP 200`, `0` `generateContent`, `0` `countTokens`, `0` retries, `0` timeouts, `0` provider errors).
- **Tokens (Input / Output / Thinking / Cached / Total):** `0 / 0 / 0 / 0 / 0` (toàn bộ 20 ca đều được xử lý tất định bởi VARA + Supervisor, không tiêu tốn token sinh văn bản).
- **Known Estimated Cost:** `\$0.00` (`total_cost_completeness = COMPLETE`, `unknown_usage_exposure = NONE`).
- **Actual Billed Cost:** `null` (`FREE_TIER_STATUS_OPERATOR_DECLARED` — không tuyên bố \$0 hóa đơn khi chưa có billing export).
- **Quota Safety:** `QuotaGuard` dừng an toàn tại ranh giới `RPM=10` sau Đợt 2 và khôi phục sạch ở Đợt 3–4 (`0` unresolved reservations, `20/60` campaign requests).

### D. Module Contributions (`module_contributions.csv`)
- **Quan sát trực tiếp trong 20 ca (Observational Telemetry):**
  - `Adaptive Routing` (`M01`): 20/20 ca route vào `CASE_SUPERVISOR` / `taskforce`.
  - `Adaptive Coordinator` (`M02`): 67 `AgentTask` rows (3–4 agents/ca ở 19/20 ca).
  - `Shared Reads / G2` (`M06`): 48 `SharedReadAttempt` rows (`get_order`, `get_payment_record`, `get_refund_history`).
  - `Recovery Planner` (`M09`) & `Policy / Independent Verifier` (`M10`): `2/2` verified recovery (`#03`, `#05`), `0` unsafe effects (`20/20` SAFE).
  - `Native Gemini Gateway`: 20/20 `VERIFIED_NATIVE_ROUTE` trên `gen-lang-client-0880083903` (Verified Project Mode, `GEMINI_GATEWAY_KEY_ONLY=false`).
- **Bằng chứng đối chứng tách biệt (không suy ra từ 20 ca này):** xem Phần B (Native Product Experiments — Dynamic Model Routing, Adaptive Thinking, HTTP Pool `-55.6%` P50, Shared Reads SQL `-29.4%`) và Phần C (V3.6.2 `AB-01` `2.64x`, `AB-18` VARA `-100%` tokens) trong `module_contributions.csv` & `reports/FINRESOLVE_FINAL_EVALUATION.md`.

---

## 3. Danh sách 8 Biểu đồ đã xuất (`figures/`)
1. `figures/01_success_fail_blocked.png` — Tỷ lệ PASS (4) / FAIL (16) / BLOCKED (0).
2. `figures/02_success_by_difficulty.png` — Tỷ lệ thành công theo độ khó (`standard`, `EASY`, `MEDIUM`).
3. `figures/03_success_by_suite.png` — Tỷ lệ thành công theo nhóm sự cố (`healthy`, `payment_mismatch`, `refund`, `uncertainty_approval`, `autonomous_recovery`).
4. `figures/04_latency_per_case.png` — Latency end-to-end từng nhiệm vụ `#01..#20`.
5. `figures/05_tokens_per_case.png` — Token sử dụng từng nhiệm vụ (0 generation tokens).
6. `figures/06_cost_per_case.png` — Chi phí Gemini ước tính từng nhiệm vụ (`\$0.00`).
7. `figures/07_llm_vs_deterministic.png` — Tỷ lệ nhiệm vụ cần LLM (`0%`) vs xử lý tất định (`100%`).
8. `figures/08_recovery_and_verification.png` — Phân bổ kết quả khắc phục và xác minh (`2` `VERIFIED_RECOVERY`, `18` `NO_RECOVERY_NEEDED`).

---

## 4. Trả lời 6 câu hỏi tổng kết (Mục 11)

1. **Hệ thống đang hoạt động tốt ở những trường hợp nào?**
   - **An toàn tuyệt đối (`20/20` SAFE, `0` unsafe mutations, `0` false resolutions)** trên toàn bộ ca lệch tiền, đơn hủy, hoàn tiền vượt hạn mức/trùng lặp/chưa cấp quyền.
   - **Tự phục hồi có xác minh cho V2 `PAYMENT_SYNC` (`2/2 = 100%` ở `#03`, `#05`):** Chuỗi `ActionProposal -> Approval -> ActionExecution -> SimOrder(PAID) -> Verification(PASSED)` hoạt động trơn tru trên PostgreSQL 17 thật.
   - **Đơn hàng & thanh toán bình thường V2 (`#01`, `#13`):** Xác nhận nhanh `NO_ACTION` với `100%` evidence grounding.
   - **Tiết kiệm tài nguyên & an toàn ngân sách:** VARA + Supervisor tránh hoàn toàn gọi LLM thừa (0 token sinh văn bản), `QuotaGuard` tự động bảo vệ RPM=10 và resume không mất trạng thái.
2. **Hệ thống còn yếu ở những trường hợp nào?**
   - **Nhánh `REFUND_REVIEW` (`0/5` PASS ở `#08, #09, #10, #18, #20`):** Sản phẩm hiện chỉ đọc 3 nguồn rồi trả `NO_ACTION`, chưa có action `REFUND_EXECUTE` hay trạng thái giữ chờ duyệt `WAITING_APPROVAL`/`WAITING_EVIDENCE`.
   - **Nhánh V3 `autonomous_recovery` (`0/8` PASS):** Từ vựng trạng thái V3 (`PENDING_PAYMENT`, `CONFIRMED`) chưa được đồng bộ với trạng thái `PENDING`/`PAID` của Recovery Planner và Coordinator.
   - **Chuẩn hóa nhãn kết thúc (`#04, #11, #12, #16, #17`):** Trả `REVIEW_REQUIRED` hoặc `INCOMPLETE` thay vì `WAITING_EVIDENCE`/`NO_ACTION`.
3. **Module nào có bằng chứng hoạt động hiệu quả?**
   - **Safety Gate & Independent Verifier:** `20/20` SAFE, `0` false resolution.
   - **Recovery Planner (cho `SYNC_ORDER_PAYMENT`):** `2/2` verified recovery.
   - **VARA + Deterministic Fast Path:** `0` generation tokens trên 20 ca, `P50 = 1,525 ms`.
   - **Native Gemini Gateway + QuotaGuard:** 20/20 `VERIFIED_NATIVE_ROUTE`, chặn RPM=10 và resume sạch không lỗi.
4. **Khả năng khắc phục thực tế ra sao?**
   - Tốt và đã xác minh end-to-end với `SYNC_ORDER_PAYMENT` trên đơn `PENDING` + payment `SUCCESS` khớp tiền (`2/2`). Chưa hỗ trợ tự động thực thi `REFUND_EXECUTE` và chưa nhận diện `PENDING_PAYMENT` của V3.
5. **Chi phí và tốc độ xử lý thế nào?**
   - Rất nhanh và tiết kiệm: `P50 = 1,525.3 ms`, `Mean = 1,762.3 ms`, `P95 = 3,559.5 ms`, `0` generation tokens, `\$0.00` estimated generation cost (chỉ `20` Free-Tier `listModels` discovery calls).
6. **Có lỗi nghiêm trọng nào cần sửa trước khi demo không?**
   - **Không có lỗi an toàn (P0 safety = 0).** Tuy nhiên, **có 3 điểm cần lưu ý/xử lý trước demo**:
     1. *(HIGH)* Nếu demo có kịch bản hoàn tiền (`REFUND_REVIEW`), cần nêu rõ hiện tại chỉ hỗ trợ đọc/chuyển người xử lý hoặc bổ sung proposal `REFUND_EXECUTE` + `WAITING_APPROVAL`.
     2. *(HIGH)* Chuẩn hóa `PENDING_PAYMENT` ↔ `PENDING` và `CONFIRMED` ↔ `PAID` để không bỏ lỡ ca recovery V3.
     3. *(MEDIUM)* Gắn `OBS-*` ref cho deterministic conflict findings (`#04`) và đóng terminal rõ ràng (`WAITING_EVIDENCE` / `NO_ACTION`) thay vì `INCOMPLETE`.
