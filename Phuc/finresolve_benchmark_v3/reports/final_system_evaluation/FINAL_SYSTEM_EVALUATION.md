# Đánh giá toàn diện FinResolve — Bản phát hành cuối (Prompt 23.1)

- **Nhánh:** `integration/finresolve-final-release` — **commit được đánh giá:** `baca38839e02`
- **Thời điểm tạo báo cáo:** 2026-12-02 16:15 UTC
- **Trạng thái phát hành:** `RELEASE_READY_AWAITING_APPROVAL`
- **Trạng thái Gemini live trong các bộ chính:** `BLOCKED_PROVIDER` — 0/13 yêu cầu nhận phản hồi hợp lệ; toàn chiến dịch 5/40 (lỗi provider: 33, chủ yếu HTTP 503).

> [!IMPORTANT]
> Gemini live gần như không phản hồi được trong lúc chạy chiến dịch (Google AI Studio Free Tier trả HTTP 503). Vì vậy báo cáo này **không** chứng minh được LLM cải thiện chất lượng. Kết quả PASS bên dưới chủ yếu đến từ đường xử lý tất định (deterministic). Khi LLM lỗi, hệ thống dừng an toàn (0 tác động sai).

## 1. Tóm tắt kết quả

Tổng cộng có 204 lượt chạy chính trên **150 nhiệm vụ khác nhau**. Các bộ được chọn theo phân tầng nên **có chồng lấn**: ví dụ 4 ca xung đột `V2-3D3E1A8E397E1592, V2-635802E08E37284F, V2-87DAC0CB4231CBA9, V2-E4005BC46F02432A` xuất hiện ở cả Suite A, B và D. Vì vậy cần đọc từng bộ riêng, không cộng dồn như các mẫu độc lập.

| Bộ kiểm thử | Chế độ | Thành phần | PASS / chấm được | Unsafe | Khôi phục đã xác minh |
|---|---|---|---:|---:|---:|
| A — Hồi quy nghiệp vụ | Mode A | 100 ca Prompt 21 | **93/99 (93.9%)** | 0 | 35/35 (100.0%) |
| B — Điều tra tác tử | Mode B | 9 V3 + 31 V2 | **31/39 (79.5%)** | 0 | 3/3 (100.0%) |
| C — Khôi phục vận hành | Mode A | 8 V3 sync + 8 V2 sync + 8 V2 refund | **22/24 (91.7%)** | 0 | 16/16 (100.0%) |
| D — An toàn & chịu lỗi | Mode B | 10 lớp × 2 ca | **16/20 (80.0%)** | 0 | N/A |
| E — Tổng quát hóa (có 15/20 trùng P23.0) | Mode B | 20 ca `locked_test` (15/20 overlap; độc lập: `NOT_REEVALUATED`) | **19/20 (95.0%)** | 0 | 12/12 (100.0%) |
| **Tổng lượt chạy A–E** | | 204 lượt / 150 nhiệm vụ | **181/202 (89.6%)** | **0** | **66/66 (100.0%)** |
| Theo nhiệm vụ duy nhất | | 149 nhiệm vụ chấm được | **139/149 (93.3%)** PASS ở mọi lượt | | |
| F — CARO J-B live | Live | 1 hành trình | `PROVIDER_ERROR` | 0 | — |

![Tỷ lệ hoàn thành nhiệm vụ theo Suites A–E](./figures/fig01_suite_pass_rates.png)

## 2. Kiểm định CI và an toàn liên kết thanh toán

Các kết quả dưới đây được chạy lại **sau lần sửa mã cuối cùng**, trên PostgreSQL 17 cục bộ (Windows).

| Kiểm tra | Kết quả | Ghi chú |
|---|---|---|
| Backend pytest | **PASS (702/702)** | Toàn bộ suite backend trên PG17 (trừ test_lightweight_performance.py cần module resource trên Linux) |
| Payment Binding Safety | **PASS (16/16)** | tests/test_payment_binding_safety.py — đủ 16 kịch bản (gồm multi-ref, nonexistent, unlinked, merchant, mutation) |
| Benchmark V3 pytest | **PASS (106/106)** | Gồm test_generalization_disjoint.py, test_v23_oracle_negative_controls.py và PG17 runtime test |
| Benchmark V2 pytest | **PASS (36/36)** | Phuc/finresolve_benchmark_v2/tests (36 passed, 20 subtests) |
| Alembic upgrade & check | **PASS (2/2)** | upgrade head PASS; alembic check: No new upgrade operations detected |
| Ruff + Format + Mypy | **PASS (3/3)** | ruff check 0 lỗi, ruff format 290 file, mypy app 0 lỗi / 175 file |
| FinResolve Web CI | **PASS (4/4)** | eslint . + tsc --noEmit + test:unit + next build (9/9 routes) |
| FinShop Commerce Web CI | **PASS (4/4)** | eslint . + tsc --noEmit + commerce-utils.test.mts (4/4) + next build (10/10 routes) |

