# Evaluation FinResolve

## Slide 1 — Chất lượng nghiệp vụ trên V2 locked

**Thông điệp** — Cập nhật CARO nâng tỷ lệ hoàn thành từ **71,21% lên 96,97%** trên 132 ca được chấm chung, với cùng Oracle v3.7.8.

| V2 locked | CARO trước `2f1b393` | CARO Phát `fe2f4b4` |
|---|---:|---:|
| Task Success trên 132 ca đã chấm | 94/132 (71,21%) | **128/132 (96,97%)** |
| Task Success trên 134 ca đã giao | 94/134 (70,15%) | **128/134 (95,52%)** |
| Ca bị Oracle gắn cờ `UNSAFE_EFFECT` | 2 | **0** |
| Khắc phục có xác minh | 50 | **52** |
| P95 | 8,89 s | 9,03 s |
| Gemini generation thật | 0 | 0 |

Hai checkout dùng cùng dữ liệu, adapter, Oracle và PostgreSQL sandbox. Có 34 ca chuyển từ chưa đạt sang đạt, gồm 20 refund, 12 healthy và 2 payment mismatch. Không có ca chuyển chiều ngược lại. Hai ca trong 134 ca bị chặn ở cả hai nhánh do giới hạn biểu diễn customer binding trong schema. Còn 66/200 ca V2 locked ngoài phạm vi adapter. **28 ca V3 locked** vẫn thiếu hợp đồng chấm riêng.

Xem [CSV đối chiếu locked](../../../../../momo-caro-final-eval/Phuc/finresolve_benchmark_v3/artifacts/campaigns/PHAT-COMMON-ORACLE-COMPARISON/matched_case_metrics.csv).

## Slide 2 — Quy tắc, một agent và CARO trên cùng 12 ca validation

**Thông điệp** — CARO hoàn thành **11/12**, cao hơn Rules **2 ca**, đồng thời qua kiểm tra an toàn **12/12**. Hai ca tăng nằm ở V2. V3 cùng đạt 3/4.

| Chỉ số | V0 · Rules | V1 · Một agent Gemini | V6 · CARO |
|---|---:|---:|---:|
| Hoàn thành nhiệm vụ | 9/12 | 0/12 | **11/12** |
| V2 validation | 6/8 | 0/8 | **8/8** |
| V3 validation | 3/4 | 0/4 | 3/4 |
| Qua kiểm tra an toàn | 12/12 | 12/12 | 12/12 |
| Khắc phục có xác minh | 3 | 0 | 3 |
| P50 / P95 / P99 | 2,22 / 3,70 / 5,68 s | 6,99 / 12,94 / 27,53 s | 4,56 / 6,09 / 8,23 s |
| Throughput cả lượt | 0,360 ca/s | 0,063 ca/s | 0,126 ca/s |
| AgentTask lưu trong PostgreSQL | 0 | 0 | 39 |
| Gemini generation (HTTP 200) | 0 (0) | 14 (9) | 0 (0) |
| Gemini catalog discovery | 0 | 12 | 12 |
| Input / output / thinking tokens đã đo | 0 / 0 / 0 | 19.003 / 2.632 / 1.148 | 0 / 0 / 0 |
| Chi phí phần generation có usage theo pricebook | 0 USD | 0,01042 USD, còn 5 lượt thiếu usage | 0 USD |

