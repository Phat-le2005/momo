# G0 độc lập

## Stripe

Stripe CLI chính thức `1.55.15` được cài riêng ngoài repository. CLI tạo một claimable Sandbox bằng chế độ non-interactive. Hồ sơ, thông tin claim và khóa được giữ riêng. Ngày hết hạn công bố cho Sandbox này là 06/12/2026.

| Gọi trực tiếp | Kết quả đã lọc |
|---|---|
| GET `/v1/account` | HTTP 200, account khớp hồ sơ, test-key prefix hợp lệ |
| POST `/v1/checkout/sessions` · VND 104.000, card | HTTP 400, `invalid_request_error`, trường `payment_method_types` |
| GET `/v1/payment_method_configurations` | HTTP 200, cấu hình card active, available và preference bật |
| POST cùng hợp đồng với `payment_method_types[]` | HTTP 400 ở cùng trường |

Bốn request API được ghi ở G0, cộng một lần chạy CLI provisioning. Hai POST đều không tạo Session. Kết luận G0 về quyền card được thay thế bằng đối chứng trên cùng credential sau khi owner claim Sandbox.

| Đối chứng với cùng credential CLI và API `2026-09-30.endive` | Kết quả |
|---|---|
| `payment_method_types[]=card` | HTTP 400, `invalid_request_error`, trường `payment_method_types` |
| `allowed_payment_method_types[]=card` | HTTP 200, Session test, 104.000 VND, card, binding khớp |

Stripe đã loại trường request `payment_method_types` từ `2026-09-30.endive`. `allowed_payment_method_types` lọc những phương thức mà Stripe xét đủ điều kiện. `payment_method_types` vẫn có thể xuất hiện ở response. Với khóa test mới của cùng tài khoản, Account API và Checkout 104.000 VND cũng trả 200. Các phép thử tạo Session 104.000 VND chưa thực hiện thanh toán. [Giải thích HTTP 400](https://support.stripe.com/questions/fix-the-payment-method-types-error) · [Checkout Sessions](https://docs.stripe.com/api/checkout/sessions/create)

## ZaloPay

Không tìm thấy bộ thông tin Sandbox riêng được cấp quyền trong cấu hình có thể sử dụng. Số request live là **0**. G0 dừng ở bước xác minh app và tiếp tục triển khai offline dựa trên hợp đồng v2. Chưa có bằng chứng Create, Query hoặc callback từ provider. [Gateway](https://docs.zalopay.vn/docs/guides/payment-acceptance/payment-gateway/intro/) · [Create Order](https://docs.zalopay.vn/docs/specs/order-create/) · [Query Order](https://docs.zalopay.vn/docs/specs/order-query/)

Validator của gói bàn giao đọc đủ 63 ca và xác minh 4 vector chữ ký tổng hợp. Test adapter chạy lại bốn vector trong CI path. Chữ ký Stripe trong vector gốc dùng để đối chiếu HMAC byte-for-byte. Test cho schema sự kiện và API version dùng fixture riêng.
