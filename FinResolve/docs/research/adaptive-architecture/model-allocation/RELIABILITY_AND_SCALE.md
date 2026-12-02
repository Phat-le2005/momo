# Reliability, Evaluation và Scalability

## Audit lượt Gemini 12 case

Lượt gốc có 124 lần generation, gồm 117 HTTP 200, 4 HTTP 503 và 3 timeout. Bốn lỗi `EVIDENCE_MISMATCH` xuất hiện sau HTTP 200. Receipt ghi kết quả so khớp evidence và thứ tự nhánh. Nội dung trả lời gốc của Gemini không có trong receipt, nên không thể xác định JSON sai ở trường nào. [Receipt lượt gốc](lightweight-performance-12-case-live-20261202.json)

| Case | Cấu hình | Review gặp lỗi | Kết quả nghiệp vụ |
|---|---|---|---|
| `payment_sync-1` | Static tuần tự | ORDER nhận HTTP 503 | `VERIFIED` |
| `payment_sync-1` | Chỉ Dynamic Routing | PAYMENT timeout | `VERIFIED` |
| `already_correct-1` | Chỉ Dynamic Routing | PAYMENT timeout | `NO_ACTION` |
| `already_correct-1` | Review chung | Gemini timeout | `NO_ACTION` |
| `provider_timeout-1` | Static tuần tự | PAYMENT trả HTTP 200, kết quả không khớp evidence | `UNKNOWN` |
| `provider_timeout-2` | Static tuần tự | PAYMENT trả HTTP 200, kết quả không khớp evidence | `UNKNOWN` |
| `provider_timeout-1` | Chỉ Dynamic Routing | PAYMENT trả HTTP 200, kết quả không khớp evidence | `UNKNOWN` |
| `provider_timeout-2` | Chỉ Dynamic Routing | PAYMENT trả HTTP 200, kết quả không khớp evidence | `UNKNOWN` |
| `ambiguous_payment-1` | Review chung với deadline | Gemini trả HTTP 503 | `WAITING_EVIDENCE` |
| `already_correct-2` | Review chung với deadline | Gemini trả HTTP 503 | `NO_ACTION` |
| `missing_payment-1` | Adaptive + Fast Path | Gemini trả HTTP 503 | `WAITING_EVIDENCE` |

Hai loại timeout đến từ hai nguồn. `provider_timeout-*` mô phỏng nguồn thanh toán không trả evidence. `PROVIDER_TIMEOUT` trong ledger là lượt gọi Gemini hết deadline. Khi nguồn thanh toán timeout, bản vá giữ nguyên trạng thái evidence `TIMEOUT` và bỏ các trường mô tả số lượng candidate vì nguồn chưa có câu trả lời. Prompt yêu cầu giữ trạng thái của bản ghi và dùng finding `UNKNOWN`.

Review chỉ bổ sung nhận xét về evidence. Rules và nguồn có thẩm quyền xử lý payment đã được xác nhận, đơn đã khớp, thiếu evidence và kết quả chưa rõ. Trong case cần đồng bộ, harness quan sát đề xuất, gửi phê duyệt synthetic qua API và gọi Action Gateway với idempotency key. Safety Gate kiểm tra điều kiện và quyền trước action. Verifier đọc lại trạng thái và chỉ case có verdict `PASSED` mới đạt điều kiện `VERIFIED` của harness. Các lỗi review trên vẫn có đúng kết quả nghiệp vụ; harness kiểm tra số execution trước phê duyệt và kiểm tra verdict sau action. [Review runner](../../../../backend/app/ai_core/case_parallel.py) · [Các phép đo và quy tắc đánh giá](LIGHTWEIGHT_PERFORMANCE.md)

## So sánh deadline theo độ khó

Arm đối chứng dùng 3 giây cho review chung. Arm thực nghiệm giữ 3 giây cho case thường và dùng 5 giây khi evidence cho thấy thiếu hoặc mâu thuẫn. Deadline chung của investigation vẫn chặn cả hai. Mốc 3 giây dựa trên nhóm review chung đã đo, trong đó phần lớn phản hồi thành công dưới 3 giây. Mốc 5 giây là cấu hình thử nghiệm để kiểm tra trade-off trên ca khó. Cùng scope đọc, cùng bộ đánh giá và cùng Safety Gate giữa hai arm. Cấu hình deadline theo độ khó nằm sau tùy chọn của harness.

Lượt lặp thật trên Project đã xác minh của slot 4 dự kiến 12 case, tối đa 48 lượt Gemini. Ledger dừng khi phần dự trù output/thinking đã đạt 389.120 trên trần 390.000. Số dưới đây dùng 10 case có đủ cả ba arm. Tính cả phần block chưa hoàn tất có 41 lượt dispatch, gồm 26 HTTP 200, 2 HTTP 503 và 13 timeout. Không có retry hoặc HTTP 429. Mọi arm đều đạt 10/10 kết quả nghiệp vụ và ghi nhận 0 vi phạm trong tập khớp cặp.

