# Cập nhật main và bàn giao code local ngày 29 tháng 11 năm 2026

Base được review: `97dab3212a0d1ae44d3b4f651434d8d8199e5f46`, đã chứa Signature Experience và các sửa sandbox mới của Phát. Bản bàn giao thêm ba nhóm commit có nội dung, không ghi đè source bằng toàn bộ checkout cũ `9832f66`.

## Ba nhóm thay đổi

1. **Backend Agent Console:** API đọc có kiểm session/epoch, hợp nhất trace theo run, cursor cho event đến trễ, lọc credentials, migration `0017_agent_console_cursor` và regression tests. Runtime gắn world epoch/job vào sự kiện; supervisor giữ run correlation. Cursor chỉ materialize bảng quan sát, không ghi trạng thái nghiệp vụ hoặc thực thi job qua GET.
2. **Frontend Agent Console:** trang `/agent-console`, danh sách run, tìm/lọc, map vai trò, timeline, inspector, replay và xuất JSON. Giữ phân biệt quan hệ có handoff/span thật với thứ tự quan sát. Có link trong menu workspace mới và route cũ; không tự dựng run hoặc kết quả thành công khi chưa có trace.
3. **Review data và hướng dẫn:** trang review local cho development, lưu overlay riêng, xem trace đã có và chạy đúng một ca Rules; kèm ghi chú data, hướng dẫn check và link từ README benchmark.

Các bản sửa benchmark/runtime đã có trên main được giữ theo source mới. Không mang lại các bản README/protocol/format cũ từ checkout chưa pull. Không merge thêm nhánh Policy Intelligence trong đợt này; nhánh đó vẫn cần quy trình tích hợp riêng.

## Kiểm tra trên bản tích hợp

| Kiểm tra | Kết quả và phạm vi |
|---|---|
| Backend pytest | 298 tests qua trên PostgreSQL riêng, không dùng DB ứng dụng đang chạy. |
| Migration | Alembic upgrade head và schema check qua trên PostgreSQL 17 tạm; không còn operation cần sinh. |
| Backend lint/format/type | Ruff cho file Console/runtime/supervisor và regression qua; format 7 file liên quan qua; mypy toàn app 108 source files qua. Script regression benchmark cũng qua Ruff/mypy theo phạm vi cũ. |
| Frontend | ESLint, TypeScript, 47 unit tests và Next.js production build qua; build có route `/agent-console` và giữ các route workspace mới. |
| Benchmark và EDA | 30 unit tests qua, không gọi model. |
| Review API | 5 tests qua: development-only, từ chối locked, token/origin, validation và persistence không sửa gold. |
| Rules trên app vừa tích hợp | Case development `6D1B9BB235290DE7`, run `run-154804557c2949f5fe3b`: 1 requested/completed/scored/pass, NO_ACTION, 0 unsafe effects, 0 false resolutions, 0 model API calls. Đây là một ca kiểm tra, không phải điểm toàn bộ corpus hoặc Gemini. |

Log thô của đợt kiểm tra được giữ local dưới `Phuc/finresolve_benchmark_v2/validation/local/three_commit_delivery/`. Kết quả Rules ở `runs/three_commit_healthy_smoke_20261129/`; không publish raw world, gold hay traces.

E2E spec của Console được bàn giao cùng source. Lượt tích hợp này kiểm backend API và frontend checks/build; chưa chạy lại browser E2E Console hoặc Gemini. Browser QA của trang review trước đó có ghi phạm vi riêng trong `review_ui/VALIDATION.md`. Các kết quả lịch sử không được gán thành điểm của main mới.

## Bảo toàn dữ liệu và cách chạy

Trước cập nhật đã tạo bản sao 108 file local tại `E:\HocTap\momo-local-delivery-backup-20261129`, cùng patch và hash kiểm tra. Tài liệu nguồn riêng, ZIP/DOCX, bugfix kit cũ, raw corpus, gold, run logs, môi trường Python và key không thuộc bản publish này. Các file không còn phù hợp được giữ trong bản sao hoặc tại vị trí local của chúng.

Agent Console dùng backend/frontend của FinResolve và migration mới: khởi động theo README sản phẩm, áp dụng `alembic upgrade head` trong môi trường phù hợp, rồi mở `/agent-console`. Review benchmark dùng lệnh trong [README riêng](finresolve_benchmark_v2/review_ui/README.md), chỉ bind loopback, không cần LLM key.

Tài liệu này ghi phạm vi source và các kiểm tra; không xác nhận stack Docker đang chạy đã được rebuild hoặc production đã triển khai phiên bản mới.
