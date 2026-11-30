# Benchmark điều tra Case song song

Benchmark dùng endpoint điều tra Case của FinResolve và hai nhánh đọc đơn, thanh toán. Mỗi nhánh mở phiên PostgreSQL riêng. Sau khi đọc, nhánh A hoặc B có thể gửi Gemini ngay. Backend đối chiếu kết quả theo bộ bằng chứng đã đọc, rồi chạy planner theo quy tắc, Policy và Verifier hiện có. Kết quả Gemini là nhận xét có cấu trúc trên bằng chứng; backend dùng dữ liệu nguồn để quyết định nghiệp vụ.

| Nhánh | Cách chạy |
|---|---|
| A | Hai nhánh đọc và đánh giá Gemini lần lượt. |
| B | Hai nhánh đọc và gọi Gemini đồng thời. |
| C | Hai nhánh đọc đồng thời. Ca có bằng chứng thanh toán duy nhất, xác thực và khớp đơn giữ đủ dữ kiện để planner theo quy tắc xử lý. Provider timeout giữ UNKNOWN. Ca còn mơ hồ được đánh giá chung bằng một prompt. |

Runner kiểm tra SHA-256 của hai prompt giữa A và B trên mỗi fixture. Bằng chứng không đưa mã định danh khách, key hoặc raw claim vào prompt. Tất cả trạng thái nghiệp vụ, bao gồm ca cần đồng bộ, được kiểm tra trên PostgreSQL riêng. Xác minh đồng bộ gọi API phê duyệt sandbox, API thực thi và đọc lại báo cáo Case.

Bộ sáu ca gồm đơn đã đúng, thanh toán cần đồng bộ, thiếu thanh toán, hai giao dịch cùng khớp, provider timeout và hoàn tiền trùng. Mỗi lượt tạo phiên MOCK mới. Mức chồng thời gian dùng mốc HTTPX gửi `generateContent` đến khi nhận headers. Ledger đếm `countTokens` và `generateContent` riêng. Số đo điều tra bắt đầu tại `POST /cases/{id}/investigate` qua TestClient. Thời gian đến kết quả còn gồm các bước phê duyệt và đọc lại cần thiết trong sandbox. Trình chạy chờ cửa sổ quota trước khi bắt đầu đồng hồ và lưu thời gian chờ ở `pacing_ms`.

## Chạy lại

Dùng database PostgreSQL riêng đã migrate, có tên kết thúc bằng `_test`. Chế độ offline dùng reviewer kiểm tra hợp đồng trong process nên kết quả provider được để trống. Chế độ live dùng pool Gemini đang hoạt động với giới hạn rate của nó, tắt retry trong benchmark và giữ riêng ledger quota trên PostgreSQL của gateway. Shared Memory giữ cùng điều kiện tắt trong các lượt benchmark để tránh lệch do lịch sử.

```powershell
$backend = (Resolve-Path 'FinResolve/backend').Path
$evidence = (New-Item -ItemType Directory -Force 'Phuc/finresolve_benchmark_v2/validation/local/case-parallel-new').FullName
$qa = 'postgresql+psycopg://finresolve@finresolve-memory-db:5432/finresolve_test'
docker compose --env-file FinResolve/infra/.env -f FinResolve/infra/docker-compose.yml run --rm --no-deps -T -v "${backend}:/app:ro" -v "${evidence}:/evidence" -e "CASE_PARALLEL_TEST_DATABASE_URL=$qa" api python -m scripts.benchmark_case_parallel --mode offline --output /evidence/offline.json
docker compose --env-file FinResolve/infra/.env -f FinResolve/infra/docker-compose.yml run --rm --no-deps -T -v "${backend}:/app:ro" -v "${evidence}:/evidence" -e "CASE_PARALLEL_TEST_DATABASE_URL=$qa" api python -m scripts.benchmark_case_parallel --mode live --output /evidence/live-pilot.json
docker compose --env-file FinResolve/infra/.env -f FinResolve/infra/docker-compose.yml run --rm --no-deps -T -v "${backend}:/app:ro" -v "${evidence}:/evidence" -e "CASE_PARALLEL_TEST_DATABASE_URL=$qa" api python -m scripts.benchmark_case_parallel --mode live --remaining --output /evidence/live-remaining.json
```

Pilot live dùng ca cần đồng bộ và hai giao dịch cùng khớp. Chạy bốn ca tiếp theo sau khi pilot đạt và quota còn đủ. Mỗi phiên bản được thử opt-in trong runner qua endpoint hiện có.

## Kết quả đo ngày 30/11/2026

Đã chạy đủ 18 lượt offline và đủ 18 lượt so sánh live với `gemini-3.5-flash-lite`, dùng nguồn nghiệp vụ MOCK. Median trong bảng tính từ lúc bắt đầu request điều tra đến khi có trạng thái nghiệp vụ, gồm phê duyệt và đọc lại sandbox khi cần.

| Cấu hình | Đúng nghiệp vụ | Đánh giá hợp lệ hoặc xử lý bằng quy tắc | Median điều tra | Median đến kết quả | Sinh phản hồi | Đếm token | Tổng HTTP Gemini | Token |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| A | 6/6 | 5/6 | 2.128,74 ms | 2.230,78 ms | 12 | 12 | 24 | 3.467 |
| B | 6/6 | 5/6 | 1.410,72 ms | 1.514,62 ms | 12 | 12 | 24 | 3.447 |
| C | 6/6 | 6/6 | 101,16 ms | 221,69 ms | 2 | 2 | 4 | 784 |

- A và B có cùng hash prompt và cùng hai generation ở từng ca. Các lượt B chồng thời gian từ 614,28 đến 812,50 ms. Median đến kết quả ở B thấp hơn A 32,1%.
- C dùng một generation ở mỗi ca thiếu bằng chứng và hai giao dịch cùng khớp. Bốn ca còn lại dùng quy tắc có xác minh nguồn. C giảm 20/24 HTTP request Gemini so với B, tương đương 83,3%.
- Ở ca timeout, A và B đều giữ đúng UNKNOWN. Một phản hồi Gemini ở mỗi cấu hình không đạt JSON schema đánh giá. C giữ UNKNOWN qua tín hiệu timeout xác thực và không gọi Gemini. Lượt live vì vậy không đạt trọn vẹn cổng kiểm tra phản hồi.
- Bản ghi ban đầu của nhánh B trên ca hai giao dịch có lỗi khởi tạo đồng thời `supervisor_states` khiến một generation chưa gửi. Sau khi xử lý tranh chấp bằng savepoint PostgreSQL, chỉ chạy lại nhánh lỗi. Bảng dùng lượt chạy lại với prompt khớp A. Tổng tiêu thụ cả đợt gồm nhánh lỗi là 27 generation và 28 lượt đếm token, không có retry tự động.
- 52 kiểm thử backend đạt của bộ Case, Gateway và luồng sáu bước. Các cấu hình mới chạy trong benchmark opt-in trên database nghiệp vụ thử nghiệm. Cả sáu ca dùng dữ liệu MOCK và mẫu đo nhỏ.

Kết quả từng ca, khoảng thời gian HTTP, timeline nhánh và ledger nằm trong `Phuc/finresolve_benchmark_v2/validation/local/case-parallel-20261130`. Dùng `summary.json` để xem tổng hợp. Các file `live-pilot.json`, `live-pilot-b-rerun.json` và `live-remaining.json` lưu cả nhánh chưa đạt ban đầu.