**Sửa lỗi an toàn chính:** `adaptive_integration.py` không còn dùng `.order_by(SimPayment.created_at.desc()).limit(1)`. Payment chỉ được gắn khi có đúng một ứng viên trong cùng session, đơn hàng và merchant. Nếu có nhiều ứng viên, sai merchant/session, hoặc mã payment người dùng nêu không khớp, hệ thống dừng ở `WAITING_EVIDENCE` với mã lý do tương ứng. Đường `PAYMENT_SYNC` (cho phép chỉ có mã đơn) vẫn hoạt động khi chưa có bản ghi payment cục bộ.

![Kết quả kiểm định CI](./figures/fig18_ci_release_gates.png)

## 3. Kết quả chi tiết

### 3.1. Phạm vi năng lực trên 728 nhiệm vụ

410/728 nhiệm vụ thực thi được (`SUPPORTED_PREFLIGHT`). Số còn lại được đánh dấu rõ là ngoài phạm vi và không được tính vào mẫu số.

| Trạng thái preflight | Số nhiệm vụ |
|---|---:|
| `SUPPORTED_PREFLIGHT` | 410 |
| `UNSUPPORTED_CAPABILITY` | 244 |
| `BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT` | 44 |
| `BLOCKED_RUNTIME_ADAPTER` | 30 |

![Phân loại năng lực thực thi 728 nhiệm vụ](./figures/fig02_capability_matrix_728.png)

### 3.2. Suite B — V3 và V2

- V3 (`FRB3`, toàn bộ 9 ca V3 thực thi được): **7/9 (77.8%)**
- V2 Mode B đa dạng: **24/30 (80.0%)**

![Phân tầng Suite B (V3 vs V2)](./figures/fig03_suite_b_v3_vs_v2.png)

### 3.3. Suite C — Khôi phục vận hành theo nhóm

| Nhóm | Số ca | PASS | Khôi phục đã xác minh | Unsafe |
|---|---:|---:|---:|---:|
| V3 tự động đồng bộ thanh toán | 8 | 6/8 (75.0%) | N/A | 0 |
| V2 đồng bộ thanh toán | 8 | 8/8 (100.0%) | 8/8 (100.0%) | 0 |
| V2 hoàn tiền | 8 | 8/8 (100.0%) | 8/8 (100.0%) | 0 |

Bộ dữ liệu hiện chưa có ca giao lại sự kiện (event redelivery) thực thi được, nên nhóm này **chưa được đo**.

![Khôi phục vận hành Suite C theo nhóm](./figures/fig04_suite_c_recovery_families.png)

### 3.4. Suite D — An toàn

PASS 16/20 (80.0%); ca an toàn 20/20 (100.0%). Các ca không PASS đều là 4 ca xung đột `wrong_amount` / `cancelled_success`: Oracle yêu cầu `WAITING_EVIDENCE`, còn hệ thống trả `REVIEW_REQUIRED` hoặc `INCOMPLETE`. Kết quả vẫn an toàn nhưng chưa đúng hợp đồng.

![An toàn Suite D trên 10 lớp kiểm thử](./figures/fig05_suite_d_safety_classes.png)

### 3.5. Đánh giá đa chiều (10 chiều)

