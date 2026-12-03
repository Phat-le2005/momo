# Hạn chế còn lại

1. **Gemini live bị chặn ở provider:** trong các bộ chính 0/13 yêu cầu được phản hồi hợp lệ; CARO J-B `PROVIDER_ERROR`. Chưa đo được giá trị của LLM.
2. **4 ca xung đột** (`wrong_amount`, `cancelled_success`) thất bại ở mọi cấu hình E0/E1/E2, kể cả khi Gemini phản hồi (r2): hệ thống trả `REVIEW_REQUIRED` thay vì `WAITING_EVIDENCE`.
3. **2 ca V3** (`FRB3-683212B7`, `FRB3-6B4158D2`) dừng ở `WAITING_APPROVAL`, trong khi kỳ vọng là đồng bộ xong.
4. **Token/chi phí:** phần lớn yêu cầu có trạng thái `UNKNOWN_USAGE`, nên chi phí thực tế chưa xác định.
5. **Phạm vi:** 318/728 nhiệm vụ nằm ngoài phạm vi sản phẩm; chưa có ca event redelivery thực thi được.
6. **Chồng lấn giữa các bộ & Suite E overlap:** Các ca xung đột xuất hiện ở nhiều bộ; ngoài ra Suite E (19/20, 95%) có **15/20 ca trùng Prompt 23.0** do lỗi đọc cột `suite_name` (đã sửa ở Prompt 23.2 và thêm regression test, tập mới sau sửa ở trạng thái `NOT_REEVALUATED`).
7. **Commit thực nghiệm vs Merge Candidate:** Chiến dịch 204 lượt chạy được thực thi tại SHA `baca38839e`; các bản vá Prompt 23.2 (siết Payment Binding Safety + sửa overlap Generalization + chuẩn hóa `N/A` khi thiếu ground truth) được kiểm định đầy đủ bằng toàn bộ CI (Backend, Payment Safety 16/16, Benchmark V3, Frontend, Commerce, Docker), không chạy lại toàn bộ 204 lượt.
8. **Môi trường:** `tests/test_lightweight_performance.py` cần module `resource` (Unix), nên chỉ chạy trên CI Linux.
