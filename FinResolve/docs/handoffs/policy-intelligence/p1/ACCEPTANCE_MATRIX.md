# Nghiệm thu P1

| Gate | Kết quả tại thời điểm chuẩn bị nhánh | Bằng chứng |
|---|---|---|
| A01–A02 | PASS | Loader kiểm digest và nguồn. Từ chối dữ liệu sửa, nguồn luật trong bản ghi, URL có userinfo và trạng thái owner tự nâng. |
| A03–A06 | PASS trong phạm vi nghiên cứu | Ref cũ và ref hiệu chỉnh tách riêng. Chưa kích hoạt V2. Kiểm policy execution P0 trên PostgreSQL cô lập. Nguồn luật được chiếu như chỉ mục. |
| A07–A09 | PASS local | Chromium mới đọc từ website, tìm kiếm, mở chi tiết đã ghim và reload. Kiểm tra API public trên tiến trình riêng với URL database không khả dụng. |
| A10–A15 | PASS local | Citation theo từng nguồn, đối chiếu Lazada, phiên bản D01 và nguồn nội bộ ẩn URL. Rule external link dùng issuer host và trạng thái công bố nguồn. |
| A16–A20 | PASS local | Test Pydantic, tìm dấu/không dấu, 5 tình huống, cache và quyền anonymous bị từ chối ở Case, incident và Agent Console. |
| A21–A23 | PASS scoped regression | Xác minh thiếu chữ ký hợp lệ không tạo điều kiện áp dụng. Test projection loại epoch, run, case và session khác. Case, Agent Console và Incident dùng cùng component. Chưa chụp màn hình trace riêng với dữ liệu thật. |
| A24 | PASS local | Chromium ở 1440, 768 và 360 px, kiểm tra dư chiều ngang, truy cập ô tìm kiếm bằng bàn phím và external link có tên truy cập được. |
| A25 | NOT_VERIFIED | Chưa có triển khai Internet được owner cho phép. Browser local gọi Next cùng origin. |
| A26–A27 | Kiểm riêng | Bản sửa P1 không gọi provider. Regression PostgreSQL gồm P0 approval/digest, policy, Guardian và Agent Console. Kết quả causal của Runtime Acceptance được báo theo artifact. |
| A28 | NOT_VERIFIED | Không gọi live Gemini trong nghiệm thu P1. |
| A29–A30 | PASS local | Next.js build, Compose Web/API/DB healthy. API và giao diện đọc đúng số lượng hai snapshot. Theo dõi [CI tích hợp](https://github.com/Phat-le2005/momo/actions?query=branch%3Afeat%2Fpublic-policy-center). |

48 fixture phát triển P0 chỉ dùng làm bằng chứng độ phủ truy xuất. Xem [kiểm kê corpus](AUDIT.md).
