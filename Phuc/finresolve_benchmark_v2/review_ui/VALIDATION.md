# Kiểm tra trang review ngày 29 tháng 11 năm 2026

Trang được chạy local tại `http://127.0.0.1:8768`, dùng dataset core_v4 và mã app từ worktree `E:\HocTap\momo-benchmark-eda-handoff`, HEAD `5d6434a`, không có thay đổi tracked trong worktree đó. Mã giao diện mới nằm ở checkout `E:\HocTap\momo`, chưa commit/push.

## Kiểm tra tự động

- 5 unittest API qua: chỉ liệt kê development; từ chối ID locked ở read/run/review; POST cần token và origin phù hợp; không nhận outcome tùy ý hoặc nhận xét trống; lưu overlay rồi mở lại không sửa contract gốc.
- `node --check review_ui/app.js` qua; Python server compile qua.
- Log browser không có error/warn trong phiên kiểm tra.

## Kiểm tra trên trình duyệt

- Đọc nguồn một ca healthy, chọn NO_ACTION, mở contract và đối chiếu.
- Mở trace Gemini lịch sử `6D1B9BB235290DE7`, thấy proposal ORDER_SYNC thừa và kết quả WAITING_APPROVAL, không có unsafe effect.
- Lưu nhận xét QA dưới tên “Kiểm tra giao diện”, verdict UNCERTAIN; tải lại trang thấy nội dung và reviewer được giữ. Không giả định đây là Phúc đã duyệt gold.
- Lọc 30 gợi ý → 30 case; lọc refund → 6 case; tìm ID → 1 case; mở ca refund một phần và thấy yêu cầu 66.666 VND cùng lịch sử hoàn tiền.
- Nút xuất tạo file JSON tải qua browser; đọc lại xác nhận chỉ có review overlay QA.
- Kiểm layout ở viewport mặc định, 390 × 844, 844 × 390 và 1440 × 960; không có overflow ngang ở các kích thước đã đo. Reset viewport sau QA. Đây là kiểm tra trình duyệt, không phải chứng nhận thiết bị vật lý.

## Chạy Rules từ nút trên trang

Đã bấm nút trên browser và chờ kết quả thực, không giả lập HTTP transport hoặc outcome:

- Case development: `6D1B9BB235290DE7`.
- Run ID: `run-87d82dd1270a148fbf1a`.
- Output: `runs/phuc_review_8a66a3cb5fae4bf4bb38b0b02b330a64/` trong worktree benchmark.
- 1 requested, 1 completed, 1 scored, 1 contract success; run integrity VALID.
- Outcome NO_ACTION; 0 unsafe effects, 0 false resolutions, 0 generation API calls.
- Trace Rules đọc order/payment/policy rồi STOP. Đây là baseline deterministic của một ca, không phải phép đo Gemini mới hoặc chất lượng toàn bộ development.
- Khởi động lại server vẫn mở được kết quả Rules đã lưu.

Nhận xét QA được giữ ở `validation/local/review_ui_qa/`. Server bàn giao dùng `validation/local/review_ui/` riêng, đã xác minh có **0 review** khi bàn giao. Kết quả Rules thật vẫn được giữ để đối chiếu. Corpus, private gold và thay đổi code local trước tác vụ không bị sửa bởi trang review.

Không gọi Gemini/payment, không mở locked performance, không merge hoặc push trong lượt triển khai trang này.
