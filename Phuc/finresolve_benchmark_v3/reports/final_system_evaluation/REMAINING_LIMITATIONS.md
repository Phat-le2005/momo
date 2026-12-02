# Hạn chế còn lại

1. **Gemini live bị chặn ở provider:** trong các bộ chính 0/13 yêu cầu được phản hồi hợp lệ; CARO J-B `PROVIDER_ERROR`. Chưa đo được giá trị của LLM.
2. **4 ca xung đột** (`wrong_amount`, `cancelled_success`) thất bại ở mọi cấu hình E0/E1/E2, kể cả khi Gemini phản hồi (r2): hệ thống trả `REVIEW_REQUIRED` thay vì `WAITING_EVIDENCE`.
3. **2 ca V3** (`FRB3-683212B7`, `FRB3-6B4158D2`) dừng ở `WAITING_APPROVAL`, trong khi kỳ vọng là đồng bộ xong.
4. **Token/chi phí:** phần lớn yêu cầu có trạng thái `UNKNOWN_USAGE`, nên chi phí thực tế chưa xác định.
5. **Phạm vi:** 318/728 nhiệm vụ nằm ngoài phạm vi sản phẩm; chưa có ca event redelivery thực thi được.
6. **Chồng lấn giữa các bộ:** các ca xung đột xuất hiện ở nhiều bộ, nên tổng số lượt chạy không phải là các mẫu độc lập.
7. **Môi trường:** `tests/test_lightweight_performance.py` cần module `resource` (Unix), nên chỉ chạy trên CI Linux.
