# UX01 — Kiểm tra hiển thị

Hai lần chụp dùng Chromium, cùng Compose nội bộ, catalog và order fixture. Đã mở ảnh baseline, bản thử và bản đã sửa. Manifest ghi vai trò demo, route, viewport và hash cho mỗi ảnh.

Đã mở 35 mẫu route (64 ảnh baseline và 64 ảnh candidate; Stripe và ZaloPay cùng một mẫu route). Sau chỉnh sửa, mọi viewport trong lượt audit chính đều không tràn ngang ở cấp tài liệu.

Ảnh được chụp tại 1440×900, 1280×800, 390×844 và 360×800 ở các màn hình liên quan. Vùng bảng/trace có thể cuộn riêng. Cả hai lượt tắt animation khi chụp để đo đúng vị trí.

| Bộ ảnh | Thay đổi |
| --- | --- |
| V01 | Đưa số liệu và việc cần xử lý lên trên, tách six-step khỏi Tổng quan. |
| V02 | Nhóm nguồn công việc, hàng sự cố và lối vào tiếp nhận. |
| V03 | Tiêu đề theo sự cố, tab đọc được bằng bàn phím, cụm hành động xuống dòng ở 390 px. |
| V04 | Lối vào đối soát rõ hơn, giữ lịch sử nguồn và khung nhìn CARO theo URL. |
| V05 | Tình trạng nguồn đứng trước biểu đồ, báo cáo tách lỗi nguồn khỏi số 0. |
| V06 | Điểm vào six-step riêng, nguồn trace có đường quay về đúng workspace. |
| V07 | Thanh cửa hàng gọn, ảnh fixture và phiên LIVE có nhãn mô phỏng. |
| V08 | Form và tóm tắt tách cột desktop, tăng chiều cao trường nhập và rõ UNKNOWN. |
| V09 | Nhóm menu Merchant, danh sách việc theo dữ liệu nguồn, dialog hỗ trợ native. |

Các ảnh đối chiếu dễ đọc trong bundle gồm overview-390, work-390, incident-390, checkout-390, shop-1440 và merchant-1440. [Inventory đủ route](ROUTE_INVENTORY.json).

Bundle UX01_visual_evidence.zip có 152 PNG và manifest SHA-256. SHA-256 của bundle nằm trong [ACCEPTANCE.json](ACCEPTANCE.json).

Bổ sung đối chiếu tab Bằng chứng và Xử lý ở 1440 và 390 px, trạng thái Agent Console chưa có lượt chạy, và hai tab Merchant. Chromium xác nhận bốn chế độ Sandbox, di chuyển tab dossier bằng phím mũi tên và chế độ giảm chuyển động của trình duyệt.

Đường Shared Sandbox ở cấu hình mặc định có HTTP 404 như rào quyền đang có. Gemini admin hiện form khóa, API thật trả 401 khi thiếu token. Smoke admin được cấp quyền dùng fixture cục bộ của workflow.
