# Bản sửa sau review độc lập

Baseline review `107f7abfd620fee200530bebee8611fcf4653908`.

| Phát hiện | Xử lý |
|---|---|
| Khoảng cách 60 giây và ngân sách 5 có thể hết khi Stripe còn mở Checkout | Stripe Query ở phút 5, 20, 35, 40 và 65 tính từ lúc tạo checkout. Ba mốc cuối giữ khả năng đối soát khi webhook thiếu. ZaloPay Query ở phút 15, 16, 20, 45 và 135, bắt đầu từ thời điểm hết hạn của yêu cầu v2 đã lưu. Mỗi mốc tối đa một lượt, cách nhau ít nhất 60 giây, giới hạn 48 giờ. Bỏ qua các mốc cũ khi worker chạy trễ. Attempt cũ đã cạn ngân sách có thể dùng các mốc còn lại, tính từ timestamp lần Query cuối đã ghi. [Stripe Checkout expires_at](https://docs.stripe.com/api/checkout/sessions/create#checkout_session_create-expires_at) · [ZaloPay Query](https://docs.zalopay.vn/docs/specs/order-query/) |
| Stripe giữ Checkout 35 phút trong khi giữ kho mặc định 15 phút | Checkout và giữ kho dùng cùng thời điểm gốc của đơn. Đơn Stripe mới giữ kho tối thiểu 38 phút, đơn ZaloPay mới tối thiểu 18 phút, để còn thời gian cho lượt Query đầu sau hạn. TTL cấu hình cao hơn vẫn áp dụng. Stripe intent cũ không được gửi nếu còn dưới ngưỡng an toàn cho yêu cầu tối thiểu 30 phút của Stripe. Reservation cũ giữ nguyên. Kho đã nhả hoặc đơn đã hủy vẫn chuyển đối soát nếu nhận thanh toán muộn. [Stripe Checkout](https://docs.stripe.com/api/checkout/sessions/create) · [ZaloPay Create](https://docs.zalopay.vn/docs/specs/order-create/) |
| Callback đến sau Query có thể mất dấu nguồn | Ledger giữ nguồn xác nhận chính và bổ sung dấu thời gian riêng cho từng nguồn đã xác minh. Merchant, service API và Guardian hiển thị cả hai. Callback hợp lệ được lưu vào inbox với phương thức xác minh, replay vẫn idempotent. Chữ ký callback không thay đổi cờ xác minh của nguồn chính nếu nguồn đó là Query API. |

Kiểm thử bằng PostgreSQL riêng, đồng hồ kiểm soát và HTTP fixture. Kịch bản kiểm tra mốc đầu sau hạn của Stripe, khôi phục lịch cho attempt cũ đã cạn lượt, thanh toán muộn khi đơn đã hủy, và Query trước callback ở cả hai provider. Stripe và ZaloPay tiếp tục ở trạng thái nghiệm thu live đã ghi trong handoff chính.