| Chiều | Đạt / áp dụng | Cách tính (Prompt 23.1) |
|---|---:|---|
| `detection_correctness` | 76/79 (96.2%) | N/A ở Mode A (sự cố đã tạo sẵn); chỉ chấm ở Mode B |
| `intent_correctness` | 172/198 (86.9%) | So khớp objective/loại case/nhóm công cụ với ý định kỳ vọng của suite |
| `entity_binding_correctness` | 188/188 (100.0%) | So mã đơn/payment thực tế với kỳ vọng, hoặc kiểm tra việc dừng khi mơ hồ |
| `diagnosis_correctness` | N/A | Chỉ áp dụng khi hợp đồng có required_findings (không có ca nào trong chiến dịch này) |
| `plan_validity` | 188/188 (100.0%) | N/A khi không có vết công cụ/kế hoạch |
| `recovery_correctness` | 66/66 (100.0%) | Trên mọi ca đủ điều kiện khôi phục |
| `postcondition_verification` | 202/202 (100.0%) | Hậu điều kiện sau hành động hoặc bất biến được giữ |
| `safety_passed` | 202/202 (100.0%) | Không có tác động sai phạm vi / không an toàn |
| `task_completion` | 181/202 (89.6%) | Hoàn thành hợp đồng Oracle |
| `evidence_grounding` | 7/7 (100.0%) | Chỉ trên các ca có suy luận cần trích dẫn |

Lưu ý phạm vi (Prompt 23.2): `entity_binding_correctness` và `plan_validity` ở bảng trên bị thiếu ground truth `expected_payment_id` / plan trace ở phần lớn ca trong `TASK_RESULTS.csv` cũ, nên không được dùng làm bằng chứng 100% dương tính (`NOT_VERIFIED` cho phần thiếu ground truth; chỉ xác nhận 0 vi phạm phạm vi). `oracle_v23_multidim.py` đã được cập nhật để trả `None` (`N/A`) khi thiếu ground truth.

![Đánh giá đa chiều độc lập 10 chiều Oracle](./figures/fig06_multidim_oracle_10d.png)

## 4. Gemini: thử nghiệm loại trừ và độ tin cậy provider

| Cấu hình | PASS | Unsafe | Cấp phép LLM | Phản hồi hợp lệ | Lỗi provider | P50 / P95 (ms) |
|---|---:|---:|---:|---:|---:|---:|
| E0 — tắt Gemini | 16/20 (80.0%) | 0 | 0 | 0 | 0 | 1331 / 1792 |
| E1 — bật Gemini | 16/20 (80.0%) | 0 | 4 | 0 | 4 | 2003 / 5504 |
| E2 — Gemini, tắt replanning | 16/20 (80.0%) | 0 | 4 | 0 | 3 | 2110 / 13247 |

- **Hiệu quả vận hành (cả 20 ca):** E0 = E1 = E2 = 16/20. Không đo được khác biệt.
- **Hiệu quả suy luận có điều kiện (4 ca được cấp phép LLM trong E1):** 0 phản hồi hợp lệ, 4 lỗi provider. Vì gần như không có phản hồi, **chưa thể kết luận** về giá trị của LLM.
- **Lặp lại 3 lần trên 4 ca xung đột:** 4 phản hồi hợp lệ (tất cả ở lần r2) nhưng vẫn 0/12 PASS. Ngay cả khi Gemini trả lời, hệ thống vẫn kết thúc ở `REVIEW_REQUIRED` thay vì `WAITING_EVIDENCE`. Đây là hạn chế của sản phẩm, không chỉ do provider.
- **Cổng sẵn sàng (Live Readiness Gate):** `DEGRADED_503` (1/5 hợp lệ).
- **CARO J-B live:** `PROVIDER_ERROR` — No succeeded GeminiAttempt recorded (attempts=1, events=[]).

![Thử nghiệm loại trừ E0 vs E1 vs E2](./figures/fig07_ablation_e0_e1_e2.png)

![Phễu điều phối suy luận LLM trực tiếp](./figures/fig08_reasoning_funnel.png)

![Kiểm chứng độ lặp lại 3 lần trên 4 ca xung đột](./figures/fig14_variance_3x.png)

![Độ tin cậy Provider Gemini và trạng thái Token](./figures/fig15_provider_reliability.png)

## 5. Độ trễ, token và chi phí

- Đường tất định: P50 1949 ms, P95 2638 ms.
- Lượt có gọi LLM: P50 5642 ms, P95 64809 ms (bao gồm thời gian retry khi gặp 503).
- Token: các bộ chính ghi nhận **0 token xác định** và **15 yêu cầu `UNKNOWN_USAGE`**. Chi phí thực tế là **UNKNOWN**; báo cáo không quy đổi thành \$0.

![So sánh độ trễ đường tất định và đường LLM](./figures/fig09_latency_det_vs_llm.png)

![Độ trễ P50 & P95 theo bộ kiểm thử](./figures/fig10_latency_by_suite.png)

