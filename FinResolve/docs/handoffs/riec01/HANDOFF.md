# RIEC-01 — Bàn giao

**Candidate tích hợp** trên `integration/riec01-release-experience`. Quyết định merge được công bố trong PR sau khi các check trên head mới nhất hoàn tất.

| Mốc | SHA |
| --- | --- |
| Main đã xác minh | `8c0d1b1cb4df1b82e8f86b504a1d95b7e28d7faa` |
| UW01 | `e4679590c10e0604c480add1c035c7cd1ffe9ffb` |
| UX01 | `32d28fc401f91a3ffbe3910841c7a803ecf933b9` |
| Tổ tiên chung | `fad694a09cbd508ce146b61a4e3c0c579ea4f356` |
| Merge thuần | `a8f6389d5ef2d648de41a20ffabeb9ed357fdf1e` |
| Cây merge thuần | `5c05d7e883a2140241de6932fa4255adf6f31174` |
| Implementation | `4beb5d903af1295731d59d9277b9b515f12be9d0` |
| Cây implementation | `299fcf8f90d401675407181e29f87f2f217357e5` |

Merge thuần đối chiếu 2.113 path theo mode, loại và blob. Main có 519 path thay đổi, UW/UX có 58 path và giao nhau bằng 0. `Phuc/**`, FinResolve backend, Docker Compose mặc định, MiniStore backend sau merge và logic payment UW01 được xác minh bằng so sánh cây.

- Tổng quan ưu tiên việc cần xử lý. Mobile menu hiện chế độ và tình trạng nguồn. Case và Agent Console đọc bản ghi điều phối theo phạm vi, tách trạng thái Case, lý do dừng, kế hoạch, kết quả thực thi và số lượt đọc.
- Merchant Center tách danh sách trống khỏi lỗi nguồn. Checkout hiện thông báo kết quả đọc lại với màu trung tính. Dữ liệu và quyền gửi lệnh giữ theo contract UW01.
- FinShop CI chạy tất cả unit test hiện có. Benchmark CI chạy trên PR vào main. Hồi quy giữ nguyên job và oracle.

Hai profile Compose cô lập dùng hai PostgreSQL và mạng nội bộ. L chạy mặc định với CARO tắt. A chạy Supervisor, CARO, B1, Shared Reads, EGCR và VARA. Dữ liệu là LOCAL_MOCK. Hai ca gọi model chỉ dùng HTTP mock và được ghi rõ trong receipt. Bộ hosted payment của Chromium dùng HTTP fixture.

[Ma trận local](ACCEPTANCE.json) · [Bằng chứng local](LOCAL_RECEIPTS.json) · [Kiểm tra cây](SOURCE_INTEGRITY.json) · [Runbook demo](RUNBOOK_DEMO.md) · [Visual review](VISUAL_REVIEW.md)

Dừng trước merge. Nếu cần rollback sau khi chủ repo merge, tạo PR revert merge commit với parent thứ nhất là main. Kiểm lại CI và runtime trên branch rollback. Hạ tầng và dữ liệu nghiệp vụ giữ nguyên trong rollback code.

Ca D1 chạy lại trên PostgreSQL cô lập mới cho thấy bản ghi điều tra dừng ở COMMERCE_RECOVERY_READY. Kết quả khôi phục VERIFIED có receipt riêng. D3 mở đúng run theo Case và world, với trace PARTIAL. Kiểm tra admission và dùng chung lượt đọc dựa trên receipt B1/G2.
