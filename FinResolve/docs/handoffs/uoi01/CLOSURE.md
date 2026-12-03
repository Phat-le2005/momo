# UOI-01 — Nghiệm thu tập trung

Phạm vi này thay thế các gate còn lại của ma trận UOI-01 ban đầu. Ma trận cũ được giữ làm lịch sử. Xem [ma trận nghiệm thu mới](CLOSURE_ACCEPTANCE.json) và kết quả workflow trên [PR #15](https://github.com/Phat-le2005/momo/pull/15/checks).

- Benchmark V3 yêu cầu đúng một Alembic head `0029_product_workspace` và ghi revision quan sát từ PostgreSQL vào metadata. Bốn test lỗi ở candidate trước và hai ca bảo vệ phiên bản/database đã đạt trên PostgreSQL. Dataset, Oracle, cách chấm điểm và thuật toán giữ nguyên.
- Workspace đếm Case đã thực sự persist trong partition, kể cả Case do Monitor tạo. Gia hạn yêu cầu profile chỉ đọc, lease còn hiệu lực và epoch FinResolve khớp binding. Mười test PostgreSQL bao gồm quota, gia hạn, hết hạn khi đã claim, revoke, đổi profile và cô lập nguồn.
- Hồ sơ Merchant hiển thị các bước điều tra đã ghi nhận. Khi nguồn Commerce gián đoạn, kết quả kiểm chứng hiện tại để trống và kết quả lần đọc trước có nhãn riêng. Nhật ký nghiệp vụ được khôi phục ở chế độ đọc theo merchant, Commerce session và epoch hiện tại, với payload và correlation nội bộ bị loại khỏi response.
- Platform Admin hiển thị phân bố trạng thái Gateway từ telemetry tổng hợp dành cho Admin. Các quyền ghi tài chính, điều khiển Gateway và dữ liệu chi tiết giữ ngoài giao diện Merchant và Admin public. Callback cần đúng host, đường dẫn nguyên dạng và POST; chữ ký vẫn do backend kiểm tra.

Phạm vi phát hành dự kiến vẫn là 4 vCPU, 8 GiB RAM và SSD 80 GiB, với ba website theo vai trò, hai frontend, hai backend và hai database. Ca nghiệm thu dùng PostgreSQL và Compose nội bộ với dữ liệu synthetic. Hai thanh toán được tạo bằng LOCAL_MOCK để dựng fixture, sau đó bật lại cấu hình sản phẩm trước khi chạy Merchant, Monitor và Supervisor.

Backup/restore phục vụ phát hành, đo tải dài, hạ tầng EC2 và nghiệm thu provider được hoãn đến deployment. Kết quả J01–J08, N1–N5 và các lane CARO trước đó là bằng chứng kế thừa. PR giữ ở trạng thái draft để review.