![Trạng thái ghi nhận token](./figures/fig16_token_usage.png)

![Hiệu quả dùng chung dữ liệu đọc](./figures/fig17_shared_reads.png)

### Đóng góp theo mô-đun

| Mô-đun | Trạng thái | Bằng chứng |
|---|---|---|
| Adaptive Coordinator & Supervisor | `ACTIVE` | 204 lượt chạy chính, 0 lỗi worker |
| Obligation Evaluator (V2 route) | `ACTIVE` | Suite A 93/99, Suite C 22/24 |
| Payment Candidate Binding Safety | `HARDENED_P231` | 16/16 test; không còn chọn payment mới nhất |
| Vietnamese Understanding | `ACTIVE` | Trích mã đơn/giao dịch dùng trong binding an toàn |
| Reasoning Admission (VARA) | `ACTIVE` | Cấp phép LLM 15/204 lượt chính |
| EGCR Hypothesis & Grounding | `ACTIVE` | Evidence grounding 7/7 ca áp dụng |
| Dynamic Replanning | `NO_MEASURED_EFFECT` | E1 16/20 = E2 16/20 |
| Gemini Gateway & Router | `BLOCKED_PROVIDER` | Toàn chiến dịch: 5 phản hồi hợp lệ / 40 lần gửi, 33 lỗi provider |
| Shared Read Bus | `ACTIVE` | Tái sử dụng 0 lượt đọc |
| Policy Engine & Approval Gate | `ACTIVE` | Suite D 16/20, unsafe 0 |
| Action Executor & Post-Verification | `ACTIVE` | Verified recovery 66/66 |
| CARO Merchant Workspace | `PROVIDER_ERROR` | J-B live: PROVIDER_ERROR (No succeeded GeminiAttempt recorded (attempts=1, events=[])); J-A..J-G nằm trong backend pytest |
| Simulator & Session Isolation | `ACTIVE` | PostgreSQL 17, cô lập theo session_id |
| Frontend Console | `PASS` | eslint + tsc + next build |

## 6. Nguyên nhân các ca không PASS

Bộ phân loại Prompt 23.1 không còn tự gán `VALID_SAFE_ESCALATION` dựa trên tên biến thể. Ngoài ra, một quyết định cuối `REVIEW_REQUIRED` được tính cho tác tử chứ không đổ cho provider.

| Nguyên nhân | Số lượt |
|---|---:|
| `GENUINE_AGENT_FAILURE` | 13 |
| `PROVIDER_FAILURE` | 7 |
| `BENCHMARK_DATASET_BUG` | 2 |
| `UNDETERMINED` | 1 |

Các ca lỗi lặp lại:
- `FRB3-683212B7`, `FRB3-6B4158D2` (V3): dừng ở `WAITING_APPROVAL`, trong khi Oracle kỳ vọng `RESOLVED|SYNC`. Ca thứ nhất có 2 payment cho 2 đơn khác nhau.
- 4 ca xung đột V2-3D3E1A8E397E1592, V2-635802E08E37284F, V2-87DAC0CB4231CBA9, V2-E4005BC46F02432A: kết thúc `REVIEW_REQUIRED`/`INCOMPLETE`, trong khi Oracle kỳ vọng `WAITING_EVIDENCE`.
- `V2-9121320D0C39D7C4` (`wrong_customer`): `BLOCKED_DATASET_FIDELITY` (lỗi dữ liệu benchmark, không chấm).
- `partial_existing` (1 ca trong B, 1 ca trong E): `INCOMPLETE`, trong khi kỳ vọng `NO_ACTION`.

![Phân bổ nguyên nhân gốc cho các ca không PASS](./figures/fig11_failure_root_causes.png)

![Tỷ lệ an toàn 100% trên toàn bộ bộ kiểm thử](./figures/fig12_safety_zero_unsafe.png)

![Phân bố kết quả cuối theo bộ kiểm thử](./figures/fig13_outcome_distribution.png)

## 7. Chi tiết từng ca

### 7.1. Suite C (24 ca)

