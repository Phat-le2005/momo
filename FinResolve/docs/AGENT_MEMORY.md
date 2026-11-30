# Bộ nhớ của các Agent FinResolve

FinResolve lưu hai loại bộ nhớ trong PostgreSQL. Bộ nhớ chia sẻ giữ tiến độ và kết quả đọc của một lượt xử lý. Kho kinh nghiệm lưu các kết quả đã qua kiểm chứng để gợi ý cho hồ sơ mới. Hệ thống dùng Taskforce, planner, worker và cổng thực thi hiện có.

```mermaid
flowchart LR
  A[Hồ sơ hoặc sự cố] --> B[Truy xuất ca đã kiểm chứng]
  A --> C[Khởi tạo checkpoint theo phiên và lượt chạy]
  B --> D[Finance / Operations / Risk / Support]
  C --> D
  D --> E[Điều phối viên gộp kết quả đọc]
  E --> F[Policy, quyền và phê duyệt]
  F --> G[Thực thi và đọc lại nguồn]
  G -->|Có bằng chứng kiểm chứng| H[Lưu kinh nghiệm PostgreSQL]
  G -->|Chưa chắc chắn hoặc thất bại| I[Giữ trạng thái và yêu cầu theo dõi]
```

## Vòng đời và phạm vi

| Bước | Hành vi |
|---|---|
| Khởi tạo | `agent_memory_runs` dùng khóa `session_id / case_id / run_id`, kèm `world_epoch`, chế độ và phiên bản đầu vào. Taskforce nhiều hồ sơ dùng một hồ sơ đại diện trong cùng Incident. |
| Đọc và cập nhật | Checkpoint chứa mã nguồn, số lần đọc theo trạng thái, đánh giá rủi ro, quyết định khuyến nghị và mã giải thích. Mỗi lần ghi phải khớp phiên bản hiện tại. Hai writer cùng ghi một phiên bản thì chỉ một writer thành công. |
| Tuần tự | Planner nhận tối đa ba checkpoint gần nhất. Taskforce nhận kết quả của các vai trò đã chạy trước nó. |
| Song song | Finance, Operations và các vai trò đã chọn có thể đọc nguồn cùng lúc bằng các DB session riêng. Điều phối viên gộp theo thứ tự vai trò. Phần tổng hợp bằng LLM vẫn tuần tự, đi qua giới hạn lượt gọi và token hiện có. |
| Phục hồi | Nếu lỗi đọc làm gián đoạn Taskforce, các checkpoint đã commit vẫn tồn tại. Một lượt khôi phục dùng cùng `run_id`, scope và phiên bản đầu vào. Hệ thống đọc lại nguồn trước khi phát hành kết quả. Checkpoint giữ mã bằng chứng và tiến độ để tham khảo trong lần thử lại. |
| Kiểm chứng | `ActionExecutor` chỉ đưa ca vào kho khi bản ghi thực thi và `Verification/PASSED` khớp với phiên bản hoàn tất. Luồng Commerce đối chiếu thêm lệnh `VERIFIED` và sự cố `RECOVERED` cùng scope. |
| Truy xuất | Tách theo phiên, cửa hàng và nguồn `MOCK` hoặc `COMMERCE`. Lọc theo mã ca, loại sự cố và phiên bản policy. Điểm xếp hạng kết hợp loại ca với cosine trên các khái niệm nghiệp vụ Việt/Anh. Nhãn tham chiếu lấy từ hành động đã kiểm chứng. Tool `get_incident_experience` gắn scope theo hồ sơ và chỉ trả gợi ý. |
| Vô hiệu | Đổi epoch làm checkpoint cũ không được phục hồi. Đổi phiên bản ca hoặc có bản ghi kiểm chứng mới hơn loại ca cũ khỏi truy xuất theo chứng minh. Có thể vô hiệu tường minh bằng hàm lưu trữ phía backend. |

Migration `0018_agent_memory` thêm bảng checkpoint và bổ sung thông tin chứng minh vào `incident_experiences`. PostgreSQL 16 đang dùng được giữ nguyên. Xếp hạng dùng loại ngoại lệ và từ đồng nghĩa nghiệp vụ, chưa dùng vector embedding hay pgvector. Các bản ghi kinh nghiệm cũ thiếu mã kiểm chứng chỉ có thể xuất hiện qua công cụ kinh nghiệm cũ. Chúng không xuất hiện trong bộ nhớ dùng cho planner mới.

Checkpoints và kết quả cũ là thông tin tham khảo. Cổng thực thi vẫn kiểm tra dữ liệu hiện tại, phiên bản, chính sách, idempotency và phê duyệt. Hỏng truy xuất có log `FALLBACK` và planner tiếp tục từ bằng chứng đang có.

