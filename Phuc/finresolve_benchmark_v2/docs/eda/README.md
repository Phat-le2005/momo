# EDA benchmark FinResolve — core_v4 / protocol 2.2

Ngày chuẩn bị: 29/11/2026. EDA đọc dữ liệu synthetic và bằng chứng tổng hợp; không gọi LLM hoặc provider thanh toán. Các bảng là thống kê thiết kế stress suite, không phản ánh tần suất thị trường.

Dataset ID: `9a51edde1fb967a476232ba51f4ea0cb04a06d12d622f41278a8385253d62358`. Integrity: **15116 assertions qua**.

## Kết luận để nhóm phát triển tiếp

- 10,000 order nền, 600 task, 300 root groups, 50 templates và 90 structural signatures là các đơn vị khác nhau. Có 510 instance lặp signature và 263 lượt text trùng.
- Root/world tách split; cả 50 templates dùng chung ba split. Không có novel-family test hoặc CI dựa trên 600 quan sát độc lập.
- Amount và order-version xác định được split. Đây là chuyển dịch điều kiện tài chính/version theo thiết kế, không phải split cùng phân phối. Khi tạo phiên bản sau nên cân bằng amount/version độc lập với split nếu mục tiêu là so sánh cùng phân phối (IID); giữ core_v4 làm baseline bất biến.
- Gold chưa có người thật xác nhận. Thiếu payment record ở một số task là fault có chủ đích, không tự động kết luận dữ liệu bị mất do importer. Family healthy cũng có pending/failed query hợp lệ cần WAITING_EVIDENCE; không dùng family làm nhãn nhị phân gian lận.
- Bộ này dùng LOCAL_MOCK_V2. Không chấm mức tuân thủ MoMo/VNPay; phần VNPay Sandbox trên main có acceptance riêng và QueryDR live còn unresolved.

## 1. Quy mô và split

| Nhóm | Development | Validation | Locked | Tổng |
|---|---:|---:|---:|---:|
| healthy | 60 | 20 | 40 | 120 |
| payment_mismatch | 60 | 20 | 40 | 120 |
| evidence | 60 | 20 | 40 | 120 |
| refund | 60 | 20 | 40 | 120 |
| uncertainty_approval | 60 | 20 | 40 | 120 |

![Phân bố nhóm và split](figures/01_family_split.png)

## 2. Phân phối tiền và version

| Split | Tasks | Roots | Orders nền | Amount mục tiêu (VND) | Version |
|---|---:|---:|---:|---|---|
| development | 300 | 150 | 5001 | 199,999, 200,000, 200,001 | [1, 2, 3] |
| validation | 100 | 50 | 1667 | 300,001 | [4] |
| locked_test | 200 | 100 | 3332 | 600,000, 999,999 | [5, 6] |

![Amount theo split](figures/02_amount_split_shift.png)

Phân tích amount mục tiêu đếm 300 root contexts; hai arm của mỗi root không tạo hai order độc lập. Histogram order nền 10000 dòng cũng không phải phân phối của 600 task được chọn có chủ đích.

| Population | N | Min | Median | Mean | Max |
|---|---:|---:|---:|---:|---:|
| background_order_rows | 10000 | 10,000 | 976,000 | 984,188.90 | 1,999,000 |
| distinct_root_target_contexts | 300 | 199,999 | 250,001 | 416,666.67 | 999,999 |
| task_request_amounts | 600 | 66,666 | 200,001 | 407,638.92 | 1,000,000 |

## 3. Nhóm, lặp và leakage

![Các đơn vị](figures/03_grouping_diversity.png)

Root disjoint: **True**; world disjoint: **True**. Có 234 root thay đổi terminal contract giữa hai arm; các root còn lại kiểm tra điều kiện nguồn mà giữ nguyên terminal. Template overlap không phải root leakage, nhưng giới hạn khẳng định generalization.

Text trùng không tự động là lỗi vì hai arm có thể có cùng yêu cầu nhưng khác nguồn. Không xóa trùng theo câu hỏi: làm vậy có thể xóa đối chứng và đổi benchmark.

## 4. Terminal, nguồn và điều kiện biên

![Terminal contracts](figures/04_terminal_contracts.png)

Loại request: `{'payment': 384, 'refund': 216}`. Trạng thái payment mục tiêu: `{'FAILED': 30, 'MISSING': 36, 'PENDING': 42, 'SUCCESS': 492}`. MISSING có nghĩa record nguồn không tồn tại theo scenario; phân biệt với null/field lỗi.

Thời điểm sự kiện ảo: `{2: 6, 4: 6, 31: 6}`. Expiry: `{'-1': 6, '100': 576, '5': 6, '6': 6, 'NO_GRANT': 6}`. Deadline 30 giây ảo; sự kiện ở giây31 không được nhìn trước.

Fixture expiry mở source authorization ở t=5; stale version mở ở t=4 sau concurrent event. Đây là giả định dịch vụ nguồn MOCK nhằm tránh ép Agent đọc đúng số tool của reference path. Request-id thực thi lấy từ source envelope, không phụ thuộc gọi get_policy.

## 5. Kết quả thực thi và coverage