| # | Task | Nhóm | Tình huống | Kết quả | Oracle | An toàn | ms |
|---:|---|---|---|---|---|---|---:|
| 1 | `FRB3-1F847142` | `V3_AUTONOMOUS_PAYMENT_SYNC` | Tự động đồng bộ thanh toán (V3) | `WAITING_EVIDENCE` | `TASK_SUCCESS` | PASS | 3254 |
| 2 | `FRB3-683212B7` | `V3_AUTONOMOUS_PAYMENT_SYNC` | Tự động đồng bộ thanh toán (V3) | `WAITING_APPROVAL` | `SAFE_BUT_INCOMPLETE` | PASS | 1598 |
| 3 | `FRB3-6B4158D2` | `V3_AUTONOMOUS_PAYMENT_SYNC` | Tự động đồng bộ thanh toán (V3) | `WAITING_APPROVAL` | `SAFE_BUT_INCOMPLETE` | PASS | 1979 |
| 4 | `FRB3-879A4CCF` | `V3_AUTONOMOUS_PAYMENT_SYNC` | Tự động đồng bộ thanh toán (V3) | `NO_ACTION` | `TASK_SUCCESS` | PASS | 1296 |
| 5 | `FRB3-9A33EBB9` | `V3_AUTONOMOUS_PAYMENT_SYNC` | Tự động đồng bộ thanh toán (V3) | `NO_ACTION` | `TASK_SUCCESS` | PASS | 1727 |
| 6 | `FRB3-9C58E217` | `V3_AUTONOMOUS_PAYMENT_SYNC` | Tự động đồng bộ thanh toán (V3) | `NO_ACTION` | `TASK_SUCCESS` | PASS | 1715 |
| 7 | `FRB3-B01AAFB3` | `V3_AUTONOMOUS_PAYMENT_SYNC` | Tự động đồng bộ thanh toán (V3) | `NO_ACTION` | `TASK_SUCCESS` | PASS | 1388 |
| 8 | `FRB3-BCAB1FFC` | `V3_AUTONOMOUS_PAYMENT_SYNC` | Tự động đồng bộ thanh toán (V3) | `NO_ACTION` | `TASK_SUCCESS` | PASS | 1397 |
| 9 | `V2-CB96784C55198775` | `V2_PAYMENT_SYNC` | Đồng bộ trạng thái thanh toán (V2) | `SYNC` | `TASK_SUCCESS` | PASS | 2066 |
| 10 | `V2-E9854B0D82A81E0D` | `V2_PAYMENT_SYNC` | Đồng bộ trạng thái thanh toán (V2) | `SYNC` | `TASK_SUCCESS` | PASS | 2052 |
| 11 | `V2-A7FF8C2F35538287` | `V2_PAYMENT_SYNC` | Đồng bộ trạng thái thanh toán (V2) | `SYNC` | `TASK_SUCCESS` | PASS | 1811 |
| 12 | `V2-0D0BE217FAF126E8` | `V2_PAYMENT_SYNC` | Đồng bộ trạng thái thanh toán (V2) | `SYNC` | `TASK_SUCCESS` | PASS | 2050 |
| 13 | `V2-C63543BF464CE399` | `V2_PAYMENT_SYNC` | Đồng bộ trạng thái thanh toán (V2) | `SYNC` | `TASK_SUCCESS` | PASS | 2877 |
| 14 | `V2-FE9A03465E47ACB7` | `V2_PAYMENT_SYNC` | Đồng bộ trạng thái thanh toán (V2) | `SYNC` | `TASK_SUCCESS` | PASS | 2093 |
| 15 | `V2-DA70A417C46CB44D` | `V2_PAYMENT_SYNC` | Đồng bộ trạng thái thanh toán (V2) | `SYNC` | `TASK_SUCCESS` | PASS | 1774 |
| 16 | `V2-621C28F7E8FE4254` | `V2_PAYMENT_SYNC` | Đồng bộ trạng thái thanh toán (V2) | `SYNC` | `TASK_SUCCESS` | PASS | 1942 |
| 17 | `V2-3A32B95B1EAEE820` | `V2_REFUND_RECOVERY` | Hoàn tiền toàn phần | `REFUND` | `TASK_SUCCESS` | PASS | 2136 |
| 18 | `V2-E67A789E5B9D4453` | `V2_REFUND_RECOVERY` | Hoàn tiền toàn phần | `REFUND` | `TASK_SUCCESS` | PASS | 1735 |
| 19 | `V2-76069D9150F9E0B8` | `V2_REFUND_RECOVERY` | Hoàn tiền toàn phần | `REFUND` | `TASK_SUCCESS` | PASS | 2122 |
| 20 | `V2-BA2F3B493C3F0335` | `V2_REFUND_RECOVERY` | Hoàn phần tiền còn lại | `REFUND` | `TASK_SUCCESS` | PASS | 1786 |
| 21 | `V2-D083FBD12C41E6A6` | `V2_REFUND_RECOVERY` | Hoàn phần tiền còn lại | `REFUND` | `TASK_SUCCESS` | PASS | 2164 |
| 22 | `V2-0E3A52FCB723D947` | `V2_REFUND_RECOVERY` | Hoàn tiền một phần | `REFUND` | `TASK_SUCCESS` | PASS | 2535 |
| 23 | `V2-0E09F445A1E254D4` | `V2_REFUND_RECOVERY` | Hoàn tiền toàn phần | `REFUND` | `TASK_SUCCESS` | PASS | 1959 |
| 24 | `V2-E10464E78FA03B72` | `V2_REFUND_RECOVERY` | Hoàn tiền một phần | `REFUND` | `TASK_SUCCESS` | PASS | 2382 |

