# UW01 — Bàn giao

**UW01_DEV_READY · 6/6 nhóm · 8/8 journey.** Nhánh `feat/user-workflow-completion-uw01`. Baseline `fad694a09cbd508ce146b61a4e3c0c579ea4f356`. SHA triển khai `022576732aa46baee8ebfad9e2a20aeed8f4e8c2`. [FinResolve CI 5/5](https://github.com/Phat-le2005/momo/actions/runs/46897949882) · [Runtime Acceptance 2/2](https://github.com/Phat-le2005/momo/actions/runs/46897949957).

| Journey | Bằng chứng cục bộ |
| --- | --- |
| J01 | HTTP 503 và lỗi mạng giữ đúng khách, giỏ và đơn. 0 POST guest do lỗi transient. Khi khách chủ động đổi phiên, response giỏ cũ bị loại và API từ chối đọc đơn cũ với 404. |
| J02 | Mất phản hồi sau commit. Reload tìm lại đúng đơn 950.000 VND, gồm voucher giảm 30.000 VND. PostgreSQL ghi một order, một payment, một reservation, một voucher redemption và mỗi loại outbox event đúng một lần. |
| J03 | LIVE đi qua trang xác nhận đã đọc báo giá. Mức giá 399.000 VND cũ bị từ chối. Khách đọc lại và xác nhận 394.000 VND. Mất phản hồi vẫn ra đúng một đơn, giữ `live_session_id` và giỏ riêng. |
| J04 | PostgreSQL và HTTP cung cấp trạng thái UNKNOWN, pending, đã trả chưa sync, confirmed và canceled. Các trạng thái cần đối soát không hiện nút trả lại tiền hoặc hủy. Hosted HTTP fixture vượt lỗi đọc transient và resume đúng phiên một lần. |
| J05 | Khách bổ sung mã vào đúng một trong hai khiếu nại mở và đọc lại phản hồi người bán. PostgreSQL giữ CLAIM và một refund request bị từ chối. Số refund transaction bằng 0. Ca mất phản hồi ghi đúng một yêu cầu, 0 lần tự gửi lại. |
| J06 | Một lần ghi fulfillment. Cùng thao tác chuyển sang PROCESSING với lỗi đọc 503 sau ghi giảm từ 9 xuống 2 GET. Phiên người bán giữ nguyên khi payments lỗi. Tìm kiếm cũ không ghi đè kết quả mới. |
| J07 | Supervisor phục hồi đơn MiniStore qua luồng hiện hữu. Recovery command `RCMD-A2D7776338` là VERIFIED trong PostgreSQL. Chromium mở trang chi tiết Business của đúng đơn, đi qua lịch sử sự cố đến đúng Case. Khách thấy đơn CONFIRMED. Ca six-step riêng nhận phê duyệt MOCK trên đúng Case, worker thực thi một lần và verifier báo VERIFIED. Đề xuất của fixture này không xuất hiện trong danh sách Experience Approvals. |
| J08 | Stale ACK bị từ chối và UI đọc lại version. ACK hợp lệ ghi ACKNOWLEDGED. Chứng từ thiếu thông tin vẫn UNKNOWN trong PostgreSQL và hiển thị việc review còn OPEN. Preview bị backend chặn với 403 và không mở được Case ngoài phạm vi. Deep link sai giữ đúng đích yêu cầu. CARO-off trả 404, UI giải thích trạng thái tắt. Reset world tăng epoch 1 → 2, dữ liệu và phản hồi chậm từ world cũ bị loại. |

Các thay đổi giới hạn ở FinShop, Merchant Center, phần trình bày Experience và các endpoint storefront cho báo giá, fingerprint và lookup. Danh sách file chính xác nằm trong [ACCEPTANCE.json](ACCEPTANCE.json). Đối chiếu năm nhánh đồng đội trước khi sửa và trước push cho thấy không có đường dẫn trùng. Core, benchmark, migration, ledger và các adapter provider giữ nguyên.

Dùng Compose project cô lập cùng hai PostgreSQL, MiniStore HTTP, Monitor và Supervisor. Đặt `WEB_ORIGIN=http://web:3000`, `COMMERCE_WEB_ORIGIN=http://commerce-web:3100` và build hai frontend với API origin nội bộ tương ứng. Bật CARO, Adaptive Coordinator, EGCR, VARA, B1 và Shared Reads trong fixture. Dùng DEMO_RULES và LOCAL_MOCK. Giữ Commerce Worker ngoài fixture recovery J07 để xác định tác nhân sync. Chạy [Chromium harness](../../../infra/user_workflow_browser.cjs) trong mạng Compose nội bộ với `UW01_PROJECT`, `UW01_OPERATOR_TOKEN` và `UW01_MERCHANT_PASSWORD` từ env riêng. Harness nhận ID J01–J08 theo dòng lệnh. Dùng `finresolve-uw01-candidate-final` cho J01–J06 và `finresolve-uw01-candidate-workflow` cho J07–J08 để các ca dùng dữ liệu độc lập. Để tái hiện đường J07 từ Business sau khi đồng bộ xong, mở tab Đơn hàng, chọn đúng mã đơn trong receipt, mở Lịch sử sự cố đã phục hồi, chọn Incident rồi chọn Mở hồ sơ Case.

Lệnh chạy trong WSL, từ gốc worktree, dùng Playwright image cục bộ của CARO harness và tệp env riêng nằm ngoài repository.

    docker run --rm --network finresolve-uw01-candidate-workflow_default --env-file /path/to/private-uw01-browser.env -v "$PWD/FinResolve/infra/user_workflow_browser.cjs:/browser/user_workflow_browser.cjs:ro" finresolve-caro-browser:local node /browser/user_workflow_browser.cjs J07 J08

Đưa JSON receipt đã lọc vào stdin của [harness PostgreSQL](../../../infra/user_workflow_acceptance.py) với mode `shop` hoặc `finresolve` trong backend tương ứng.

MiniStore đạt 63 hồi quy PostgreSQL và 2 test checkout khi chạy lại trên bản cuối. Hai frontend đạt lint, typecheck, production build và lần lượt 10 test MiniStore, 51 test FinResolve. Runtime Acceptance mặc định chạy CARO-off. Bằng chứng CARO-on đến từ hai Compose project tại máy local. Runtime Acceptance trên SHA trước phát hiện tiêu đề Approvals không còn khớp bài test cũ. SHA triển khai giữ lại tiêu đề quen thuộc, Chromium kiểm tra lại tiêu đề và nút Refresh theo đúng scope.

Lookup chưa thấy đơn sẽ giữ yêu cầu checkout ở trạng thái chưa xác định. Complaint và refund request dùng guard ở giao diện và đọc lại bản ghi nguồn. Phiên nghiệm thu dùng text và mã tham chiếu cho khiếu nại. Hosted provider dùng fixture và phạm vi này kết thúc trước giao dịch live, refund execution hoặc triển khai công khai.

## Kiểm tra sau review — ZaloPay Shared Sandbox

- Đã tái hiện `paymentAffordances()` trả sai `false` cho đơn `PENDING_PAYMENT` với payment `INITIATED + INTENT`. Trong `hosted.py`, `INTENT` được tạo với `dispatches=0`. Adapter khóa và kiểm tra lại số dispatch qua endpoint thuộc phiên khách.
- UI cho phép dispatch lần đầu với đúng trạng thái và provider ZaloPay Shared. `IN_FLIGHT` và `UNKNOWN` tiếp tục ở chế độ đọc lại và đối soát. Stripe giữ đường retry hiện hữu. Phạm vi Query-only demo và quyền refund giữ nguyên.
- **11 test frontend**, **38 test backend trên PostgreSQL** và **Chromium J02, J03, J04** đều qua. Browser gửi đúng một POST khi nhấn hai lần trong ca INTENT. Sau khi nhận IN_FLIGHT hoặc UNKNOWN, UI ẩn cả nút resume lẫn đường mở checkout. Hosted provider dùng HTTP fixture.
- Đối chiếu main và bảy nhánh của nhóm không thấy đường dẫn trùng hay thay đổi contract checkout liên quan. Chi tiết SHA và receipt nằm trong [ACCEPTANCE.json](ACCEPTANCE.json). [Checks của nhánh](https://github.com/Phat-le2005/momo/actions?query=branch%3Afeat%2Fuser-workflow-completion-uw01)
