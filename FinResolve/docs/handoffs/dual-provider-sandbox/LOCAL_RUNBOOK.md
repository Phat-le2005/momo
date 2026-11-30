# Chạy local

Dùng Docker Compose từ 2.24.4 để đọc `!override`. Tạo file env riêng từ `FinResolve/infra/.env.example`, đặt ngoài repo và nhập giá trị bí mật bằng công cụ quản lý secret hoặc editor cục bộ. Dùng port và tên project riêng để tách dữ liệu khỏi Competition.

```bash
docker compose -p finresolve-dual-provider --env-file "$DUAL_ENV" \
  -f FinResolve/infra/docker-compose.yml -f FinResolve/infra/docker-compose.dual-provider.yml config --quiet

docker compose -p finresolve-dual-provider --env-file "$DUAL_ENV" \
  -f FinResolve/infra/docker-compose.yml -f FinResolve/infra/docker-compose.dual-provider.yml up -d --build
```

FinResolve mở ở `http://localhost:3001`, FinShop `http://localhost:3111` và Commerce API `http://localhost:8111`. Dùng `stop` hoặc `down` với cùng project khi cần giữ volume. Tránh in cấu hình Compose đầy đủ hoặc truyền secret qua tham số dòng lệnh.

## Stripe

1. Owner claim Sandbox qua hồ sơ CLI riêng hoặc sử dụng Stripe Sandbox do nhóm sở hữu có quyền card. Kiểm tra thông tin Sandbox, `GET /v1/account`, key test và API version được pin.
2. Đặt `COMMERCE_STRIPE_ACCOUNT_ID`, `COMMERCE_STRIPE_SECRET_KEY` và bật `COMMERCE_STRIPE_CHECKOUT_ENABLED` cùng `COMMERCE_STRIPE_QUERY_ENABLED`. Dùng duy nhất phương tiện thanh toán test do Stripe công bố.
3. Tạo checkout từ FinShop. Trước khi bật callback, kiểm tra Query của cùng một payment từ Merchant. Xem payment, history, inventory và Guardian sau khi đồng bộ.
4. Để kiểm tra callback, dùng Stripe CLI trên cùng Sandbox, lọc `checkout.session.completed` và forward đến `http://localhost:8111/api/v1/payments/stripe/webhook`. HTTP client pin ở `2026-09-30.endive`. Callback chấp nhận hai snapshot version đã kiểm tra `2026-09-30.endive` và `2026-11-18.endive`; listener CLI thực tế dùng bản thứ hai. Lưu signing secret của chính listener vào `COMMERCE_STRIPE_WEBHOOK_SECRET` một cách riêng tư. Đặt `COMMERCE_STRIPE_CALLBACK_TRANSPORT=CLI_FORWARDED`, rồi bật `COMMERCE_STRIPE_CALLBACK_ENABLED`. [Stripe CLI](https://docs.stripe.com/cli#listen)

## ZaloPay

1. Owner lấy app Sandbox Gateway v2 riêng và phương tiện thanh toán Sandbox từ ZaloPay. Đặt `COMMERCE_ZALOPAY_CREDENTIAL_SCOPE=OWNED_SANDBOX`, `COMMERCE_ZALOPAY_APP_ID`, `COMMERCE_ZALOPAY_KEY1`, `COMMERCE_ZALOPAY_KEY2`.
2. Bật `COMMERCE_ZALOPAY_CHECKOUT_ENABLED` và `COMMERCE_ZALOPAY_QUERY_ENABLED`. Tạo một attempt, kiểm tra trang hosted sử dụng ví Sandbox, thanh toán bằng phương tiện test và Query cùng attempt từ phút 15. Ledger ghi riêng bằng chứng API.
3. Callback HTTPS cần phê duyệt riêng. Sau khi được phép, dùng hostname dành riêng trong `COMMERCE_HOSTED_CALLBACK_GATEWAY_HOST`, đặt `COMMERCE_ZALOPAY_CALLBACK_URL` có đường dẫn `/api/v1/payments/zalopay/callback` và bật `COMMERCE_ZALOPAY_CALLBACK_ENABLED`. Chỉ route callback vào gateway hạn chế, bảo toàn raw JSON. Overlay local giữ gateway tắt. [ZaloPay Callback API](https://docs.zalopay.vn/docs/specs/callback-api/)
