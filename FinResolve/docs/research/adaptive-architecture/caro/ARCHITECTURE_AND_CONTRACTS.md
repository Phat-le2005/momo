# CARO — Cấu trúc và hợp đồng

- MiniStore cung cấp snapshot thanh toán, đơn, giữ hàng và exposure hoàn tiền theo service principal. PostgreSQL REPEATABLE READ giữ các phần của cùng snapshot nhất quán. Revision SHA-256 bao phủ dữ liệu nghiệp vụ. Snapshot không chứa dữ liệu khách hàng.
- Monitor → AnomalyObservation → Case → SupervisorJob. Routing gắn một Incident độc quyền khi đủ bằng chứng LOCAL_MOCK. Root v4 ghi source pin và material revision, tái sử dụng AgentTask, B1, G2, EGCR và VARA. Read receipt gắn binding, scope, task và revision. Việc thiếu dữ liệu giữ trạng thái chờ hoặc review. Root v1–v3 áp dụng hợp đồng cũ.
- D01 chỉ đủ điều kiện xem xét sync khi thanh toán LOCAL_MOCK đã xác nhận, đơn chờ thanh toán, số tiền khớp, giữ hàng còn hạn và exposure hoàn tiền bằng 0. Worker kiểm tra lại revision trước khi chuyển sang pipeline recovery hiện có. PolicyEngine, signed receiver và verifier độc lập giữ quyền quyết định và kiểm chứng. Transport outcome chưa rõ đi theo reconciliation hiện có.
- C04 lưu riêng công việc, phiên bản và audit của chuyển trạng thái. Tiếp nhận việc và kết quả nghiệp vụ là hai trường khác nhau. Monitoring chỉ hoàn tất công việc nghiệp vụ sau verdict xác minh cùng occurrence.
- C06 lưu chứng từ bất biến theo binding, epoch và statement ref. Nhập lại cùng nội dung là idempotent. Bản chỉnh sửa có ref mới và khai báo bản bị thay thế. Phép so sánh số nguyên VND chỉ có giá trị trong phạm vi khai báo. Chứng từ nhập và dữ liệu kiểm thử giữ nhãn riêng so với bản ghi MiniStore.
- C05 hiện chỉ chiếu ứng viên chung trace theo cửa sổ giới hạn. Trace chung chưa chứng minh nguyên nhân và chưa dùng làm quyền xử lý thành viên.
- C07 công bố độ phủ của pagination, cohort đã có kết quả, tỷ lệ và đơn chậm đồng bộ. Mẫu nhỏ, nguồn quá hạn hoặc thiếu độ phủ để trống tỷ lệ. Đo cohort tích lũy trong commerce world hiện tại. Guardian dùng các cửa sổ telemetry hiện có và tách regime LIVE/NORMAL khi lịch hoạt động phủ trọn cửa sổ. Cửa sổ chuyển trạng thái hoặc thiếu nguồn giữ UNKNOWN.

Flag CARO mặc định tắt. Scope bật thử chỉ dùng LOCAL_MOCK. Gateway, refund và hosted provider giữ nguyên quyền hạn. Xem [Runbook](MERCHANT_RUNBOOK.md) để bật và dừng môi trường riêng.


## Phần bổ sung

- C02 tách scope khiếu nại khỏi payment. MiniStore chỉ trả dữ liệu tối thiểu của LOCAL_MOCK cùng khách, merchant, session và epoch. Kết quả nhiều ứng viên không cấp pin payment. G1 chọn một trong hai phép đọc do backend cấp cho cùng tập ứng viên. B1 ghi receipt qua G2 ở chế độ đọc vật lý. Mã khách bổ sung vẫn là CLAIM. Nguồn HTTP xác nhận liên kết duy nhất trước khi mở objective Commerce v4 đọc-only.
- C03 hash revision từ trạng thái outbox, attempt và lease. Signed receiver kiểm tra lại trong transaction giữ row lock. Command chỉ xác nhận việc xếp lại hàng đợi. Kết quả giao sự kiện cần một bản ghi inbox đã xác thực. WORKER PULL và PUSH có attribution riêng. Phạm vi không cấp quyền liên quan đến payment callback.
- C05 ghi nhận quan sát nhiều đơn có cùng HTTP 5xx trong một lượt dispatcher. Group dựa trên record của nguồn và không thay đổi Incident ownership hay bằng chứng của payment. Đường chia sẻ B1/G2 giữa members còn mở.
- C07 báo cáo tách cohort thanh toán terminal trong cửa sổ hoàn tất, hoạt động refund và tỷ lệ refund thuộc cohort. Khi có tỷ lệ thất bại cao cùng backlog lớn, Work Item cần theo dõi riêng. Generic D08 không được tự đóng công việc này.
