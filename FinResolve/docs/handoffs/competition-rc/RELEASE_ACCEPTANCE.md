# Release acceptance

## Bằng chứng tại máy local

- 55 test tập trung qua trên PostgreSQL 17 cô lập. Tập test gồm Policy Intelligence và public projection, guard refund/transaction reference, session/quota, approval digest, binding/session lock và Incident Taskforce. Hai ca kiểm bổ sung sau đó qua, gồm fail-closed khi thiếu ref bị cách ly và xác minh 12 Case độc lập.
- Chạy Bash mô phỏng tiến trình trước `tee` thoát 23, pipeline truyền đúng 23. Playwright dùng role heading cho tiêu đề giao dịch, giữ kiểm tra tab và mọi bước cũ.
- Overlay RC qua `docker compose config --quiet` và `nginx -t`. Hai hostname test loopback trả homepage, Policy Center, health và guest demo. FinResolve tạo guest 201 và chạy payment-sync synthetic 201. FinShop bootstrap 200, tạo guest 201. Case anonymous trả 401; route operator, service, merchant/IPN và mock-pay bị chặn ở edge. Request lớn hơn 1 MiB trả 413. Docker chỉ publish ingress loopback.
- Chromium guest qua kho policy trên ingress local, gồm ref lịch sử. Smoke FinShop tạo checkout LOCAL_MOCK và lưu `PENDING_PAYMENT`. Lượt A có kiểm soát trên stack riêng ghi `FINRESOLVE_RECOVERY_COMMAND`, `COMMAND_EXECUTION_VERIFIED` và đơn `CONFIRMED`.
- Lượt CI đầu với `pipefail` phát hiện Playground thiếu mục hướng dẫn bảo mật đã bị bỏ từ `a5a080b`. Khôi phục mục hướng dẫn và dùng storefront origin từ bootstrap. Bài Playwright vẫn kiểm phần bảo mật trước và sau reload. [Lượt phát hiện](https://github.com/Phat-le2005/momo/actions/runs/46292338235)
- Type, lint, Chromium và workflow tích hợp được ghi theo SHA của nhánh review. [GitHub Actions](https://github.com/Phat-le2005/momo/actions?query=branch%3Afeat%2Fpublic-policy-center)

## Ba luồng sản phẩm

| Luồng | Bằng chứng | Giới hạn |
|---|---|---|
| A · Anomaly đến verified resolution | Suite Guardian kiểm causal protocol, authoritative order/payment, recovery command và hậu điều kiện. Hai lock regressions chạy trên PostgreSQL thật. | Fixture `LOCAL_MOCK`; phân biệt causal attribution trong artifact runtime với outcome do Commerce Worker. |
| B · Refund complaint | Regression từ chối amount vượt số dư và requested ref lệch; pending/unknown và approval digest vẫn thuộc guard cũ. Ba bản cần hiệu chỉnh không trả về từ `get_policy`. | Suite synthetic. Không có lần gọi payment provider hoặc refund thật. |
| C · Incident nhiều Case | Suite Incident gom 12 Case theo bằng chứng nguyên nhân và loại lookalike. Sau Case đầu, 11 Case vẫn NEW. Sau đó mỗi Case còn lại đi qua investigate, approval, execute và verifier của chính nó. PostgreSQL lưu đúng 12 hậu điều kiện PASSED. | Fixture synthetic ở `DEMO_RULES`. |

Lịch sử nguồn và citation dùng chung ba bề mặt Case, Agent Console và Incident Detail. Lượt public Internet và live Gemini vẫn `NOT_VERIFIED`.
