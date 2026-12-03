# RIEC-01 — Visual review

- Overview **FIXED**. Chỉ số việc cần xử lý ở vị trí đầu, hiển thị nguồn và thời điểm đọc.
- Inbox, Incident, Case **FIXED**. Bố cục và deep link UX01 giữ nguyên. Dossier hiển thị trạng thái điều tra và Case riêng. Chi tiết bản ghi điều phối dùng trường có scope, có thời điểm và trường thiếu.
- Agent Console **FIXED**. Hiện lý do dừng và số lượt theo event đúng run/world khi có. Nguồn, replay và export được kiểm bằng Chromium.
- Merchant **FIXED**. Danh sách trống có hướng đọc lại trong ngữ cảnh. Lỗi nguồn vẫn hiển thị riêng.
- Checkout **FIXED**. Thông báo từ lần xử lý ở màu trung tính. Trạng thái đơn và thanh toán tách riêng; affordances giữ nguyên.
- Loading/error và navigation **NO_CHANGE_REQUIRED** cho luồng retry và drawer ngoài nhãn nguồn. Giữ toast, liên kết sâu, focus trap và Escape.

Ảnh Chromium dùng mock, dữ liệu tổng hợp. Đã mở và đối chiếu Tổng quan, Incident, Case, checkout và các ảnh demo với kết quả API. Các màn hình rộng dùng 1440px, mobile 390px và các điểm hẹp 360px. Audit kiểm tràn ngang, quyền truy cập và lối điều hướng. Shared Sandbox mặc định 404 và Gemini admin 401 theo phạm vi fixture. Không giả lập trạng thái xác minh cho visual.
