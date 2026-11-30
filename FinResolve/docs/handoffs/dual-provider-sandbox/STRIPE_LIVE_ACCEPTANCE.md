# Stripe Sandbox live

Nghiệm thu ngày 30/11/2026 trên code `f9ee0383bb43a2d3f939de7ae543e588eed72ef0`, project riêng `finresolve-dual-provider`, Docker PostgreSQL riêng và Stripe Sandbox do nhóm sở hữu. Public route vẫn chưa nghiệm thu. [Bằng chứng đã lược thông tin](./stripe-live-evidence.json)

## HTTP 400 đã xác định nguyên nhân

Hai request dùng **cùng credential CLI, cùng tài khoản và cùng API version `2026-09-30.endive`**. Field `payment_method_types[]=card` trả 400. Thay đúng field bằng `allowed_payment_method_types[]=card` trả 200 và tạo test Session 104.000 VND. Khóa Sandbox mới cũng trả Account HTTP 200 và Checkout HTTP 200. Trường request cũ bị loại từ phiên bản Stripe này. Kết luận G0 về quyền Checkout card của tài khoản đã được cập nhật. [Đối chứng](./PROBE_RESULTS.md) · [Stripe về HTTP 400](https://support.stripe.com/questions/fix-the-payment-method-types-error) · [Checkout API](https://docs.stripe.com/api/checkout/sessions/create)

## Hai lần thanh toán test 274.000 VND

| | WEBHOOK-274K | QUERY-274K |
|---|---|---|
| Stripe Checkout | MiniStore HTTP 201, Session test gắn exact attempt | MiniStore HTTP 201, Session test gắn exact attempt |
| Stripe read-back trên cùng attempt | Session `complete / paid`, PaymentIntent `succeeded`, `amount_received=274000`, cả hai HTTP 200 | Cùng kết quả, kiểm chứng qua Stripe HTTP trước khi gọi Merchant Query |
| Đường ghi nhận payment | CLI chuyển `checkout.session.completed`, snapshot `2026-11-18.endive`, endpoint HTTP 204 | Listener và Commerce Worker dừng. `POST /api/v1/merchant/payments/{payment_id}/observe` HTTP 200 sau checkpoint 5 phút |
| Nguồn đã lưu | `STRIPE_CLI_WEBHOOK`, `SIGNED_CALLBACK`, `signature_verified=true` | `STRIPE_QUERY`, `AUTHENTICATED_PROVIDER_API`, `signature_verified=false`, authority verified |
| Inbox, query và sự kiện | Một signed inbox record, một `PAYMENT_SUCCEEDED`, zero query attempts | Zero inbox records, một `hosted-query` HTTP 200 `PAID`, một `PAYMENT_SUCCEEDED` |
| Đơn và tồn kho | `CONFIRMED`, reservation `CONFIRMED`. Trang Return trả đúng nhãn Sandbox cho khách gốc | Ngay sau Query, payment `SUCCEEDED` và đơn còn `PENDING_PAYMENT`. Bật lại Commerce Worker làm đơn `CONFIRMED`, version 1 → 2, on-hand 17 → 16, reserved 1 → 0 |
| FinResolve | HTTP read tool đọc `SUCCEEDED` và signed provenance | HTTP read tool đọc `SUCCEEDED`, đúng nguồn Query và phương thức xác minh. Capability tổng hợp thấy cả hai nguồn trên hai payment |

## Attribution và kiểm tra hardening

- **Merchant-triggered Query · LIVE VERIFIED.** Worker dừng tại lúc gửi và lúc đọc DB sau request. Lần Query ghi lúc 09:21:25 UTC, checkpoint đầu 09:21:22 UTC. Khi bật Worker lại, số lượt Query vẫn là một. Commerce Worker thực hiện bước đồng bộ đơn và kho.
- **Worker-triggered Query · OFFLINE VERIFIED.** Fixture gọi chính `reconcile_hosted_payments` tại checkpoint muộn của Stripe sau khi ngân sách cũ đã hết. Ledger nhận nguồn Query và đơn đã hủy giữ nguyên. Lượt live ở trên kiểm chứng riêng Worker đồng bộ đơn sau Merchant Query.
- **Agent-triggered Query · NOT IMPLEMENTED.** FinResolve chỉ đọc bằng chứng đã lưu qua connector được cấp scope. Kết quả live xác nhận read-back và Commerce Worker sync. Guardian autonomous recovery chưa được kiểm chứng trong hai lượt này.
- **Lịch và giữ kho.** Stripe có checkpoint phút 5, 20, 35, 40, 65. Lượt live thứ hai chứng minh checkpoint đầu, Checkout TTL 2.100 giây và reservation lâu hơn provider expiry hơn 180 giây. Fixture kiểm tra các mốc sau expiry, attempt cũ đã cạn lượt và thanh toán muộn sau khi kho đã nhả.
- **Callback đến sau Query · OFFLINE VERIFIED, LIVE NOT VERIFIED.** Stripe CLI resend cần webhook endpoint đã đăng ký. Trong lượt Query, listener đã tắt và stack dùng loopback. Hai regression fixture Stripe/ZaloPay xác nhận Query trước, callback ký hợp lệ sau, replay không tạo thêm hiệu ứng, cả hai nguồn còn đọc được trên cùng payment và nguồn chính giữ nguyên. [Stripe về resend](https://docs.stripe.com/webhooks#manual-retries)

Regression tập trung qua **16 test backend PostgreSQL** và **4 test formatter frontend**, Ruff, ESLint và TypeScript. Bộ test Stripe được kiểm lại sau khi bổ sung phép thử Worker ở checkpoint muộn. LOCAL_MOCK, VNPAY Limited và ZaloPay adapter giữ nguyên. Refund vẫn tắt. Credential, URL Checkout có chữ ký, session token và định danh provider đầy đủ được giữ ngoài repo.
