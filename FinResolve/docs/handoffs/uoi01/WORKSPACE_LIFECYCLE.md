# Vòng đời workspace

| Tình huống | Xử lý |
|---|---|
| Cấp kết nối | Operator xác minh merchant, Commerce session, epoch và credential đọc scope trước khi chạy CLI. Khóa canonical scope và khóa ownership hiện hữu được giữ qua commit. |
| Đăng nhập và đăng xuất | Commerce cấp, thu hồi phiên actor. Workspace, quota, tiến độ Monitor và số liệu Case độc lập với vòng đời trình duyệt. |
| Đọc và tạo Case | Monitor giữ lease riêng cho binding với epoch đang có. Giới hạn partition vẫn áp dụng. Đọc nghiệp vụ dùng scope và quyền Commerce hiện thời. |
| Tiếp nhận việc | Chỉ áp dụng cho item mở và có nguồn mới. BFF chuyển danh tính từ phiên đã xác thực. Audit của workspace và WorkEvent ghi cùng trạng thái. |
| Gia hạn | Operator cung cấp đúng revision hiện thời và số ngày hữu hạn. Các ID lịch sử, quota đã dùng và epoch được giữ. |
| Hết hạn hoặc thu hồi | Đọc workspace và claim mới thất bại. Monitor kiểm tra lại trạng thái khi chuẩn bị ghi. Thu hồi gỡ lease và khóa binding. Lịch sử giữ trong PostgreSQL. |
| Profile UOI tắt hoặc có quyền ghi tài chính | Monitor và Supervisor bỏ qua workspace đích. Job còn chờ giữ nguyên trạng thái và số attempt. |
| Công việc đang thực thi, UNKNOWN | Dữ liệu lệnh và nguồn gốc được giữ để điều tra qua đường reconciliation đã có, dưới quyền tương ứng. Product profile không cấp quyền thực hiện lệnh mới. |
| Cần kết nối lại | Xác minh lại store, epoch, credential, history và các lệnh còn mở. CLI từ chối tự gán lại workspace cũ hoặc tự hồi sinh grant đã thu hồi. |

```bash
compose exec -T api python -m app.product_operations.cli install "$MERCHANT_ID" "$COMMERCE_SESSION_ID" "$COMMERCE_EPOCH" --days 30 --max-cases 100
compose exec -T api python -m app.product_operations.cli renew "$WORKSPACE_ID" "$REVISION" --days 30
compose exec -T api python -m app.product_operations.cli revoke "$WORKSPACE_ID" "$REVISION"
```

Thực hiện các lệnh trên riêng cho môi trường đã kiểm tra đúng project và PostgreSQL. Hai lần thao tác trên cùng workspace có thể thay đổi revision. Lấy revision đang hoạt động từ receipt của operator trước lần thao tác tiếp theo.
