# Điều kiện còn thiếu

- **Stripe live** · Owner claim Sandbox đã tạo hoặc cung cấp Sandbox thuộc nhóm có quyền Checkout card. Sau đó cần tạo một Session, thanh toán test, Query Session và PaymentIntent tương ứng, kiểm tra webhook thực và read-back FinResolve.
- **ZaloPay live** · Cần AppID, Key1 và Key2 của Gateway v2 Sandbox, phương tiện thanh toán test và xác nhận hostname hosted cho app được cấp. Callback thực cần thêm hostname HTTPS được owner phê duyệt. Chưa có thông tin đủ để thực hiện bất kỳ request live nào.
- **Agent và hạ tầng** · Refresh tức thời từ Agent chưa triển khai. FinResolve đọc kết quả của merchant hoặc worker. Chưa nghiệm thu với LLM live hoặc public routes. Không có thay đổi về tunnel, DNS, dữ liệu hoặc quyền financial mutation của FinResolve.
- **Điều kiện review** · Phạm vi đã kiểm chứng là local/fixture và Stripe preflight. Dùng [evidence.json](./evidence.json) để theo dõi các ca chưa chạy, các ca chỉ có một phần bằng chứng và các điều kiện live còn thiếu.