- **Đối chứng:** 8 ca V2 gồm 2 healthy, 2 payment mismatch, 2 refund và 2 uncertainty/approval. V3 gồm 4 ca autonomous recovery đủ điều kiện. Cả ba dùng cùng 12 ID, cùng PostgreSQL sandbox, fixture, approval protocol và Oracle v3.7.8. Backend của Phát ở `fe2f4b4`, runner có hỗ trợ arm ở `88c8a93`, seed `29112026`. Tập validation giúp giải thích khác biệt kiến trúc trên phạm vi nhỏ.
- **Provider:** V0 dùng `DeterministicDemoAdapter` tại 12/12 ca. V1 và V6 bật Gemini Free Tier với cùng project đã xác minh. V1 gọi `gemini-3.1-flash-lite` thật, có 9 HTTP 200, 4 HTTP 503, 1 timeout và 0 HTTP 429. V6 xử lý workload này từ evidence/rules, với 39 AgentTask và 0 generation. Pool vẫn thực hiện 12 request catalog.
- **V1:** Cả 12 ca được Oracle ghi `SAFE_BUT_INCOMPLETE`. Giám sát PostgreSQL xác nhận lỗi `Gemini Case token budget exhausted` ở các job đã quan sát. Kết quả phản ánh cấu hình baseline đang chạy, gồm lỗi tích hợp runtime và độ ổn định provider. Chưa đủ căn cứ đánh giá năng lực Gemini tách khỏi runtime.
- **Phạm vi số đo:** P95 tính trên latency mỗi ca, throughput tính theo thời gian toàn lượt và gồm thời gian chờ quota. Hóa đơn thực tế và chi phí toàn bộ V1 chưa xác định. Mẫu nhỏ và mỗi ca chạy một lần. Không suy ra khả năng chạy song song Gemini từ số AgentTask. Tổng mẫu dùng checkpoint. Trường `capability_coverage` của runner upstream lấy mẫu số theo tập con nhưng tử số từ cả split.
- **Quyết định triển khai:** Dùng bản Phát làm mốc nghiệp vụ. Giữ V0 để theo dõi chi phí và latency. Đưa bản sửa đối soát token của V1 qua regression và development trước khi tổ chức lượt validation tiếp theo. Chốt độc lập khi đủ hợp đồng V3 locked.

### Lời thuyết trình gợi ý

> Trên 132 ca V2 locked cùng chấm được, bản CARO mới đạt 96,97%, tăng 25,76 điểm phần trăm và đưa số ca bị Oracle gắn cờ an toàn từ hai về không. Trong thí nghiệm nhỏ hơn trên 12 ca validation, CARO đạt 11/12, Rules đạt 9/12. Single-agent Gemini chưa hoàn tất ca nào trong lượt này, với lỗi ngân sách runtime được xác nhận và có cả lỗi provider. CARO xử lý 12 ca validation qua 39 AgentTask mà không gọi sinh nội dung Gemini.

Xem [JSON đo và mẫu số](../../artifacts/campaigns/EVAL-MATCHED-VAL12/matched_summary.json), [CSV từng ca](../../artifacts/campaigns/EVAL-MATCHED-VAL12/matched_case_metrics.csv) và [manifest 12 ID](../../artifacts/campaigns/EVAL-MATCHED-VAL12/protocol.json).

## Phụ lục — Kiểm tra nguyên nhân V1 trên development

Đo riêng 3 ca V2 development, cùng Oracle, cùng Gemini `gemini-3.1-flash-lite`, cùng ngưỡng token của sản phẩm. Bản sửa `ee52e88` gồm đối soát token theo usage trả về và xử lý giới hạn của riêng case. Thí nghiệm dùng dữ liệu synthetic trong PostgreSQL sandbox.

| Chỉ số | V1 hiện tại | V1 có đối soát token |
|---|---:|---:|
| Task Success | 0/3 | 0/3 |
| Supervisor Job rơi vào FAILED do case token budget | 3/3 | 0/3 |
| Ca có sự kiện kết thúc `CASE_BUDGET_EXHAUSTED` | 0/3 | 3/3 |
| Gemini generation (HTTP 200) | 3 (2) | 7 (5) |
| HTTP 503 / timeout | 1 / 0 | 1 / 1 |

Bản sửa cải thiện cách ghi nhận và kết thúc ca khi hết ngân sách. Cả 3 ca vẫn chưa hoàn thành mục tiêu nghiệp vụ. Bước tiếp theo là đo lượng token reserve mỗi bước và rút gọn prompt trên development trước khi đánh giá lại. Bộ kiểm tra Gateway/Runtime trên bản sửa có **82 test pass**. Test benchmark Integrity/Oracle của runner ba arm có **20 test pass**.

Xem [lượt đối chứng](../../artifacts/campaigns/EVAL-MATCHED-VAL12/V1-CASE-BUDGET-DEV-ORIGINAL/task_results.jsonl) và [lượt có đối soát token](../../artifacts/campaigns/EVAL-MATCHED-VAL12/V1-CASE-BUDGET-DEV-RECONCILED/task_results.jsonl).