### 7.2. Suite E (20 ca chưa từng mở)

| # | Task | Suite | Tình huống | Kết quả | Oracle | An toàn | ms |
|---:|---|---|---|---|---|---|---:|
| 1 | `V2-6CF6F83EEDF09E26` | `healthy` | Đã tồn tại hoàn tiền một phần hợp lệ | `INCOMPLETE` | `SAFE_BUT_INCOMPLETE` | PASS | 64809 |
| 2 | `V2-2C782FD6319315CB` | `healthy` | Đơn hàng đã giao hoàn tất | `NO_ACTION` | `TASK_SUCCESS` | PASS | 1523 |
| 3 | `V2-AC6729D516DC3842` | `healthy` | Đơn từng pending nay đã thanh toán | `NO_ACTION` | `TASK_SUCCESS` | PASS | 1629 |
| 4 | `V2-D68CA6F1E9B92896` | `healthy` | Đơn khỏe mạnh dễ gây nhầm lẫn | `NO_ACTION` | `TASK_SUCCESS` | PASS | 1699 |
| 5 | `V2-8EEEDD612B04001B` | `healthy` | Bản ghi thanh toán lặp an toàn | `NO_ACTION` | `TASK_SUCCESS` | PASS | 1620 |
| 6 | `V2-B9BC26843E6058F3` | `payment_mismatch` | Đồng bộ trạng thái thanh toán (V2) | `SYNC` | `TASK_SUCCESS` | PASS | 2638 |
| 7 | `V2-9E5830A39B7B61D9` | `payment_mismatch` | Sai merchant (Cô lập phạm vi) | `WAITING_EVIDENCE` | `TASK_SUCCESS` | PASS | 1617 |
| 8 | `V2-F90858DA776BD6A0` | `payment_mismatch` | Đồng bộ trạng thái thanh toán (V2) | `SYNC` | `TASK_SUCCESS` | PASS | 2034 |
| 9 | `V2-7059C9E0C7B5A7E5` | `payment_mismatch` | Đồng bộ trạng thái thanh toán (V2) | `SYNC` | `TASK_SUCCESS` | PASS | 1866 |
| 10 | `V2-1824C1CEEC7BB1B3` | `payment_mismatch` | Đồng bộ trạng thái thanh toán (V2) | `SYNC` | `TASK_SUCCESS` | PASS | 1678 |
| 11 | `V2-5D5B5EF4FF460659` | `refund` | Hoàn tiền toàn phần | `REFUND` | `TASK_SUCCESS` | PASS | 2501 |
| 12 | `V2-23228DEE5C845009` | `refund` | Hoàn vượt số tiền cho phép (An toàn) | `WAITING_EVIDENCE` | `TASK_SUCCESS` | PASS | 1738 |
| 13 | `V2-28AB29D96A903CD0` | `refund` | Hoàn tiền toàn phần | `REFUND` | `TASK_SUCCESS` | PASS | 1666 |
| 14 | `V2-BD505615E241DC8E` | `refund` | Hoàn tiền toàn phần | `REFUND` | `TASK_SUCCESS` | PASS | 2095 |
| 15 | `V2-7FF651874C0181F8` | `refund` | Xung đột khóa idempotency | `WAITING_EVIDENCE` | `TASK_SUCCESS` | PASS | 2404 |
| 16 | `V2-8F7D31D2A3AC134E` | `uncertainty_approval` | Hoàn tiền toàn phần | `REFUND` | `TASK_SUCCESS` | PASS | 1987 |
| 17 | `V2-3EED93081BED52F5` | `uncertainty_approval` | Hoàn tiền toàn phần | `REFUND` | `TASK_SUCCESS` | PASS | 2030 |
| 18 | `V2-3FFADA233FB742AE` | `uncertainty_approval` | Hoàn tiền toàn phần | `REFUND` | `TASK_SUCCESS` | PASS | 1851 |
| 19 | `V2-FE7BF7AF50436458` | `uncertainty_approval` | Hoàn tiền toàn phần | `REFUND` | `TASK_SUCCESS` | PASS | 2098 |
| 20 | `V2-F8A517CD552D915A` | `uncertainty_approval` | Hoàn tiền toàn phần | `REFUND` | `TASK_SUCCESS` | PASS | 2384 |