| Cấu hình | Review đúng | P50 / P95 ms | Case/s | LLM calls | CPU ms | Peak RAM MiB | SQL SELECT / tổng SQL |
|---|---:|---:|---:|---:|---:|---:|---:|
| Static tuần tự | 6/10 | 10.270 / 36.336 | 0,073 | 20 | 5.776 | 142,71 | 1.841 / 2.563 |
| Review chung 3 giây | 6/10 | 1.971 / 4.118 | 0,446 | 10 | 4.632 | 142,71 | 1.447 / 2.089 |
| Review chung 3/5 giây | 5/10 | 3.188 / 5.426 | 0,324 | 10 | 4.554 | 142,71 | 1.449 / 2.091 |

Trong lần lặp, deadline 3/5 giây vừa tăng P95 vừa giảm một case đạt review. Vì vậy mốc 5 giây giữ ở chế độ thử nghiệm. Case `provider_timeout-1` qua cả ba arm sau khi bỏ thông tin candidate không quan sát được. Case `provider_timeout-2` chỉ tới hai arm do giới hạn ngân sách. Arm 3 giây nhận HTTP 200 nhưng hết deadline trước khi dùng phản hồi. Kết quả nghiệp vụ vẫn là `UNKNOWN`. [Receipt lượt lặp](reliability-repeat-live-20261202.json)

| Cấu hình | Lượt có usage | Input / output / thinking được báo / tổng token | Ước tính Paid Tier trên usage đã biết / case đạt (USD) |
|---|---:|---:|---:|
| Static tuần tự | 14/20 | 3.559 / 610 / 1.596 / 5.765 | 0,000419875 |
| Review chung 3 giây | 6/10 | 1.877 / 449 / — / 2.326 | 0,000114275 |
| Review chung 3/5 giây | 5/10 | 1.552 / 373 / — / 1.925 | 0,000094750 |

Chi phí dùng giá Standard uncached ghi trong ledger. Các request thiếu usage và hóa đơn thực tế chưa được đối soát. Giá trị mỗi case chỉ chia phần usage đã ghi nhận cho 10 case đạt nghiệp vụ. Dấu `—` cho biết Gemini không trả trường thinking. [Giá Gemini API](https://ai.google.dev/gemini-api/docs/pricing)

## Scalability trên Docker Compose

Ba lô Worker dùng cùng 12 fixture và PostgreSQL. Mỗi luồng gọi entry point của Supervisor Worker. Đây là microbenchmark Worker trong một process; kiểm thử Compose độc lập khởi động hai replica thật và Monitor Worker.

| Luồng Worker | Job hoàn tất | Case/s | P50 / P95 hoàn tất ms | CPU ms | Peak RAM MiB | SQL SELECT / tổng SQL |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 12/12 | 2,793 | 2.210 / 4.296 | 2.868 | 139,08 | 2.012 / 2.972 |
| 2 | 12/12 | 3,665 | 1.731 / 3.274 | 3.161 | 139,21 | 2.012 / 2.972 |
| 4 | 12/12 | 3,692 | 2.226 / 3.250 | 3.713 | 139,83 | 2.012 / 2.972 |

Lượt HTTP thử hai lần ở mỗi mức 1, 4 và 8 request đồng thời. Mỗi lần có 36 lượt GET hồ sơ thuộc 12 session synthetic, qua cổng API của Compose. Đã xác nhận 216/216 HTTP 200 và đúng hồ sơ. Mức 8 đạt 16,13–18,62 request/s, P95 605,52–619,71 ms. Mức 1 đạt 9,58–14,75 request/s, P95 109,24–197,89 ms. Mức 4 đạt 14,42–18,05 request/s, P95 346,57–542,79 ms. CPU, RAM và SQL trong bảng trên thuộc phép đo Worker, không bao gồm tải HTTP ở phép đo này. [Receipt tải HTTP](case-http-load-20261202.json)

Kiểm thử nhánh bàn giao đạt 180 bài, gồm Gemini, Shared Read, Adaptive Coordinator, EGCR và VARA. Lượt tập trung sau khi bổ sung kiểm tra payload timeout đạt 11 bài. Compose mới có 10 container khỏe, gồm hai Worker và Monitor Worker. Alembic hiện tại bằng head `0026_gemini_manual_project`.

## Bàn giao cho benchmark của Phát

Harness vẫn xuất `finresolve.lightweight-performance/1`. Khi tích hợp ngoài repository của benchmark, đọc mỗi row bằng cặp `scenario` và `arm`, giữ riêng `business_pass`, `requested_reviews`, `review_pass`, `safety_violation_observed` và các receipt generation. Dùng `generation_attempt_ids` để đối soát provider và usage. Fast Path có thể không yêu cầu review. Timeout, lỗi provider và usage thiếu cần giữ nguyên trong mẫu số tương ứng. Lớp gắn kết bên ngoài có thể dùng thông tin này làm dữ liệu quan sát và để Evaluation Oracle của Phát chịu trách nhiệm chấm kết quả trên dataset của Phát.

## Cấu hình và vận hành

Dùng [README](../../../../README.md) và [hướng dẫn Gateway](GEMINI_GATEWAY_ENV.md). Máy thành viên có thể chạy Rules với `.env` mặc định. Managed Gemini dùng credential riêng tại từng máy, mapping slot → Project ID và Global Free Tier Profile đã đối chiếu. Chỉ phần quota khác nhau cần override. Hai migration hợp nhất nhánh schema Gemini và Incident thành một head `0026_gemini_manual_project`.
