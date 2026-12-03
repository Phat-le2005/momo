# Đo tài nguyên và tải

Hai phép thử cùng fixture Commerce mô phỏng, 3 lượt làm nóng và 20 lượt đọc đo mỗi endpoint với concurrency 4. Không có lỗi HTTP trong 80 mẫu đo. PRPE truy cập trực tiếp Commerce API qua mạng nội bộ và UOI đi qua ingress HTTPS. Chênh lệch chứa cả chi phí định tuyến, TLS và thời điểm lấy mẫu.

| Endpoint | PRPE p50 / p95 | UOI p50 / p95 |
|---|---:|---:|
| Storefront bootstrap | 16,66 / 33,20 ms | 46,85 / 57,58 ms |
| Merchant Overview | 50,43 / 56,61 ms | 49,53 / 51,88 ms |

Chromium đã đọc mẫu CPU, RAM và disk do collector Linux đo thực tế trên WSL. Artefact lưu snapshot tài nguyên và receipt từng endpoint. Phép thử đọc nhỏ này chưa đo được fanout, queue, DB connections và tải dài theo cùng điều kiện, cũng chưa xác nhận sức chứa của EC2 4 vCPU, 8 GiB và SSD 80 GiB.