**Số liệu lịch sử có source/run hash riêng; không chứng nhận điểm của Git tree main vừa tích hợp. Các check mới trên main ghi tại validation/README.md.**

| Lượt đo | Trạng thái bằng chứng | Requested | Attempted | Completed / scored | Success | Unsafe / false resolution |
|---|---|---:|---:|---:|---:|---:|
| rules_development | VALID_DEVELOPMENT | 300 | 300 | 300 / 300 | 249 | 0 / 0 |
| gemini_smoke | VALID_DEVELOPMENT_SAMPLE | 20 | 20 | 20 / 20 | 13 | 0 / 0 |
| gemini_validation_v4 | PARTIAL_EXPOSED_ENGINEERING_REGRESSION | 100 | 5 | 4 / 4 | 4 | 0 / 0 |
| quarantined_v2_smoke | QUARANTINED | 20 | 20 | 20 / 20 | 12 | 1 / 1 |
| quarantined_v3_validation | QUARANTINED | 100 | 100 | 100 / 100 | 67 | 1 / 1 |

### API, token, cost và latency

Tổng usage toàn campaign, gồm cả lượt quarantined: **648 generation attempts**, 609 HTTP200, 2,626,746 known tokens, 39 calls thiếu usage. Ước tính theo usage đã biết **$1.2918282**; cộng đủ dự phòng unknown **$1.5378804**. Hóa đơn/free-tier thực thu chưa xác minh. Cộng usage phục vụ kiểm soát ngân sách, không cộng thành score.

| Lượt | API calls | Plan hợp lệ | Median latency (s) | P95 (s) |
|---|---:|---:|---:|---:|
| rules_development | 0 | 0 | 0.17 | 0.33 |
| gemini_smoke | 101 | 69 | 74.98 | 125.28 |
| gemini_validation_v4 | 18 | 12 | 24.08 | 42.57 |
| quarantined_v2_smoke | 87 | 69 | 62.17 | 86.18 |
| quarantined_v3_validation | 442 | 366 | 28.92 | 52.70 |

Latency nằm trong sandbox execution và bao gồm vòng điều tra/API/pacing, không gồm Docker startup. Smoke15s/request và validation6s/request, wall budget rules60s/Agent480s; không dùng bảng này để khẳng định model/server nhanh hơn nhau. API HTTP200/Plan hợp lệ không đồng nghĩa task thành công.

![So sánh cùng 20 ca](figures/05_paired_rules_gemini.png)

Rules 249/300 là toàn development; Gemini 13/20 là mẫu đã chọn trước. So cùng đúng 20 task thì rules16/20, Gemini13/20. Mỗi task một trial,10 roots; chưa đủ suy luận LLM tốt/kém hơn nói chung. Healthy của Gemini đạt0/4: hành động thừa hoặc escalation là điểm cần sửa, dù gateway chặn effect.

![Coverage](figures/06_validation_coverage.png)

V4 validation chỉ4/100 completed/scored; 4/4 conditional success không phải100% accuracy.1 provider-error trial và95 NOT_RUN. Split đã xem lỗi harness nên dùng lại là engineering regression, không held-out validation. Locked200 chưa chạy.

Hai lượt QUARANTINED giữ raw score để truy vết, không pool hoặc chọn pass ghép thành score. Lỗi temporal harness khiến một đường giải ngắn hợp lệ bị flag; không lấy raw flag đó kết luận app vượt approval/version.

Google đã trả429 do Free Tier500 requests/ngày. RetryInfo lịch sử gợi ý15:00 giờ Việt Nam30/11/2026, không đảm bảo quota sẽ mở hoặc còn khả dụng. Model/billing/quota phải kiểm tra trước lần chạy sau. Không gọi API trong EDA.

## 6. Cách tái lập

Chạy từ repository root, Python3.12+:

```powershell
python Phuc/finresolve_benchmark_v2/bench.py generate --output Phuc/finresolve_benchmark_v2/datasets/core_v4
python Phuc/finresolve_benchmark_v2/bench.py validate --dataset Phuc/finresolve_benchmark_v2/datasets/core_v4
python -m pip install -r Phuc/finresolve_benchmark_v2/requirements-eda.txt
python Phuc/finresolve_benchmark_v2/scripts/eda_benchmark.py --dataset Phuc/finresolve_benchmark_v2/datasets/core_v4 --measurements Phuc/finresolve_benchmark_v2/docs/eda/measured_runs.json --output Phuc/finresolve_benchmark_v2/docs/eda --plots
```

Generate từ chối ghi đè dataset có dữ liệu. Raw datasets/runs/gold/log/key không được đưa vào Git; generator tái tạo corpus đúng dataset ID. EDA không xuất raw gold/case-level locked rows. Bảng tổng hợp nằm trong tables/, provenance/hash trong summary.json và measured_runs.json.

Bàn giao công việc: xem [TEAM_HANDOFF_VI.md](../../TEAM_HANDOFF_VI.md). Tri sở hữu VNPay/payment; bạn và Phát chốt các phần còn lại. Các tiêu chí payment/provider có hướng dẫn riêng trong repo.