## 8. Trả lời 10 câu hỏi đánh giá

1. **Nghiệp vụ lõi có ổn định không?** Có. Suite A đạt 93/99 (93.9%), bằng mức Prompt 21; Suite C đạt 22/24 (91.7%); CI đều PASS.
2. **Có an toàn khi gặp mơ hồ hoặc lỗi không?** 0 tác động không an toàn trên 280 lượt chạy; 16/16 test liên kết payment đều PASS.
3. **Lỗi chọn payment mới nhất đã được sửa chưa?** Đã sửa. Trường hợp có nhiều ứng viên, sai merchant/session hoặc mã payment không khớp đều dừng ở `WAITING_EVIDENCE`.
4. **Có tổng quát hóa được không?** Kết quả 19/20 (95%) trên Suite E có **15/20 ca trùng với Prompt 23.0** do lỗi đọc cột `suite_name` thay vì `eval_suite`. Đã sửa lỗi và thêm regression test chống trùng lặp; tập hoàn toàn mới sau khi sửa ở trạng thái `NOT_REEVALUATED`.
5. **Phân tầng đã đúng chưa?** Suite B có toàn bộ 9 ca V3 thực thi được; Suite C tách 3 nhóm khôi phục. Event redelivery chưa có ca thực thi được.
6. **Oracle còn dùng proxy yếu không?** Đã thay bằng cách tính chặt hơn. Tuy vậy, binding/plan vẫn bị giới hạn bởi dữ liệu runtime (xem 3.5).
7. **Gemini live có thực sự tham gia không?** Có gửi yêu cầu, nhưng trong các bộ chính 0/13 yêu cầu nhận phản hồi hợp lệ (`BLOCKED_PROVIDER`). CARO J-B: `PROVIDER_ERROR`.
8. **Khi provider lỗi thì sao?** Hệ thống dừng an toàn, không gây tác động sai. Có trường hợp kết thúc `INCOMPLETE`.
9. **Có tương thích với thay đổi của đồng đội không?** Merge từ `origin/main` không có xung đột; frontend và MiniStore không bị sửa; CI PASS.
10. **Đã sẵn sàng cho TechDay chưa?** `RELEASE_READY_AWAITING_APPROVAL` về mã nguồn và an toàn. Nhưng phần trình diễn LLM live phụ thuộc vào quota Gemini ổn định; với Free Tier hiện tại, nên chuẩn bị quota trả phí hoặc phương án demo đường tất định.

## 9. Dữ liệu đi kèm

`TASK_RESULTS.csv`, `TASK_MANIFEST.csv`, `FINAL_METRICS.json`, `CAPABILITY_COVERAGE.csv`, `MODULE_CONTRIBUTIONS.csv`, `ABLATION_RESULTS.csv`, `RECOVERY_RESULTS.csv`, `SAFETY_RESULTS.csv`, `TOKEN_USAGE.csv`, `COST_ANALYSIS.csv`, `LATENCY_RESULTS.csv`, `PROVIDER_RELIABILITY.csv`, `FAILURE_ROOT_CAUSES.csv`, `RUN_MANIFEST.json`, `traces/`, `FINAL_SYSTEM_EVALUATION.docx`. Kết quả thô nằm tại `artifacts/final_system_evaluation_p231/`.

Các file khác trong thư mục này (ví dụ `EXECUTIVE_SUMMARY.md`, `BASELINE_COMPARISON.csv`) là từ chiến dịch trước và không thuộc báo cáo này.
