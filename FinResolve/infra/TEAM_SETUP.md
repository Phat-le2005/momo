# Cài đặt FinResolve và FinShop cho thành viên nhóm

Chạy trong WSL 2 trên Windows hoặc trên Linux. Cần Git, Docker Engine, Docker Compose v2.24.4 trở lên để đọc `!override`, Python 3.10 trở lên và curl. Lượt build đầu cần tải image, dependency và font của frontend. Với Windows Docker Desktop, bật WSL integration trước. Nếu chỉ có PowerShell, mở Ubuntu bằng `wsl` rồi chạy các lệnh Bash bên dưới. Dùng một Compose project và volume riêng cho mỗi profile.

## Clone và tạo cấu hình

```bash
git clone --branch feat/env-handoff-01 https://github.com/Phat-le2005/momo.git
cd momo/FinResolve/infra
test -e .env || cp .env.example .env
ENV_FILE="$PWD/.env"
python3 init_local_secrets.py --env-file "$ENV_FILE"
```

Có thể chọn một file private ở ngoài checkout bằng `ENV_FILE`. Sao chép template vào đúng file đó trước khi chạy init. Dùng shell mới nếu đang export các biến trùng tên. Compose ưu tiên biến shell hơn file. `preflight_env.py` phát hiện các override và chỉ báo tên biến. Đừng chép env vào thư mục build backend/frontend.

Init sinh bí mật DB, auth, delegation và Admin riêng cho môi trường. Lệnh có thể chạy lại và giữ các giá trị hợp lệ. Thông tin DB đang dùng giữ nguyên cả khi dùng `--rotate`. Giữ nguyên file private khi khởi động lại cùng volume. Để đổi mật khẩu DB trên volume đã có, phải cập nhật role PostgreSQL và cấu hình cùng đợt.

## Chọn profile và chạy

Các hàm dưới đây dùng chung một `ENV_FILE` được chọn. Khi thử profile khác, tạo một env mới từ template để giữ đúng cấu hình từng môi trường.

```bash
l() { docker compose -p finresolve-team-l --env-file "$ENV_FILE" -f docker-compose.yml "$@"; }
p() { docker compose -p finresolve-team-p --env-file "$ENV_FILE" -f docker-compose.yml \
  -f docker-compose.dual-provider.yml -f docker-compose.product-payment.yml "$@"; }
uoi() { docker compose -p finresolve-team-uoi --env-file "$ENV_FILE" -f docker-compose.yml \
  -f docker-compose.dual-provider.yml -f docker-compose.product-payment.yml \
  -f uoi01/docker-compose.yml "$@"; }
```

### L — Phát triển nội bộ

```bash
python3 preflight_env.py l --env-file "$ENV_FILE"
l config --quiet
l up -d --build --wait
l ps
curl -fsS http://localhost:8000/readyz
curl -fsS http://localhost:8100/api/v1/store/bootstrap | python3 -c 'import json,sys; print(json.load(sys.stdin)["payment_context"])'
```

FinResolve ở `http://localhost:3000`. FinShop ở `http://localhost:3100`. Mặc định dùng LOCAL_MOCK và DEMO_RULES, dữ liệu synthetic. Hai frontend trong template bind loopback. Đổi port nếu xung đột và cập nhật URL/CORS tương ứng ở cùng file. Profile L dành cho máy phát triển.

### P — Product Payment Sandbox trên loopback

Stripe cần `COMMERCE_STRIPE_ACCOUNT_ID`, `COMMERCE_STRIPE_SECRET_KEY` và hai cờ Checkout/Query của Stripe. Nếu có ZaloPay **Owned Sandbox**, đặt `COMMERCE_ZALOPAY_CREDENTIAL_SCOPE=OWNED_SANDBOX`, điền App ID, Key1, Key2 và bật hai cờ Checkout/Query của ZaloPay. Dùng merchant seed mặc định hoặc cấu hình cùng ID cho liên kết FinResolve, checkout và dữ liệu Commerce thực tế. Shared 2554 chỉ chạy theo [runbook cô lập](../docs/handoffs/zalopay-shared-integration/LOCAL_RUNBOOK.md).

```bash
python3 preflight_env.py p --env-file "$ENV_FILE"
p config --quiet
p up -d --build --wait
p ps
curl -fsS http://localhost:8001/readyz
curl -fsS http://localhost:8111/api/v1/store/bootstrap | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["payment_context"]); print([x["id"] for x in d["payment_methods"] if x["available"]])'
```

FinResolve ở `http://localhost:3001`, FinShop ở `http://localhost:3111`. Hai provider tắt thì checkout báo chưa có phương thức phù hợp và giữ giỏ hàng. Trang Return chỉ đọc kết quả backend. Query được công nhận qua API có xác thực hoặc callback được kiểm chữ ký. Giữ Refund, VNPAY và mock test API tắt ở profile này.

