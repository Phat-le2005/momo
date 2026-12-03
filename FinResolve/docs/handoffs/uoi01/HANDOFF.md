# UOI-01 — Candidate review

Đợt rà soát tiếp theo sử dụng [phạm vi closure](CLOSURE.md) và [ma trận closure](CLOSURE_ACCEPTANCE.json). Các kết quả bên dưới thuộc đợt nghiệm thu trước đó.

**UOI01_PARTIAL**. Workspace L2, Merchant Portal và Platform Admin đã hoạt động trên Compose HTTPS cô lập. Hàm cấp binding được sửa để phép cấp workspace và audit giữ nguyên khóa đến commit. PostgreSQL kiểm chứng hai yêu cầu cấp đồng thời và rollback không để lại binding mồ côi.

- PRPE #14 đã merge tại `35ef11fe` với cây trùng checkout CI. Lượt CI đầu có một lỗi đếm lượt đọc VARA. Job đẩy nhánh cùng mã backend đạt, 8 lần chạy riêng đều đạt, và CI của PR đạt đủ 8 job sau một lượt chạy lại. Nguyên nhân không ổn định chưa xác định.
- UOI checkpoint `69ad8d9` đồng bộ tại `61293fb`. Xem [source integrity](SOURCE_INTEGRITY.json) và [ma trận pre-CI](ACCEPTANCE.json) để đối chiếu SHA triển khai và phạm vi.
- Product Chromium xác nhận cookie bảo vệ, giới hạn role và đúng scope hai storefront synthetic. Monitor sinh một công việc D03 từ MiniStore HTTP. Tiếp nhận ghi đúng một WorkEvent và audit. PostgreSQL ghi 0 recovery command và Commerce không tạo payment cho fixture.
- Khi FinResolve API dừng, storefront và Merchant Overview vẫn HTTP 200, bàn làm việc trả 503 và hiển thị gián đoạn. Khi khởi động lại, dữ liệu đã tiếp nhận được đọc lại.
- Hồi quy UW01 đạt J01–J08 và UX01 đạt N1–N5 trong lane test đã cô lập. J04 và J07 chạy lại với Commerce Worker dừng như fixture gốc để nó không tự đồng bộ đơn trước khi đọc precondition. PostgreSQL đối chiếu idempotency, refund chưa chi trả và recovery VERIFIED.
- Đọc [kiến trúc](ARCHITECTURE_DECISION.md), [vòng đời workspace](WORKSPACE_LIFECYCLE.md), [runbook triển khai](DEPLOY_RUNBOOK.md) và [visual review](VISUAL_REVIEW.md). Tách riêng kết quả CI cuối khỏi ma trận pre-CI trong bằng chứng của PR. Chế độ hiện tại dùng dữ liệu synthetic, LOCAL_MOCK và HTTP fixture.

CA riêng xác thực HTTPS của ba host. Migration PostgreSQL 17 nâng cấp được từ dữ liệu synthetic đã có và hạ cấp thử trên bản riêng mà vẫn giữ phiên/quota legacy. Năm lane CARO chạy thành công, gồm J-A, J-B, J-D và J-G với cả UNKNOWN sau dispatch và drift.

Phép thử rollback bổ sung xác nhận Monitor và Supervisor không claim workspace UOI khi profile tắt hoặc có quyền ghi tài chính. Ba ca PostgreSQL giữ nguyên job QUEUED với attempt bằng 0.

Lane provider Sandbox và AWS chưa được nghiệm thu. Scope còn mở gồm các ca quota/lifetime đầy đủ, đối chứng tải PRPE–UOI, tổ hợp hình ảnh/bàn phím và một số ca deployment/role. Chỉ dùng candidate để review, giữ PR ở draft khi còn gate bắt buộc.
