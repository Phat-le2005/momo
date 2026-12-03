# PRPE-01 · Rà soát giao diện

Đã đối chiếu mười mẫu màn hình có ảnh trước và sau trên cùng bộ thành phần nguồn. Hai frontend baseline lấy từ image có thư mục nguồn khớp Git tree tại bản merge RIEC. Các ảnh có viewport, tên route và SHA-256 trong bundle cục bộ.

| Kiểm tra | Kết quả |
|---|---|
| Điều hướng | N1–N5 qua trình duyệt. Drawer 390 px giữ focus, Escape trả focus, điều hướng giữ một bootstrap. |
| Checkout P, không có provider | 360, 390, 1440 px. Không có lựa chọn, CTA bị vô hiệu hóa, quay lại giỏ hàng bằng bàn phím. |
| Work Inbox | 360, 390, 1440 px. Hai trang 20/3 ở lần chạy cuối dựa trên PostgreSQL fixture. Link mở đúng hồ sơ. HTTP 503 giữ lần đọc trước và ẩn tác vụ ngữ cảnh cho đến khi đọc lại. |
| Tình trạng điều tra | Case dùng nhãn nghiệp vụ, mã trạng thái được giữ trong phần chi tiết kỹ thuật. Bản ghi thiếu bằng chứng và batch có hai thành viên đã xác minh, một thành viên cần xem xét. Graph của Console ghi rõ khi trace chưa đầy đủ. |
| Route smoke | 35 mẫu route sản phẩm ở hồ sơ thông thường. Đường đọc ZaloPay Shared trả 404 khi reader chưa cấp key, phù hợp ranh giới của lane Z. |

Giữ nguyên navigation và design tokens của UX01. Các hồ sơ nhiều dữ liệu tiếp tục dùng tab có sẵn. Minh họa và trạng thái nguồn được đặt gần thông tin liên quan. Kiểm tra focus và reflow ở các viewport ghi nhận, chưa đánh giá tuân thủ WCAG toàn trang.
