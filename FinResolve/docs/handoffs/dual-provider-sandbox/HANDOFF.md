# Stripe Sandbox và ZaloPay Sandbox

Cả hai provider đã được tích hợp vào MiniStore và luồng đọc của FinResolve. Stripe đã tạo Checkout, nhận thanh toán test có chữ ký qua CLI và xác minh kết quả từ ledger. ZaloPay đã qua kiểm thử fixture và cần app riêng để nghiệm thu live.

| Provider | Offline | Live |
|---|---|---|
| Stripe | Hosted Checkout, Query, signed webhook và đồng bộ đơn đã kiểm tra | `VERIFIED` · Hai giao dịch test 274.000 VND riêng biệt xác minh signed webhook và Merchant Query khi listener tắt. [Stripe live](./STRIPE_LIVE_ACCEPTANCE.md) |
| ZaloPay | Gateway v2 Create, Query, callback và giao dịch đến muộn đã kiểm tra | `BLOCKED` · Cần AppID, Key1 và Key2 của app Sandbox riêng |

Nhánh review là `feat/dual-provider-sandbox`, bắt đầu từ main `d2ffc560001e7fa2a9a1bab2650451b0c275034a`. [evidence.json](./evidence.json) lưu snapshot ban đầu. [Stripe live](./STRIPE_LIVE_ACCEPTANCE.md) bổ sung nghiệm thu với hợp đồng API đã sửa. [GitHub Actions](https://github.com/Phat-le2005/momo/actions?query=branch%3Afeat%2Fdual-provider-sandbox)

MiniStore chỉ đồng bộ đơn và tồn kho sau khi ledger xác minh nguồn, binding, số tiền và trạng thái. Guardian và Agent đọc bằng chứng theo merchant, session và epoch. Khi có dấu hiệu lệch trạng thái của giao dịch external, Guardian chuyển sang review. Chính sách vẫn là căn cứ tư vấn và được chọn theo provider từ dữ liệu máy chủ.

Cấu hình mặc định giữ LOCAL_MOCK. Profile VNPAY Limited giữ nguyên đường PAY/IPN/Return và các cờ QueryDR/Refund. Hai provider mới mặc định tắt. Cả hai provider chỉ dành cho Sandbox.

- [Ma trận khả năng](./CAPABILITY_MATRIX.md) và [kết quả probe](./PROBE_RESULTS.md)
- [Quyết định kỹ thuật](./ARCHITECTURE_DECISIONS.md) và [ma trận nghiệm thu](./ACCEPTANCE_MATRIX.md)
- [Chạy local](./LOCAL_RUNBOOK.md) và [các điều kiện còn thiếu](./REMAINING_BLOCKERS.md)
- [Bản sửa sau review độc lập](./LIFECYCLE_REVIEW.md)
