# PRPE-01 · Hồ sơ thanh toán và chạy thử

| Hồ sơ | Điểm vào | Nguồn và quyền |
|---|---|---|
| L | Compose mặc định, project thử nghiệm riêng | LOCAL_MOCK, dữ liệu nội bộ, cơ chế kiểm thử hiện hữu |
| P | Compose mặc định + dual-provider + product-payment | Sandbox sở hữu. Stripe hoặc ZaloPay hiện khi checkout và truy vấn có binding cho đúng merchant. |
| Z | Compose ZaloPay Shared độc lập, chỉ loopback | ZaloPay dùng chung, kết quả cho đơn thử nghiệm theo phạm vi hiện hữu. |

P có thể chạy với cả hai cổng tắt. Trang thanh toán giải thích khi chưa có phương thức khả dụng và giữ giỏ hàng. Một phương thức được hiển thị khi cấu hình cục bộ đủ điều kiện. Khả năng kết nối và kết quả giao dịch phải được nghiệm thu riêng. Checkout cũ có thể đọc lại theo cùng khóa idempotency. Muốn tiếp tục một lần tạo phiên đang dở, dùng đường tiếp tục đã có sau khi server kiểm tra khả dụng và quyền sở hữu đơn.

## Chạy P trên loopback

Từ `FinResolve/infra`, tạo tệp cấu hình ngoài repository với quyền truy cập hạn chế. Dùng thông tin khởi tạo cục bộ theo runbook hiện có và giữ riêng project, database, private receipts, origin và key. Cấu hình tên cho provider trong tệp private bằng các trường đã có ở `docker-compose.dual-provider.yml`.

```bash
dc() {
  docker compose -p finresolve-prpe01-product-local --env-file "$PRPE01_PRIVATE_ENV" \
    -f docker-compose.yml -f docker-compose.dual-provider.yml \
    -f docker-compose.product-payment.yml "$@"
}
dc config --quiet
dc up --build -d --wait
dc ps
```

FinResolve ở `http://localhost:3001`, FinShop ở `http://localhost:3111`. Kiểm tra health từ cùng mạng và đọc `/api/v1/store/bootstrap` để xác nhận `PRODUCT_TEST`, nguồn SANDBOX, danh sách khả dụng và `customer_test_controls=false`. Kiểm tra hai process Commerce bằng cùng một phép chiếu không chứa khóa.

```bash
for service in commerce-api commerce-worker; do
  dc exec -T "$service" python -c '
from app.payments.registry import list_payment_methods, payment_context
from app.services.seed import DEFAULT_MERCHANT_ID
print(payment_context())
print([(m["id"], m["available"], m["credential_scope"]) for m in list_payment_methods(DEFAULT_MERCHANT_ID)])
'
done
```

Project fixture dùng Docker network nội bộ và bỏ publish cổng, nên kể cả khi adapter HTTP fixture nhận yêu cầu thì container vẫn bị chặn egress. Lane Z dùng `docker-compose.zalopay-shared.yml` độc lập. Các khóa hoặc ID ràng buộc chỉ được nhập vào tệp private. ZaloPay Owned cần App ID và hai khóa Sandbox riêng được cấp cho nhóm. [ZaloPay Shared local runbook](../zalopay-shared-integration/LOCAL_RUNBOOK.md)

## Trước một lượt nghiệm thu được cấp quyền

1. Kiểm tra account/app test thuộc đúng merchant bằng kênh nhà cung cấp, nguồn API/worker trùng nhau và không có quyền hoàn tiền.
2. Chốt phạm vi checkout, query/callback, quota và SHA. Kiểm tra return URL, TLS, cookie, CORS và host/path allowlist bằng cấu hình mục tiêu. Kiểm tra trực tiếp DB, admin, test mutation và service routes bị từ chối ở vòng ngoài. Stripe CLI forward chỉ chứng minh transport CLI.
3. Dùng một lượt thành công và tối đa một lượt đối chứng đã được cấp phép. Đọc lại đúng reference, số tiền và trạng thái từ nguồn. Kiểm tra một ledger event, tồn kho một lần, order đồng bộ và FinResolve đọc đúng quyền. Return chỉ đọc.
4. Ghi receipt đã lọc, không lưu URL đã ký, khóa hoặc payload thẻ. Chỉ dùng ZaloPay Owned khi có bộ thông tin Sandbox riêng. Giữ Shared độc lập. [Stripe testing](https://docs.stripe.com/testing) · [Stripe fulfillment](https://docs.stripe.com/checkout/fulfillment?ui=full-page) · [ZaloPay Query Order](https://docs.zalopay.vn/vi/docs/specs/order-query/)

## Rollback

Dừng đúng project vừa kiểm tra bằng `dc stop`. Bỏ overlay P hoặc dùng lại image và env đã pin cho hệ thống trước đó sau khi owner chọn scope. Giữ volumes, đơn cũ và lịch sử thanh toán. Việc quay lại L phải dùng project và nguồn nội bộ riêng. PRPE-01 không triển khai public.
