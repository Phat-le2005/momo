# Tự thử FinResolve sáu bước trong khoảng 5 phút

Mở **[workspace local](http://localhost:3000/experience)** trong cùng một tab.
Nếu vừa cập nhật bản chạy, tải lại bằng Ctrl+F5. Không cần API key, token quản trị
hoặc thay `.env` để chạy các tình huống MOCK. Nhãn **Chỉ xem** trên header nói về
quyền điều khiển MiniStore; khu vực thử một đơn MOCK dùng dữ liệu riêng của phiên.

## 1. Chạy và duyệt một đơn

1. Trong khối **Từ bằng chứng đến kết quả được kiểm chứng**, chọn
   **Payment đã xác thực, đơn chưa đồng bộ**. Giữ seed `20261130`.
2. Bấm **Chạy thử một đơn MOCK** một lần. Có chống bấm đúp và khóa chống gửi trùng.
   Hệ thống tạo thêm đúng một đơn 250.000đ và một case, giữ các dữ liệu trước đó.
3. Đợi thẻ **Kết quả xử lý** báo **Chờ phê duyệt**. Ban đầu là PENDING;
   payment MOCK SUCCESS được đọc từ nguồn; chưa có execution.
4. Đọc sáu thẻ Observe → Protect → Investigate → Recover → Verify → Explain.
   Bấm **Phê duyệt mô phỏng** (có thể dùng Tab và Enter).
5. Worker chạy gateway, kiểm lại policy và đọc lại dữ liệu. Kết quả cần thấy:
   **Đã kiểm chứng**, `PENDING → PAID`, case `RESOLVED`, **1 execution · PASSED**.
   Nếu chưa đạt hậu điều kiện, hệ thống phải giữ kết quả chưa đạt/chưa xác định.

## 2. Mở bằng chứng và xuất hồ sơ

- **Bằng chứng nguồn, đề xuất và hậu điều kiện** mở dữ kiện, proposal, approval,
  execution và read-back đã lọc bí mật.
- **Mở bằng chứng và nhật ký hồ sơ** cuộn tới log **toàn hồ sơ**. Lượt điều tra và
  job thực thi có run ID riêng; một đơn có thể có nhiều lượt xử lý.
- Lọc **Vai trò** hoặc nhập ô tìm sự kiện. Bấm dòng sự kiện để xem Input / Output.
  Nếu chỉ thấy một vai trò hoặc ít dòng, bấm **Bỏ lọc**. Xem số đang lọc/tổng,
  trạng thái đã tải đủ lịch sử hiện có và nút **Xem thêm lịch sử** nếu cần.
- Bấm **Xuất log toàn hồ sơ**. JSON có `schema_version`, `summary_vi`, tất cả
  sự kiện và các ID liên quan, kể cả những dòng đang bị lọc trên màn hình.
- **Xem nhật ký Agent** mở Console trong cùng tab, chọn nguồn Guardian, lọc đúng
  case và chọn đúng run điều tra. Console xuất **một run**; workspace xuất **toàn
  hồ sơ**. Bản đồ phân biệt đường theo thứ tự log với liên kết có bản ghi.
- **Về Guardian** quay lại workspace. Dùng **Hồ sơ đã chạy trong phiên** để mở
  lại các case đã chạy bằng UI; không tự khởi chạy lại model khi chỉ mở trang.

## 3. Thử bốn tình huống còn lại

Chọn tình huống rồi bấm **Chạy thử một đơn MOCK**. Không cần reset dữ liệu.

| Chọn | Cần thấy |
|---|---|
| Đơn đã đúng | **Không cần hành động**, PAID → PAID, 0 execution; Recover không cần thực hiện sau read-back |
| Claim thiếu bằng chứng | **Chờ bằng chứng**, WAITING_EVIDENCE; không tự xác nhận đã thanh toán |
| Hoàn tiền lặp | **Bị chặn** / review; đơn giữ REFUNDED, không tạo refund mới |
| Timeout nguồn MOCK | **Chưa xác định**, UNKNOWN_OUTCOME; đây là fault injection MOCK, cần đối soát và không retry ghi |

Seed và `fixture_version=one-order-mock/1` được ghi trong JSON. Các tình huống
hiện tại có dữ kiện cố định; cùng seed/phiên bản tạo cùng hình dạng nghiệp vụ,
nhưng mỗi lần chạy chủ động mới có ID riêng. Gửi lại cùng khóa thì dùng đúng ID cũ.

## 4. Session, lỗi và phạm vi

- Dùng cùng tab từ workspace sang Console. URL chỉ chứa case/run/source công khai,
  không cấp quyền xem dữ liệu cho người nhận link.
- Đổi nguồn Console sẽ tải lại, bỏ selection, cursor và bộ lọc case cũ. Hai nguồn
  có thể cùng phiên nếu workspace hiện tại đã đồng bộ credential hợp lệ.
- Nếu link khác phiên, đã hết hạn hoặc thuộc epoch cũ: mở workspace hiện tại và
  chạy tình huống mới; không sao chép token từ database hay đưa token lên URL.
- Nếu phê duyệt lỗi/hết hạn hoặc nguồn/version đã thay đổi: đọc thông báo và bằng
  chứng; không thử ghi lại mù quáng. Worker heartbeat và read-back phải được kiểm tra.
- Đây là demo MOCK; không chứng nhận VNPAY/refund provider hay autonomous recovery
  MiniStore. Xem báo cáo nghiệm thu để biết các phần PASS/PARTIAL/NOT_RUN.

## 5. Khởi động lại khi cần

Chạy từ `E:\HocTap\momo` bằng PowerShell, dùng cấu hình hiện có:

```powershell
docker compose --env-file FinResolve/infra/.env -f FinResolve/infra/docker-compose.yml up -d --wait
```

Workspace: http://localhost:3000/experience · Console: http://localhost:3000/agent-console?source=guardian
API readiness: http://localhost:8000/readyz · MiniStore: http://localhost:3100
