# PRPE-01 · Candidate để review

Baseline `d2e0665d4a6ed5839766c5de66a8018fa621c52e` đã chứa RIEC-01. Toàn bộ tree của RIEC khớp bản merge PR #13. Candidate triển khai `d7fb9eff9a489b2a8202f7655392f8d391f45baf`, tree `1cfe1229bc6368c869e315b8e5b410825c1c05eb`. [RIEC PR #13](https://github.com/Phat-le2005/momo/pull/13)

- FinShop lấy khả dụng từ server, dùng cùng điều kiện khi tạo và tiếp tục checkout. P chỉ bật phương thức Sandbox sở hữu đủ cấu hình và đúng merchant. Khi nguồn chưa cấu hình, giỏ hàng được giữ. Hồ sơ ZaloPay Shared duy trì phạm vi riêng.
- Work Inbox tách đề xuất, sự cố và việc MiniStore. Các hàng chờ có phân trang, trạng thái nguồn và đường vào đúng hồ sơ. Hồ sơ sự cố đọc lại tác động, bước xử lý và kết quả theo bản ghi hiện có.
- Console giữ đúng phạm vi lượt quan sát và phân biệt đọc nguồn, lượt tính vào ngân sách, đếm token, sinh phản hồi và token ghi nhận. PARTIAL thể hiện phần nguồn thực sự ghi được.

## Nghiệm thu cục bộ

- 46 kiểm thử Commerce trên PostgreSQL, 55 unit test FinResolve frontend, 11 unit test FinShop frontend. Lint, typecheck và build hai frontend thành công.
- J01–J08 và N1–N5 qua Chromium, HTTP và PostgreSQL theo phạm vi từng ca. J04 giữ INTENT dùng chung có thể tiếp tục, chặn IN_FLIGHT và UNKNOWN. J06 một lần ghi, hai lượt đọc lại. J07 xác nhận đơn từ nguồn và verifier. J08 từ chối scope hoặc version sai.
- Stripe và ZaloPay Owned qua HTTP fixture trên cùng profile P đã đi qua checkout Chromium, Merchant Query, đồng bộ và đọc lại PostgreSQL. Mỗi đơn có một sự kiện thành công và một reservation được xác nhận. Return giả thành công vẫn giữ đơn chờ trước đối soát. Signed callback và callback đến muộn được kiểm tra riêng qua adapter.
- Work Inbox được kiểm tra với dữ liệu fixture từ PostgreSQL, trên 20 sự cố, HTTP 503 và đường vào chính xác. D2 thiếu bằng chứng hoặc lỗi transport không có proposal/execution. D3 ghi nhận một lần đọc vật lý, ba consumer và hai thành viên đã kiểm chứng, một thành viên cần xem xét.
- Chưa xác minh giao dịch qua nhà cung cấp trên candidate. ZaloPay Owned cần bộ thông tin Sandbox riêng của nhóm. Deployment chưa thực hiện. Không có lượt gọi LLM hoặc thanh toán qua provider thật.

Ma trận trong repository là ảnh chụp trước GitHub CI. Kết quả kiểm tra checkout, bằng chứng bổ sung và quyết định cuối nằm ở PR và bundle bàn giao. [Ma trận](ACCEPTANCE.json) · [Tính toàn vẹn](SOURCE_INTEGRITY.json) · [Chạy thử và rollback](RUNBOOK_PAYMENT.md) · [Ngôn ngữ](PRODUCT_LANGUAGE_AUDIT.md) · [Ảnh và visual QA](VISUAL_REVIEW.md)
