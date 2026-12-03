# Kiểm tra giao diện

Chromium mở trực tiếp ba hostname HTTPS trên mạng Compose cô lập. Node kiểm TLS bằng CA riêng của fixture. Chromium dùng chế độ chấp nhận chứng chỉ test cho CA cục bộ trong container dùng một lần. Các màn hình đã chụp gồm storefront, Platform Admin, dossier và trạng thái FinResolve không khả dụng hoặc phục hồi.

Dossier kiểm tra 1440, 1280, 390 và 360 px bằng DOM scroll width. Lần thử mở đúng đơn từ work và quan sát cùng trạng thái từ hai phiên. Hồ sơ D03 có evidence nguồn HTTP của MiniStore. Fixture này chưa tạo Case cho dossier. GUI phân biệt việc mở, đã tiếp nhận và thông tin kiểm chứng còn thiếu.

Cần bổ sung bộ ảnh baseline tương đương và toàn bộ tổ hợp focus/keyboard, stale, empty và reconnect theo ma trận. Bản ghi hình được lưu riêng cùng receipt kiểm thử, kèm hash trong bàn giao.
