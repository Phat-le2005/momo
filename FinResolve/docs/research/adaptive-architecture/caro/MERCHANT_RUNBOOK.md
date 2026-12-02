# Chạy thử CARO trong môi trường cô lập

Tạo Compose project mới với hai PostgreSQL riêng, env test riêng và không publish cổng ra ngoài máy. Kiểm tra các giá trị đầu vào bằng `docker compose config --quiet`. Dùng manifest `FinResolve/infra/docker-compose.yml`, override cổng bind loopback hoặc chạy công cụ kiểm thử trong internal network. Tránh dùng project, volumes hoặc env của Competition Demo.

Trên máy dev, dùng tên project riêng và một override tạo network internal, bỏ tất cả host port mappings bằng `ports: !reset []`. Nếu cần Chromium trong cùng mạng, build web với `NEXT_PUBLIC_API_BASE_URL=http://api:8000` và đặt `WEB_ORIGIN=http://web:3000` cho API. Truy cập hai route qua container test trong mạng đó.

```powershell
docker compose -p finresolve-caro-candidate --env-file <env-test-rieng> -f FinResolve/infra/docker-compose.yml -f <override-internal.yml> config --quiet
docker compose -p finresolve-caro-candidate --env-file <env-test-rieng> -f FinResolve/infra/docker-compose.yml -f <override-internal.yml> up -d --build --wait
```

Đặt cùng cấu hình cho các tiến trình cần thiết.

```dotenv
AGENT_COMMERCE_ADAPTIVE_ENABLED=true
ADAPTIVE_COORDINATOR_ENABLED=true
AGENT_EGCR_ENABLED=true
AGENT_REASONING_ADMISSION_ENABLED=true
AGENT_SPECIALIST_B1_ENABLED=true
GEMINI_GATEWAY_ENABLED=false
MODEL_MODE=DEMO_RULES
COMMERCE_VNPAY_ENABLED=false
COMMERCE_VNPAY_REFUND_ENABLED=false
```

Chạy Alembic qua API startup hoặc `alembic upgrade head` trong FinResolve trước khi bật flag. Dùng operator token cấp cho môi trường thử để nhận phiên controller theo cơ chế Experience. Trang công việc tại `/experience/business/caro`, có liên kết từ Quản lý kinh doanh. Hộp công việc hiển thị thao tác và đường dẫn sự cố. Tiếp nhận dùng phiên bản để tránh thao tác trên trạng thái cũ. Với đơn quá hạn, cập nhật giao hàng qua Merchant Center MiniStore, sau đó đợi Guardian đọc lại trạng thái.

## Nhập chứng từ

Header cố định, UTF-8, tối đa 65.536 byte và 40 dòng. Thay `PAY-EXAMPLE` bằng ID của **giao dịch LOCAL_MOCK thuộc phiên thử** và thời gian bằng thời gian trong kỳ khai báo. Hai tệp dùng cùng mã đợt.

```csv
line_id,kind,reference,amount_minor,currency,occurred_at
pay,PAYMENT,PAY-EXAMPLE,274000,VND,2026-12-01T11:00:00+07:00
fee,FEE,PO-EXAMPLE,-1000,VND,2026-12-01T11:00:00+07:00
payout,PAYOUT,PO-EXAMPLE,273000,VND,2026-12-01T11:00:00+07:00
```

```csv
line_id,kind,reference,amount_minor,currency,occurred_at
credit,BANK_CREDIT,PO-EXAMPLE,272800,VND,2026-12-01T11:00:00+07:00
```

Loại chứng từ ghi có là `MERCHANT_IMPORTED_BANK_STATEMENT`. Bản sửa tạo mã chứng từ mới và nhập mã bản trước vào ô thay thế. Khoản chênh lệch là kết quả so khớp theo các chứng từ nhập. Mẫu thử trên cho chênh lệch ghi có −200 VND. Trạng thái UNKNOWN chỉ ra bằng chứng hoặc độ phủ còn thiếu.

## Tắt hoặc quay lại baseline

Tắt CARO trước trên API, Supervisor và Monitor. Root đã sở hữu theo CARO chuyển sang giữ an toàn. Kiểm tra lệnh đã dispatch hoặc UNKNOWN trong lịch sử recovery trước khi dừng project. Giữ dữ liệu và migration cộng thêm khi rollback ứng dụng. Không downgrade schema để xử lý lỗi runtime vì sẽ mất lịch sử chứng từ và công việc.
