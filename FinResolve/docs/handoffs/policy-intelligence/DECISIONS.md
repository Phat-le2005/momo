# Quyết định triển khai

1. Nạp snapshot được version trong repo. Chạy kiểm schema, quan hệ nguồn, digest và khoảng thời gian khi vào lần đầu. Một tiến trình dùng một snapshot đã xác thực. Đưa snapshot mới qua code review và khởi động bản mới.
2. Lấy phạm vi từ case, binding và các read tool có xác thực trong chính lượt chạy. Chỉ chọn phiên bản D01 khi có ngày đặt hàng đúng phạm vi. Thiếu thông tin hoặc nguồn mâu thuẫn vẫn có lane riêng để ghi nhận và xem xét.
3. So khớp Unicode tiếng Việt bỏ dấu, mã nguyên vẹn và các cụm đồng nghĩa. Policy simulation có context server-side cố định. Tham chiếu policy theo version chỉ lưu với những gì đã retrieve trong lượt chạy.
4. Dùng cùng resolver trong Agent và RecoveryPlanner. Các đường ghi vẫn qua PolicyEngine, approval, signature, idempotency và Verifier hiện hữu. RecoveryCommand lấy quyết định và phiên bản từ policy engine. Hai giá trị từng lấy từ tài liệu tìm được thuộc experience-memory metadata và đã đổi về hằng phiên bản authority, không đổi signed command wire schema, digest hoặc replay rows.
5. CasesWorkspace chỉ thêm một khối đưa dữ liệu trace vào component riêng. Nhánh Signature Experience cần đối chiếu hunk của workspace và ba file backend chồng lấn trước khi merge.
