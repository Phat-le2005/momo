# PPF-01 — Bàn giao thanh toán demo

**Ready cho review offline. Nghiệm thu live còn mở.** Candidate kế thừa ENV-HANDOFF-01 tại `efedb907`. Checkout sản phẩm dùng cùng registry, durable intent, adapter, ledger và Commerce Worker cho Stripe và ZaloPay. Giữ profile Stripe-only, provider-off, LOCAL_MOCK và ZaloPay Shared loopback. [Issue #18](https://github.com/Phat-le2005/momo/issues/18)

## Điều kiện chạy demo hai provider

- Chỉ dùng project, database `finshop_payment_demo` và volume mới cho dữ liệu mô phỏng. Bật `COMMERCE_PAYMENT_PRODUCT_DEMO_ENABLED=true` rồi tạo mật khẩu riêng bằng init. Cấp tài khoản `demo` cho đội và giám khảo đã được thông báo. Luồng đặt đơn tự dùng người nhận và địa chỉ mẫu. Backend kiểm quota tối đa bốn đơn mỗi khách và 40 đơn mỗi Commerce session/epoch. Merchant giữ quyền riêng và demo không chuyển sang giao hàng.
- ZaloPay dùng App 2554, giữ scope Shared trên lịch sử. Key2 công khai không có quyền xác thực callback. Kết quả Query hợp lệ có thể cập nhật đơn mô phỏng và tồn kho một lần. Read model giữ `authority_verified=false`, `authoritative_success=false`; không gửi event Shared vào trusted outbox.
- Worker dùng cửa sổ theo thời hạn gốc, một checkpoint khoảng mỗi phút, độ lệch xác định theo reference 0–5 giây, tối thiểu 60 giây giữa hai lần gọi của một payment. Nhánh demo có tối đa 19 checkpoint gồm mốc hết hạn và các mốc sau hết hạn 1, 5, 30 và 120 phút. PostgreSQL cấp suất tối đa 12 lượt Query Shared trong cửa sổ 60 giây trên database demo. Browser chỉ đọc ledger. Fixture tại phút thứ hai ghi một lần Create và một lần Query, đơn đồng bộ một lần. Đây là kết quả đồng hồ giả lập. [Hướng dẫn Query ZaloPay](https://docs.zalopay.vn/vi/docs/guides/payment-acceptance/payment-gateway/intro/)
- Stripe xác minh signature, phiên bản sự kiện, tài khoản, đối chiếu Checkout Session và PaymentIntent trước mutation. Signed event sai reference trả 404. UOI dành 30 giây từ gateway đến API và 35 giây từ ingress cho route Stripe. Quan sát Query và webhook trên cùng đơn không tạo thêm business effect. [Stripe webhooks](https://docs.stripe.com/webhooks)

## Ghép EC2 qua PR #19

PR #19 chuyển sang Nginx trên host. Đã kiểm tra candidate gốc `caaa9ffe` và phiên bản Stripe-only `6e3371ef`. Gói local có `EC2_PPF01_6e3371e.patch`, chứa toàn bộ delta cần áp dụng **trên SHA 6e3371ef**, gồm thay đổi đã ghép với code Stripe-only, template và Compose production, Nginx, preflight, smoke và edge probe. Áp dụng bản patch này một lần trên worktree sạch sau khi xác nhận SHA. Cấu hình Stripe-only tiếp tục dùng mặc định. Khi bật demo, runtime phát cả hai phương thức và build args loại bỏ cờ chỉ hiển thị Stripe. Không chép thủ công riêng một phần patch hoặc áp nó sau khi đã merge các commit PPF. [PR #19](https://github.com/Phat-le2005/momo/pull/19)

Trên bản thử offline, preflight và 11 kiểm tra Nginx qua TLS cục bộ đạt, gồm chỉ nhận POST đúng path, chặn host/path khác, giữ raw body và signature, và xác thực shop riêng. Đã chạy suite Commerce trên cây ghép. Smoke script đã kiểm cú pháp; chưa chạy smoke trên máy EC2 hay chứng minh chain public của payment host.

## Điều kiện mở nghiệm thu live

1. Quản trị Cloudflare cấu hình DNS cho payment host trên edge đã duyệt và cài TLS có SAN cho hostname. Đích duy nhất là `https://payment.finresolve.online/api/v1/payments/stripe/webhook`. Giữ Commerce API loopback và callback không có login wall hoặc redirect. Kiểm tra HTTPS bằng xác minh CA và POST thiếu chữ ký phải bị từ chối.
2. Trong đúng Stripe Sandbox, tạo snapshot event destination thuộc Your account cho `checkout.session.completed`. Chọn phiên bản hỗ trợ `2026-09-30.endive` hoặc `2026-11-18.endive` nếu Dashboard có. Nhập secret riêng của endpoint vào môi trường được cấp phép. Secret listener Stripe CLI chỉ dùng cho test loopback.
3. Chủ deployment duyệt bản ghép, cập nhật ENV và chạy smoke. Tạo một checkout Stripe thật trong Sandbox, lưu bằng chứng delivery 2xx từ Dashboard, `STRIPE_WEBHOOK`, `signature_verified=true`, đồng bộ ledger và tồn kho một lần, rồi resend đúng event. Nghiệm thu Query fallback bằng fixture kiểm soát callback hoặc lượt test cô lập đã được duyệt.
4. Nghiệm thu ZaloPay 2554 bằng công cụ test do nhà cung cấp công bố. Ghi nhận lượt paid và control, đếm Query và đo từ thời điểm hoàn tất thanh toán đến lúc Worker ghi kết quả. Đọc lại hai provider qua Merchant và FinResolve. Không diễn giải số liệu mô phỏng thành doanh thu thực.

Khi đổi binding, xử lý các order đang chờ bằng cấu hình gốc trước khi đổi. Nếu credential gốc không còn, giữ trạng thái cần đối soát. Khi rollback, dùng image/tag và env của profile đã duyệt, giữ nguyên các volume và lịch sử nghiệp vụ.

[Ma trận nghiệm thu](ACCEPTANCE.json) · [Setup từ clone sạch](../../../infra/TEAM_SETUP.md)
