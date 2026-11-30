# Điều kiện còn thiếu

- **Stripe** · Xem phần phạm vi xác nhận và kiểm thử còn lại trong [Stripe live](./STRIPE_LIVE_ACCEPTANCE.md).
- **ZaloPay live** · Cần AppID, Key1 và Key2 của Gateway v2 Sandbox, phương tiện thanh toán test và xác nhận hostname hosted cho app được cấp. Callback thực cần thêm hostname HTTPS được owner phê duyệt. Chưa có thông tin đủ để thực hiện bất kỳ request live nào.
- **Agent và hạ tầng** · Refresh tức thời từ Agent chưa triển khai. FinResolve đọc kết quả của merchant hoặc worker. Chưa nghiệm thu với LLM live hoặc public routes. Không có thay đổi về tunnel, DNS, dữ liệu hoặc quyền financial mutation của FinResolve.
- **Điều kiện review** · [evidence.json](./evidence.json) giữ trạng thái các ca tại revision ban đầu. [Stripe live](./STRIPE_LIVE_ACCEPTANCE.md) cập nhật những ca Stripe có bằng chứng trực tiếp.
