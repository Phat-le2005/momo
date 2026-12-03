# RIEC-01 — Demo release

Dùng bản test nội bộ với `LOCAL_MOCK`, `DEMO_RULES` và thông tin xác thực fixture riêng. Chọn project mới cho từng fixture ghi dữ liệu. Dùng các runner đọc đúng `X-Demo-Session` và project guard.

## D1 — Khôi phục đơn đã thanh toán

1. Dùng profile A với Supervisor. Dừng Commerce Worker trong project fixture.
2. Tạo đơn bằng `user_workflow_browser.cjs J07`. Tạo payment thành công chưa sync bằng cơ chế fixture hiện có.
3. Đọc Case, Incident và command từ receipt J07. Đọc trạng thái đơn qua MiniStore HTTP và chạy `user_workflow_acceptance.py finresolve`.
4. Trong cửa hàng, mở đúng đơn. Từ Business order, mở lịch sử sự cố, chuyển qua Incident rồi mở đúng Case.
5. Kiểm `CONFIRMED` tại nguồn và `VERIFIED` trên recovery command. Ca phê duyệt six-step riêng có ID proposal tách khỏi D01.

## D2 — Dừng khi thiếu căn cứ

1. Dùng fixture test PostgreSQL của AC-01/EGCR cùng gateway HTTP mock. Dùng P0 disposition và payment-binding làm đối chứng.
2. Ghi nhận ca suy luận trả typed delta thiếu thông tin. Đối chiếu bản ghi Case và `ADAPTIVE_INVESTIGATION_FINISHED` từ API bảo vệ theo phiên.
3. Mở chính Case bằng Chromium. Kiểm lý do dừng, dữ kiện thiếu và các con số từ bản ghi.
4. Đối chứng model mock 503 ghi `DISPATCH_UNKNOWN`, có lý do `PROVIDER_FAILED`, 0 proposal và 0 execution. Fixture starting ở `REVIEW_REQUIRED` trong test P0 giữ review khi thiếu accepted delta.
5. Kết thúc ở trạng thái chờ hoặc review phù hợp. Phiên lạ chỉ nhận 404 khi đọc lịch sử Case.

## D3 — Dùng chung bằng chứng và giữ kết quả từng đơn

1. Seed batch bằng `caro_batch_acceptance.py seed` trong project A riêng.
2. Chạy `proof`, đối chiếu một lượt đọc vật lý và ba consumer hợp lệ trên PostgreSQL.
3. Mở CARO → Tình hình vận hành. Chọn nhóm theo các mã đơn trong receipt.
4. Đối chiếu lỗi giao sự kiện, hai đơn đã được kiểm chứng và một đơn còn review. Hai đơn đối chứng nằm ngoài nhóm.
5. Mở Agent Console từ Case đúng phạm vi nếu API có run đã ghi. Dùng trạng thái và nguồn đúng report. Phần bằng chứng dùng chung có receipt riêng từ B1/G2.

D1 và D3 dùng nguồn MiniStore trong simulator. D2 và CARO J-B ghi rõ model mock. Recap ảnh và log nằm trong bộ bằng chứng riêng.