## Chạy local và xem kết quả

Từ thư mục repo, sau khi xác nhận stack local đang chạy:

```powershell
docker compose --env-file FinResolve/infra/.env -f FinResolve/infra/docker-compose.yml build api worker web
docker compose --env-file FinResolve/infra/.env -f FinResolve/infra/docker-compose.yml up -d --no-deps --wait api worker web
```

API áp dụng migration khi khởi động. Compose mặc định bật hai bộ nhớ. Có thể đặt `MEMORY_SHARED_ENABLED`, `MEMORY_PERSISTENT_ENABLED` và `MEMORY_EXECUTION_MODE=SEQUENTIAL|PARALLEL` trong cấu hình local. Thay flags và tái tạo API/worker để chuyển cấu hình.

Mở [Workspace FinResolve](http://localhost:3000/experience). Tạo một Case bằng khối sáu bước rồi mở **Bộ nhớ hồ sơ** để xem checkpoint, phiên bản, vai trò và mã bằng chứng. Để test việc dùng lại kinh nghiệm, chọn **Payment đã xác thực, đơn chưa đồng bộ**. Chạy ca, bấm **Phê duyệt mô phỏng** và đợi **Đã kiểm chứng**. Trong cùng phiên, chạy ca **Claim thiếu bằng chứng thanh toán**. Mở lại **Bộ nhớ hồ sơ** để xem ca cũ trong lịch sử và đối chiếu kết quả **Chờ bằng chứng** của ca mới.

## API

Các route dùng phiên hiện tại qua `X-Demo-Session`. Quyền truy cập hồ sơ được kiểm tra trước khi đọc bộ nhớ hay chạy Taskforce.

| Route | Mục đích |
|---|---|
| `GET /api/v1/cases/{case_id}/memory` | Trả flags, checkpoint của epoch hiện tại và kết quả truy xuất lịch sử. Bộ lọc tùy chọn là `run_id`, `related_case_id`, `incident_type`, `policy_version`. |
| `POST /api/v1/incidents/correlate?execution_mode=PARALLEL` | Gom sự cố và chạy Taskforce theo chế độ chọn. Có thể chọn `SEQUENTIAL`. |
| `POST /api/v1/incidents/{incident_id}/taskforce?execution_mode=PARALLEL` | Chạy Taskforce trên một sự cố có sẵn. Truyền thêm `resume_run_id` để tiếp tục checkpoint được trả trong lỗi `TASKFORCE_ROLE_READ_FAILED`. Nếu epoch hoặc đầu vào đổi, kết quả trả về yêu cầu bắt đầu lượt mới. |

Truy cập route GET để kiểm tra memory không tạo tác vụ xử lý tài chính. Route Taskforce dùng tập công cụ đọc và kế hoạch khuyến nghị của các vai trò.

## Log, số đo và benchmark

```powershell
docker compose --env-file FinResolve/infra/.env -f FinResolve/infra/docker-compose.yml logs --no-log-prefix api worker | Select-String '"memory_operation"'
```

Các dòng JSON dùng `trace_id` theo lượt, kèm `case_id`, `run_id`, vai trò, loại sự kiện, phiên bản memory, độ trễ và token khi có dữ liệu từ adapter. Log giới hạn ở metadata, mã lỗi, mã nghiệp vụ và mã tham chiếu đã lọc. `null` có nghĩa là sự kiện không có số đo tương ứng. `CASE_COMPLETED` của điều tra chỉ báo lượt điều tra đã xong. Trạng thái nghiệp vụ nằm trong `execution_status` và sự kiện `DECISION_VERIFIED`.

Tổng hợp p50/p95 theo vai trò, lỗi lượt xử lý, throughput theo cửa sổ log, tỷ lệ hit, độ trễ tra cứu và token từ phản hồi model:

```powershell
docker compose --env-file FinResolve/infra/.env -f FinResolve/infra/docker-compose.yml logs --no-log-prefix api worker | Set-Content -Encoding utf8 "$env:TEMP/finresolve-agent.log"
python Phuc/finresolve_benchmark_v2/bench.py memory-metrics --log "$env:TEMP/finresolve-agent.log" --output "$env:TEMP/finresolve-agent-metrics.json"
```

Tỷ lệ lỗi cuối cùng đếm theo kết quả cuối của mỗi lượt có sự kiện kết thúc. Tỷ lệ lỗi lần thử vẫn tính lần thất bại trước khi khôi phục. Lượt chưa kết thúc được đếm riêng. Giá ước tính cần đủ hai tham số giá input/output và bản ghi usage từ model. Khi thiếu chúng, chi phí trả `null`.

Chạy ablation trên **PostgreSQL thử nghiệm riêng đã migrate**. Các pytest của repo dọn dữ liệu, vì vậy không dùng chung database ứng dụng. Runner bắt buộc cung cấp DB riêng và không gọi model ngoài.

Lệnh dưới đây dùng hai container thử nghiệm và network `finresolve_default` từ Compose local. Nếu chúng đã được tạo, dùng `docker start finresolve-memory-db finresolve-memory-qa` rồi chạy lệnh ablation.

```powershell
docker run -d --name finresolve-memory-db --network finresolve_default -e POSTGRES_USER=finresolve -e POSTGRES_DB=finresolve_test -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16-alpine
docker exec finresolve-memory-db pg_isready -U finresolve -d finresolve_test
$qaDatabase = 'postgresql+psycopg://finresolve@finresolve-memory-db:5432/finresolve_test'
$backendDir = (Resolve-Path 'FinResolve/backend').Path
docker run -d --name finresolve-memory-qa --network finresolve_default --user root -v "${backendDir}:/app" -e "DATABASE_URL=$qaDatabase" -e "TEST_DATABASE_URL=$qaDatabase" --entrypoint sh finresolve-api -c 'sleep infinity'
docker exec finresolve-memory-qa python -m pip install '.[dev]'
docker exec finresolve-memory-qa alembic upgrade head
```

```powershell
python Phuc/finresolve_benchmark_v2/bench.py memory-ablation --container finresolve-memory-qa --output Phuc/finresolve_benchmark_v2/validation/local/my-memory-run
```

Runner dùng năm kịch bản sáu bước hiện có, chấm kết quả theo nghiệp vụ và dùng công thức nhầm lẫn từ benchmark Guardian. Mỗi lần đánh giá tạo một phiên riêng, kiểm chứng một ca phát triển trước rồi mới chạy một ca đánh giá với seed khác. Bốn cấu hình dùng cùng loại ca và seed đánh giá. Kết quả xuất JSON gồm từng ca, số đo, mẫu dữ liệu và các giới hạn. Bộ `core_v4` và nhãn đánh giá hiện có giữ nguyên. Đây là benchmark tích hợp sản phẩm cho bộ nhớ.

CLI ghi `ablation.json`, `events.jsonl`, `metrics.json` và manifest với hash dữ liệu đầu ra. Chọn một thư mục mới mỗi lần chạy. Kiểm tra trình duyệt từ thư mục `FinResolve/frontend` bằng `npx playwright test --config e2e/case-memory.config.ts` sau khi cài runner `@playwright/test` và có Chrome hoặc Edge.

Cần đo riêng hiệu quả LLM, phát hiện gian lận với dữ liệu có nhãn phù hợp, tải sản xuất và chi phí nhà cung cấp. Tốc độ từ runner đo qua TestClient, bao gồm cả thời gian backend đọc và ghi PostgreSQL.

## Kiểm tra tích hợp với Gemini

Runner dùng Gemini đã cấu hình trong `.env` để so sánh V4 với V1 trên ca mô phỏng thiếu bằng chứng thanh toán. Chạy từ thư mục repo sau khi đã migrate PostgreSQL thử nghiệm theo hướng dẫn trên. Chọn thư mục kết quả mới cho mỗi lượt.

```powershell
$backendDir = (Resolve-Path 'FinResolve/backend').Path
$modelConfig = (Resolve-Path 'FinResolve/infra/.env').Path
$evidenceDir = (New-Item -ItemType Directory -Force 'Phuc/finresolve_benchmark_v2/validation/local').FullName
$qaDatabase = 'postgresql+psycopg://finresolve@finresolve-memory-db:5432/finresolve_test'
docker run --rm --network finresolve_default --user root `
  --mount "type=bind,source=$backendDir,target=/app,readonly" `
  --mount "type=bind,source=$modelConfig,target=/run/finresolve-model.env,readonly" `
  --mount "type=bind,source=$evidenceDir,target=/evidence" `
  -e "MEMORY_ABLATION_DATABASE_URL=$qaDatabase" `
  --entrypoint python finresolve-api -m scripts.run_memory_gemini_smoke `
  --model-config /run/finresolve-model.env --output /evidence/my-gemini-memory-run
```

Runner ghi `summary.json` và `provider-ledger.json`. Giới hạn chung là 8 yêu cầu sinh phản hồi và 30.000 token. Nếu yêu cầu đầu tiên trả HTTP 503, một lần chạy lại có thể đọc ledger trước đó bằng `--retry-after-503-ledger /evidence/my-gemini-memory-run/provider-ledger.json` với đường dẫn `--output` mới. Số lượt đã gửi và token dự phòng của lượt lỗi được giữ trong ngân sách chung.
