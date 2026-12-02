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

[CI](https://github.com/Phat-le2005/momo/actions/runs/46705831117) thành công trên cùng SHA nguồn, 5/5 job.

Các gate và workflow đối chiếu SHA nằm trong [ACCEPTANCE.json](ACCEPTANCE.json).


## Bổ sung nghiệm thu CARO

SHA triển khai `1ad2046f458bd8cbdf9c002641c49803f1f38515`. [CI](https://github.com/Phat-le2005/momo/actions/runs/46785372413) · [Runtime Acceptance](https://github.com/Phat-le2005/momo/actions/runs/46785377278).

| Ca | Kết quả thực tế |
|---|---|
| J-A/J-C/J-E | Compose với hai PostgreSQL, MiniStore HTTP và Supervisor. D01 có 3 physical reads, 3 logical reads, 0 model call và VERIFIED_RECOVERY. D03 có read-back SHIPPED, công việc DONE. Chênh lệch nhập chứng từ −200 VND trở về 0. Chromium tải hai chứng từ và tiếp nhận việc Finance. |
| J-B | Hai order của một khách ở hai trạng thái khác nhau. Supervisor thực hiện 1 COUNT và 1 GENERATE qua G1 HTTP mock. Delta FULFILLMENT tạo 2 B1/G2 receipts và hai facts khác nhau; trạng thái WAIT_INFORMATION. Usage 150 token mô phỏng. Bổ sung mã đúng qua MiniStore HTTP chuyển công việc sang DONE. Exact objective v4 ghi 3 physical reads, 3 logical reads, 3 canonical refs, 0 GENERATE và REVIEW_REQUIRED cho payment INITIATED. Test âm gửi facet ngoài scope và phát sinh 0 source reads. |
| J-D | Dispatcher thật qua fixture HTTP nhận 503 cho 3 đơn; 2 đơn khác nhận 202. Monitor đọc sự kiện nguồn và Workspace trả đúng 3 thành viên. Chưa có canonical B1/G2 dùng chung theo revision và chưa nghiệm thu recovery theo từng member. |
| J-F | Hai cửa sổ LIVE hoàn tất trên Compose. Healthy 0/12 thất bại, backlog 0. Degraded 9/12 thất bại, backlog 3, sinh công việc OPEN và xuất số dedup ở Reports. Low-volume giữ tỷ lệ chưa có mẫu. MiniStore phục vụ 201 refund records qua hai trang, không trùng ID. |
| J-G | Fixture redelivery cần can thiệp qua Supervisor, Policy và MiniStore HTTP. Signed command có COMMAND_EXECUTION_VERIFIED, chờ VERIFYING trước khi dispatcher gửi. Read-back chỉ có đúng một NormalizedEvent từ nguồn push đã xác thực, command VERIFIED. Đối chứng đã có pull tạo 0 lệnh. Test receiver chặn revision stale và trả lại cùng command ID khi replay. Các đối chứng UNKNOWN/refund drift chạy trên hồi quy liên quan; chưa có cùng kịch bản đứt transport/refund drift trên toàn đường CARO-on. |

FinResolve 25 test tập trung và MiniStore 8 test tập trung đạt, ngoài vòng rộng hơn đã chạy trước. Ruff và mypy đạt trên phần được kiểm tra. Hai production frontend build đạt TypeScript. Migration FinResolve `0027_caro_delivery_revision` và MiniStore `9b905da51e14` đã áp dụng trên các database thử riêng. Graphify AST quét 324 file code, artifact ở ngoài Git. Kiểm thử không sử dụng model API hay provider thanh toán live.

Actions trên đúng SHA triển khai hoàn tất. FinResolve CI đạt 5/5 job. Runtime Acceptance đạt 2/2 cấu hình B1 on/off với CARO-off. Các kết quả Compose CARO-on được kiểm chứng riêng như bảng trên.

Phép thử thêm cho UNKNOWN-after-dispatch trên bộ dữ liệu đã tích lũy bị giữ ở bước enqueue do giới hạn Case. Không ghi nhận lần đó như một lệnh đã gửi hay một lần đối soát UNKNOWN thành công. Thử đối chứng refund theo cửa sổ Compose bị dừng khi fixture hết tồn kho. Test PostgreSQL vẫn xác nhận phép phân biệt số refund theo thời gian với tỷ lệ theo cohort.


## Nghiệm thu critical path

Candidate `d3bb5bd65f87c42675b6ca4b4229d5294ca36efc`. [CI 5/5](https://github.com/Phat-le2005/momo/actions/runs/46819350806) · [Runtime Acceptance 2/2, B1 on/off](https://github.com/Phat-le2005/momo/actions/runs/46819355510). Runtime workflow kiểm tra cấu hình CARO-off mặc định. Các journey bên dưới chạy với CARO-on và fixture riêng.

| Journey | Bằng chứng |
| --- | --- |
| J-D | Batch MiniStore trả 503 cho 3 đơn. Hai đối chứng trả 202 và không vào nhóm. Một lượt đọc vật lý, ba lượt đọc logic và hai cache hit. Cả ba Case dùng Commerce v4; hai sync được xác minh, một dừng ở REVIEW_REQUIRED vì refund exposure. Chromium hiển thị nhóm PARTIAL và từng kết quả. |
| J-F | LIVE khỏe 0/15 thất bại, backlog 0. LIVE suy giảm 9/12 và backlog 3 tạo work OPEN. Refund activity 2→3 khi mẫu tăng 10→15, tỷ lệ giữ 20%. Mẫu nhỏ/rỗng và thiếu G1 ledger để trống. Chromium xác minh Reports hiển thị tổng VND dedup và trạng thái nguồn. |
| J-G | Receiver xử lý đúng một POST trước lỗi transport do fixture tạo. UNKNOWN được đối soát qua một status GET và independent read-back; order tăng đúng một revision. Refund drift tạo một yêu cầu và 0 giao dịch hoàn. Receiver từ chối 409, order version giữ nguyên. |

FinResolve 56 test đạt trên PostgreSQL, gồm hồi quy C02 có G1 mock và G2. Test impact chạy lại đạt. Sau khi tách contract nội bộ, bộ Prompt 17 và G2 đạt 43 test, đồng thời J-D chạy lại đạt trên fixture mới. MiniStore 8 test đạt cùng Alembic, gồm 201 refund rows qua hai trang. Ruff, mypy hai backend và Next.js build đạt. Hồi quy Compose J-A/J-C/J-E kiểm chứng sync v4, trạng thái công việc sau read-back và đối soát −200 VND về 0. Hai lượt CI tiền nhiệm phát hiện lỗi định dạng callback và capability nội bộ xuất hiện trong danh sách benchmark công khai. Candidate cuối dùng task do server tạo với contract riêng. Hai workflow đã chạy lại trên đúng SHA.

Harness `FinResolve/infra/caro_batch_acceptance.py` có hai pha seed/proof, chạy với `PYTHONPATH=/app` khi mount tệp ngoài thư mục app. Harness `caro_recovery_acceptance.py` chạy mỗi mode unknown/drift trong Compose riêng. Harness `caro_report_acceptance.py` dùng hai database độc lập và các cửa sổ LOCAL_MOCK riêng. Tất cả phép thử dùng mạng nội bộ và provider mô phỏng.
