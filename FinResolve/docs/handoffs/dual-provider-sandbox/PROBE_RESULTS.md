# G0 độc lập

## Stripe

Stripe CLI chính thức `1.55.15` được cài riêng ngoài repository. CLI tạo một claimable Sandbox bằng chế độ non-interactive. Hồ sơ, thông tin claim và khóa được giữ riêng. Ngày hết hạn công bố cho Sandbox này là 06/12/2026.

| Gọi trực tiếp | Kết quả đã lọc |
|---|---|
| GET `/v1/account` | HTTP 200, account khớp hồ sơ, test-key prefix hợp lệ |
| POST `/v1/checkout/sessions` · VND 104.000, card | HTTP 400, `invalid_request_error`, trường `payment_method_types` |
| GET `/v1/payment_method_configurations` | HTTP 200, cấu hình card active, available và preference bật |
| POST cùng hợp đồng với `payment_method_types[]` | HTTP 400 ở cùng trường. Phản hồi đề cập hạn chế card của Sandbox chưa claim |

Bốn request API quan sát được, cộng một lần chạy CLI provisioning. Cả hai POST đều không tạo Session nên không có Session để Query hoặc đối chiếu callback. Phản hồi và đối chứng nghiêng về hạn chế checkout của Sandbox chưa claim. G0 không xác minh giao dịch hoặc callback. API request được pin ở `2026-09-30.endive`. [Claimable Sandboxes](https://stripe.dev/blog/claimable-sandboxes-frictionless-stripe-accounts-for-agents) · [Checkout Sessions](https://docs.stripe.com/api/checkout/sessions/create)

## ZaloPay

Không tìm thấy bộ thông tin Sandbox riêng được cấp quyền trong cấu hình có thể sử dụng. Số request live là **0**. G0 dừng ở bước xác minh app và tiếp tục triển khai offline dựa trên hợp đồng v2. Chưa có bằng chứng Create, Query hoặc callback từ provider. [Gateway](https://docs.zalopay.vn/docs/guides/payment-acceptance/payment-gateway/intro/) · [Create Order](https://docs.zalopay.vn/docs/specs/order-create/) · [Query Order](https://docs.zalopay.vn/docs/specs/order-query/)

Validator của gói bàn giao đọc đủ 63 ca và xác minh 4 vector chữ ký tổng hợp. Test adapter chạy lại bốn vector trong CI path. Chữ ký Stripe trong vector gốc dùng để đối chiếu HMAC byte-for-byte. Test cho schema sự kiện và API version dùng fixture riêng.
