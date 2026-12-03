# Kiểm tra triển khai UOI-01

Mục tiêu là một máy Linux 4 vCPU, RAM 8 GiB, SSD 80 GiB, chạy một bản sao mỗi service. Nghiệm thu hiện tại dùng Docker trên WSL với bộ dữ liệu mô phỏng. Cấp quyền deploy, xác định hostname, chọn máy chủ và nghiệm thu provider là các bước riêng.

1. Trên máy đã được cấp quyền, dùng image được build và kiểm thử với đúng các build args. FinShop product dùng `NEXT_PUBLIC_FINSHOP_PRODUCT_PORTAL=true` và API cùng origin. FinResolve dùng API cùng origin. Giữ image tag theo commit hoặc digest, file môi trường và token ngoài repo.
2. Dùng một Compose project và volume dành riêng. Các biến cần là `UOI_SHOP_HOST`, `UOI_MERCHANT_HOST`, `UOI_ADMIN_HOST`, `UOI_DELEGATION_SECRET`, `UOI_PLATFORM_PASSWORD`, `UOI_HOST_METRICS_DIR`. Hai secret mục đích riêng và tối thiểu 32 ký tự. Gắn service credential chỉ đọc đã xác minh phạm vi. Cấu hình provider vẫn ở chế độ tắt cho tới nghiệm thu riêng.
3. Kiểm tra hai volume PostgreSQL, quyền truy cập và dung lượng nơi Docker thực sự ghi dữ liệu bằng `df -hT`, `lsblk -f` và `docker info --format '{{.DockerRootDir}}'`. Khi được phép tăng EBS, chụp snapshot trước, kiểm đúng thiết bị, rồi mở rộng phân vùng nếu có và filesystem đúng loại. [Hướng dẫn mở rộng filesystem của Amazon EBS](https://docs.aws.amazon.com/ebs/latest/userguide/recognize-expanded-volume-linux.html)
4. Sao lưu từng database và vùng private receipts vào kho bảo mật. Khôi phục thử vào database và volume độc lập trước khi chuyển traffic. Giữ bản manifest image digest, revision Alembic và hash của bản sao. Chạy healthcheck và kế hoạch rollback trước cửa sổ triển khai.
5. Nếu được duyệt dùng Tunnel, giữ ingress loopback và đường admin riêng có xác thực. Chỉ chọn hostname chính xác cho storefront và merchant, cùng callback được duyệt sau khi kiểm chữ ký của provider. Cổng backend và PostgreSQL giữ private. [Mô hình kết nối của Cloudflare Tunnel](https://developers.cloudflare.com/tunnel/concepts/) · [Quy tắc tuyến của Cloudflare Tunnel](https://developers.cloudflare.com/tunnel/concepts/routing/)
6. Kiểm tra lần lượt storefront, đăng nhập merchant cookie-only, nguồn đang mới hoặc unavailable, admin xác thực, health hai DB, worker heartbeat và không có thao tác tài chính từ bàn làm việc. Kiểm tra sau restart của ingress. Ghi lại cấu hình tài nguyên, RAM, CPU, disk và p95 trong cùng profile trước khi nhận traffic.
7. Nếu rollback, ngắt route được cấp cho UOI và dừng riêng ingress/gateway UOI. Chọn lại profile cũ đã kiểm thử, các image cũ và giữ volume. Migration thêm bảng/cột nên ưu tiên giữ schema mới trong giai đoạn rollback ứng dụng. Chỉ downgrade trên bản sao đã thử phục hồi và khi có quyết định xử lý dữ liệu workspace. Giữ lịch sử grant, audit, lệnh đang chạy và UNKNOWN.

```bash
compose() {
  docker compose -p "$UOI_PROJECT" --env-file "$UOI_ENV" \
    -f docker-compose.yml -f docker-compose.dual-provider.yml \
    -f docker-compose.product-payment.yml -f uoi01/docker-compose.yml "$@"
}
compose config --quiet
compose up -d --no-build --wait
compose ps
compose exec -T api alembic current
compose exec -T commerce-api alembic current
python uoi01/collect_host.py --mount /var/lib/docker --output-dir "$UOI_HOST_METRICS_DIR"
```

Lệnh gọi từ `FinResolve/infra`. Lập lịch collector ở host theo chu kỳ ngắn hơn 120 giây. Dùng filesystem chứa dữ liệu thực nếu DockerRootDir khác. Build hoặc benchmark trên máy phát triển, dùng image đã duyệt trên máy đích.