Để nhận Stripe callback local, đăng nhập Stripe CLI vào đúng Sandbox rồi forward `checkout.session.completed` tới `http://localhost:8111/api/v1/payments/stripe/webhook`. Chép signing secret của **listener đang chạy** vào `COMMERCE_STRIPE_WEBHOOK_SECRET`, dùng `CLI_FORWARDED`, bật `COMMERCE_STRIPE_CALLBACK_ENABLED` và recreate Commerce API/worker. Secret của Dashboard dùng cho HTTPS endpoint riêng. [Stripe về webhook signature](https://docs.stripe.com/webhooks/signature)

### UOI — Ba giao diện HTTPS

- Cấu hình ba hostname riêng trong `UOI_SHOP_HOST`, `UOI_MERCHANT_HOST`, `UOI_ADMIN_HOST`. Khi chạy thử local, dùng miền `.test` trỏ về loopback trong hosts của máy chạy trình duyệt. Dùng chứng chỉ có SAN đúng ba host và CA được trình duyệt tin cậy.
- Dùng TLS reverse proxy đã được phép. Nó kết thúc HTTPS ở cổng 443, giữ Host nguyên gốc và chuyển HTTP đến `127.0.0.1:8380` hoặc `UOI_INGRESS_PORT` đã chọn. Ingress chỉ bind loopback. Duy trì Admin trong mạng quản trị. Backend và PostgreSQL không cần publish.
- Tạo thư mục mẫu metrics ngoài checkout, điền đường dẫn của host Docker vào `UOI_HOST_METRICS_DIR`. Trên Linux/WSL, chạy collector bằng quyền có thể đọc Docker filesystem và ghi thư mục metrics. Lập lịch ngắn hơn 120 giây để dữ liệu còn mới.
- Nếu được phép nhận callback HTTPS, đặt hostname thứ tư trong `UOI_CALLBACK_HOST` và bật `UOI_CALLBACK_GATEWAY_ENABLED`. Bật từng cờ provider riêng. Stripe UOI dùng `SANDBOX_HTTPS` và signing secret từ Dashboard của đúng endpoint `https://<callback-host>/api/v1/payments/stripe/webhook`. Với Owned ZaloPay, điền `COMMERCE_ZALOPAY_CALLBACK_URL=https://<callback-host>/api/v1/payments/zalopay/callback`. Khi chưa có đích và secret phù hợp, giữ callback tắt. Return và đọc trạng thái vẫn đi qua shop host khi provider hoạt động.

```bash
python3 preflight_env.py uoi --env-file "$ENV_FILE"
uoi config --quiet
uoi up -d --build --wait
uoi ps
uoi exec -T api alembic current
uoi exec -T commerce-api alembic current
uoi exec -T api python -m app.product_operations.cli install MERCHANT_FINSHOP_01 CSESS_FINSHOP_DEFAULT_01 1 --days 30 --max-cases 100
# Chạy từ host Linux, dùng thư mục đã khai báo trong env.
python3 uoi01/collect_host.py --mount "$(docker info --format '{{.DockerRootDir}}')" --output-dir "$UOI_METRICS_DIR"
```

Trước lệnh collector, đặt `UOI_METRICS_DIR` bằng đường dẫn thư mục metrics đã nhập trong env. Lệnh install ví dụ áp dụng đúng ba giá trị seed. Với môi trường đã có dữ liệu, dùng merchant, session và epoch hiện hành đã xác thực. Mở `https://<shop-host>/edge-healthz` (204) và `/api/v1/store/bootstrap` (200). Mở `https://<merchant-host>/merchant` để dùng tài khoản Merchant đã cấp. Admin ở `https://<admin-host>/platform`, tên đăng nhập `platform`, mật khẩu là giá trị riêng từ `UOI_PLATFORM_PASSWORD`. [Runbook UOI](../docs/handoffs/uoi01/DEPLOY_RUNBOOK.md)

## Dừng và rollback

Dùng `l stop`, `p stop` hoặc `uoi stop` đúng project. Giữ volume và env tương ứng. Khi cần quay lui, chọn lại image/commit đã nghiệm thu và cấu hình tương thích của chính môi trường. Chỉ thử hạ schema trên bản sao đã kiểm chứng. Giữ hai database tách biệt, cùng các receipt private và lịch sử xử lý.


## Thanh toán demo Stripe và ZaloPay Shared

Dùng profile UOI với project và volume mới cho dữ liệu mô phỏng. Đặt `COMMERCE_POSTGRES_DB=finshop_payment_demo` trước khi khởi động. Đặt
`COMMERCE_PAYMENT_PRODUCT_DEMO_ENABLED=true`, sinh mật khẩu riêng bằng init,
và cấp cho thành viên hoặc giám khảo đã được thông báo. Tên đăng nhập trình
diễn là `demo`. Mật khẩu xác thực ở shop edge và Commerce API. Merchant và
Admin vẫn dùng cơ chế riêng. Stripe callback không đi qua đăng nhập demo.

Với ZaloPay 2554, đặt `COMMERCE_ZALOPAY_CREDENTIAL_SCOPE=SHARED_SANDBOX`,
điền bộ trial vào App ID/Key1/Key2, bật Checkout và Query. Giữ Callback tắt,
để trống callback URL. API xác minh bộ trial bằng fingerprint. Key2 chỉ là
dữ liệu cấu hình. Giữ đúng merchant/session seed và epoch đã cấp cho profile.

Target release EC2 có thể dùng cấu hình Nginx host từ PR #19 cộng delta trong
handoff PPF. Giữ admin riêng, chỉ bật tuyến payment chính xác đã được phê duyệt
và giữ database/Commerce API bind loopback. Chạy preflight và smoke của hạ
tầng trên bản đã ghép trước khi kiểm tra Stripe Dashboard.
