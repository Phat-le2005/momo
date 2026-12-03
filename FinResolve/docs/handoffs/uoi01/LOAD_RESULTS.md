# Đo tài nguyên và tải

Chromium đã đọc dữ liệu CPU, RAM và disk do collector Linux thực hiện trên máy kiểm thử WSL. Mẫu có thời điểm đo và nguồn; GPU vẫn UNKNOWN. Kiểm tra phân vai dùng một node máy phát triển với 9 service lõi, Nginx và gateway hiện hữu.

Chưa có đối chứng tải PRPE–UOI với cùng tài nguyên, cùng workload và pha đọc. Không dùng lần chạy Chromium để suy ra p95 khi có tải hoặc xác nhận sức chứa của máy 4 vCPU, 8 GiB, SSD 80 GiB. Xem receipt tải riêng nếu thử sau snapshot pre-CI.
