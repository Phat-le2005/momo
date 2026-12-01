# Bằng chứng kiểm thử CARO

## Baseline

- Main `4c4abbeb53b308aa594e925a18de1c66316a344e`. [CI baseline](https://github.com/Phat-le2005/momo/actions/runs/46688574138) và [Runtime baseline](https://github.com/Phat-le2005/momo/actions/runs/46688574262) thành công.
- Worktree riêng, đối chiếu sentinel trước thao tác ghi. Graphify đối chiếu AST cục bộ với source và test, 27 file Python được trích xuất ở lượt cập nhật trước candidate. Artifact đồ thị ở ngoài repository.
- Migration thực tế trên hai PostgreSQL khác nhau là `0026_caro_workspace` và `0be2b6131290`. Hai database có volume Compose riêng.

## PostgreSQL và kiểm tra tĩnh

- FinResolve — 56 pass trong nhóm `test_caro.py test_vara.py test_egcr.py test_prompt12_continuous_monitor.py` tại vòng tích hợp. Nhóm CARO chạy tập trung sau thay đổi guard và regime, 6 pass. Số này trùng nhóm ở lượt chạy trên và được ghi riêng.
- MiniStore — 5 pass trong `test_prompt13_recovery.py test_commerce_acceptance.py` sau Alembic upgrade trên DB test riêng.
- Ruff check và format trên danh sách tệp sửa, mypy trên ứng dụng của hai backend. Docker build frontend production hoàn thành biên dịch và kiểm tra TypeScript.
- Lượt CI ban đầu dừng ở Ruff format trên lambda mới. Đổi sang predicate có tên và xác nhận Ruff toàn FinResolve đạt trên SHA cuối. Chromium sử dụng sessionStorage của Experience và assertion giới hạn thông báo lỗi CARO.

## Compose CARO-on

Dùng mạng Docker internal, các flags CARO, Coordinator, EGCR, VARA và B1 được bật trên lane cần thiết. Model dùng DEMO_RULES, Gateway tắt và môi trường chỉ có LOCAL_MOCK. Commerce Worker tạm dừng trong phép thử sync để phân biệt tác nhân.

| Hành trình | Kết quả local | Bằng chứng |
|---|---|---|
| D01 | CONFIRMED; VERIFIED_RECOVERY | Root v4 `ADP-2bc52c8c…` có 3 canonical refs. Lệnh `RCMD-D7B700F5D8` có trạng thái VERIFIED, certainty COMMAND_EXECUTION_VERIFIED. Khoảng 1.695 ms từ tạo root đến event xác minh. 3 physical reads, 3 logical admissions/charged, 0 denied/refunded, 0 COUNT và 0 GENERATE. |
| D03 | Tiếp nhận vẫn chưa VERIFIED; thao tác merchant PROCESSING → SHIPPED; monitor xác minh → DONE | `caro_acceptance.py` dùng Merchant Center API theo credential riêng, qua HTTP giữa FinResolve và MiniStore. |
| Chứng từ | 274.000 VND, phí nhập 1.000 VND, payout 273.000 VND, ghi có 272.800 VND; chênh lệch −200 VND. Bản thay thế 273.000 VND đưa work item sang DONE. | Exact payment GET qua source; duplicate cùng ref/nội dung; preview nhận 403. Nhãn IMPORTED/SYNTHETIC giữ nguyên. |
| OCR và khiếu nại | Receipt synthetic qua Tesseract thật giữ nhãn CLAIM. Claim mâu thuẫn tạo REQUEST_INFORMATION, công việc OPEN và kết quả INSUFFICIENT_EVIDENCE. | HTTP upload → durable event → scan → API hộp công việc. Chưa chứng minh lượt gọi G1 có ích. |
| Chromium | Tải hai tệp CSV qua form thật, thấy chênh lệch và tiếp nhận việc Finance. | Playwright Chromium trên mạng internal, cùng API và dữ liệu Compose. Kết quả lệnh là CARO Chromium uploaded both statements and acknowledged a Finance work item. |
| Độ phủ | Lượt cuối ghi 3 thanh toán terminal và 1 chưa kết thúc, regime LIVE, sample nhỏ nên tỷ lệ để trống. Sau 7 giao dịch LOCAL_MOCK FAILED, denominator là 10, failure rate 0,70 và giao dịch chưa kết thúc vẫn đứng riêng. | Checkout và mock-pay thật qua MiniStore → scan → `/api/v1/experience/caro/health`. Test guard cho coverage thiếu, cửa sổ chuyển chế độ và cohort thiếu liên kết. |

Lượt xác nhận ở source SHA cuối còn ghi root `ADP-49aba5ed…`, cùng 3 canonical refs, 3 physical/logical reads, 0 COUNT và 0 GENERATE. Con số đọc tính theo ledger G2. Ngoài ledger còn các GET kiểm tra revision lúc mở root và trước lệnh, safety planning và independent read-back. Chưa có số tổng lượt HTTP/latency baseline đo theo cùng fixture đủ để suy ra tiết kiệm. Giao dịch LOCAL_MOCK E2E chạy trên đúng hai dịch vụ, không gọi cổng thanh toán/live model.

## Tái chạy

- Trong PostgreSQL cô lập, chạy `pytest -o addopts= -q -p no:cacheprovider` với các file ở trên. Không đặt TEST_DATABASE_URL vào database chứa dữ liệu demo.
- `FinResolve/infra/caro_acceptance.py` chạy trong Supervisor container của Compose internal. Đặt `CARO_ACCEPTANCE_PROJECT` đúng project test. Để chạy ca D03, đặt SLA test ≥5s và truyền mật khẩu merchant fixture qua môi trường của worker riêng. Harness đọc token trong phạm vi fixture.
- `FinResolve/infra/caro_browser.cjs` dùng Chromium/Playwright trong mạng internal, web build với API origin nội bộ và backend cho phép đúng web origin. Nạp session test từ stdin. Xem [runbook](MERCHANT_RUNBOOK.md).

Docker Compose CARO-on có 9/9 service healthy khi kết thúc. Hai project CARO riêng đã được dừng sau phép thử, giữ nguyên volumes. Main và môi trường Competition không tham gia phép thử.

[Runtime Acceptance](https://github.com/Phat-le2005/momo/actions/runs/46705832138) thành công cho cả hai cấu hình B1 trên SHA `ce6ecad5b35bf683ce91be01b92888d5534005d8`. Workflow này kiểm tra đường mặc định CARO-off. Bằng chứng CARO-on dựa vào Compose, PostgreSQL và Chromium riêng ở trên.

[CI](https://github.com/Phat-le2005/momo/actions/runs/46705831117) đang chạy ở thời điểm lập handoff trên cùng SHA nguồn.

Các gate và workflow đối chiếu SHA nằm trong [ACCEPTANCE.json](ACCEPTANCE.json).
