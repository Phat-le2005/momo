# PPF-01 — Bàn giao Payment

FinShop dùng cùng một checkout để khách chọn Stripe hoặc ZaloPay Sandbox. Commerce Worker xác nhận qua Query và đồng bộ đơn cùng tồn kho. Trang Return chỉ đọc kết quả. ZaloPay trial App 2554 vẫn mang provenance Shared trong ledger và FinResolve, với quyền dùng trong demo và không có thẩm quyền tài chính. Refund giữ tắt.

## Chạy và bàn giao

Dùng [TEAM_SETUP](../../../infra/TEAM_SETUP.md) mục P cho local. Điền Account ID và Secret Key của Stripe, App ID và Key1 của ZaloPay, rồi bật Checkout và Query cho cả hai. Giữ callback tắt khi dùng Query. Trên EC2, dùng Compose và Nginx của bản release với database/volume đang có. Giữ cấu hình merchant khớp dữ liệu hiện tại. Chạy production preflight và smoke khi đưa candidate lên máy chủ.

Stripe HTTPS là tùy chọn tại `https://payment.finresolve.online/api/v1/payments/stripe/webhook`. Chỉ bật khi có signing secret của đúng endpoint và TLS đã sẵn sàng. ZIP nội bộ được lưu ngoài repository.

## Phạm vi kiểm chứng

Kiểm thử Payment đạt 45/45 qua PostgreSQL và HTTP fixture sau khi chạy lại nhóm PPF, gồm đối soát đúng giao dịch, đồng bộ đơn và tồn kho một lần. Kiểm thử nhãn trạng thái frontend đạt 4/4. Hai provider đã có bằng chứng giao dịch Sandbox từ các lần trước. Lượt chốt này chưa nghiệm thu lại giao dịch hosted mới hoặc triển khai EC2.
