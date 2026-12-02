# Gemini Gateway qua cấu hình .env

## Audit

| Trước | Thay đổi |
|---|---|
| Pool cũ kiểm tra từng key, chỉ đọc ba slot qua CLI và gộp vào `env-shared`. Google Models API có thể trả 200 dù chưa có dữ liệu để phân bổ quota | Mapping slot → Project ID và Free Tier Profile dùng chung. API đồng bộ các bảng account, catalog và quota hiện có |
| Mỗi route candidate có HTTP client riêng | Một HTTP pool giới hạn dùng chung trong mỗi tiến trình |
| Bước xếp hạng đọc thống kê quota và latency cả khi mọi candidate cùng Project và model | Bỏ truy vấn xếp hạng khi chỉ còn một lựa chọn Project + Model. PostgreSQL vẫn kiểm tra quota và cấp ngân sách trước khi gửi |
| Coordinator kiểm tra lại receipt của mọi node để tìm dependency đã thỏa | Chỉ kiểm tra receipt được một capability khai báo làm dependency. Các kiểm tra bằng chứng, quyền và Policy Gate vẫn nằm ở runtime |

API tự đồng bộ khi khởi động và kiểm tra định kỳ. Catalog lưu trong PostgreSQL và được chia sẻ giữa các tiến trình. TTL giữ lại kết quả còn hạn. Khóa PostgreSQL đảm bảo chỉ một tiến trình làm mới tại một thời điểm. API từ chối thao tác ghi thủ công trên account/quota do `.env` quản lý. Dashboard tiếp tục hiển thị trạng thái và số liệu.

Gateway chọn theo task, độ khó, capability, latency quan sát, chi phí/thinking và ngân sách. Model đủ quota và quyền theo project mới vào danh sách xếp hạng. Adaptive Activation, Parallel Agent, Shared Memory và Fast Path dùng các đường hiện có. Gateway giữ nguyên giới hạn concurrency, queue, timeout và dự phòng. Lỗi quota dừng lượt gọi trong phạm vi bị giới hạn.

Định tuyến động tự áp dụng khi có mapping Project. AC-01 vẫn chạy trong phạm vi cờ `ADAPTIVE_COORDINATOR_ENABLED` và cơ chế điều phối hiện có. Để hai tác vụ độc lập thực sự chồng thời gian, cần nhiều hơn một Worker và `ADAPTIVE_PARALLEL_READ_SLOTS` lớn hơn 1. [Cấu hình Adaptive Coordinator](../g7-base/HANDOFF.md)

## Khai báo Free Tier

Giữ các `GEMINI_API_KEY_<slot>` trong `FinResolve/infra/.env` và khai báo Project ID theo số slot. Ví dụ slot 4 dùng Project ID `ten-project-cua-ban`.

```dotenv
GEMINI_GATEWAY_ENABLED=true
GEMINI_GATEWAY_DATA_CLASS=SYNTHETIC
GEMINI_GATEWAY_PROJECT_IDS='{"4":"ten-project-cua-ban"}'
```

Docker đọc pool từ `GEMINI_API_KEYS='{"4":"<key-slot-4>","15":"<key-slot-15>"}'` trong `infra/.env`. Thêm slot bằng cách thêm một mục vào JSON. Với backend chạy trực tiếp, có thể dùng biến `GEMINI_API_KEY_<slot>`. Nếu cùng slot xuất hiện ở cả hai nguồn, giá trị trong JSON được ưu tiên. Chỉ API nhận pool trong Docker. Worker đọc credential đã được cấp quyền từ Gateway Store.

Gateway tự kiểm tra key và cache catalog ngay khi có mapping. Model chỉ nhận lượt generation sau khi có RPM, TPM và RPD đã xác nhận. Google Models API cung cấp model và các method được hỗ trợ. AI Studio cung cấp hạn mức của từng Project và model. [Hạn mức Gemini](https://ai.google.dev/gemini-api/docs/rate-limits)

`GEMINI_GATEWAY_DISCOVER_UNMAPPED=true` dò cả các slot chưa có Project ID. Mỗi slot có catalog riêng và kết quả so khớp với profile tham chiếu. Các key này chỉ được dùng cho metadata, không được lưu dưới dạng credential có thể dispatch. Khi bổ sung mapping, Gateway có thể dùng lại catalog còn hạn của chính key đó. Model mới ngoài profile xuất hiện trong catalog và chờ bằng chứng quota trước khi được đưa vào định tuyến.

Dashboard hiển thị riêng tình trạng catalog còn hạn, kết quả inference từ các receipt gần nhất và trạng thái runtime theo bằng chứng quota, cooldown và quyền gửi dữ liệu. Mục model khớp profile tham chiếu xuất hiện kể cả với slot chỉ dò catalog. Runtime Free Tier hiện dùng phạm vi `SYNTHETIC` cho phép đo tách biệt.

Khai báo `GEMINI_GATEWAY_FREE_PROFILE` một lần cho các Project đã đối chiếu có cùng quota. Thay các chỗ điền `RPM`, `TPM`, `RPD` bằng số trong AI Studio và điền timestamp ISO 8601 có múi giờ. `projects` liệt kê rõ những Project được áp dụng profile.

```dotenv
GEMINI_GATEWAY_FREE_PROFILE='{"projects":["ten-project-cua-ban","project-thu-hai"],"observed_at":"THOI_DIEM_ISO_8601","evidence_ref":"ai-studio/rate-limits","models":{"gemini-3.5-flash-lite":{"rpm":RPM,"tpm":TPM,"rpd":RPD}}}'
```

Nếu một Project có hạn mức khác, dùng `GEMINI_GATEWAY_FREE_OVERRIDES` để ghi đè model hoặc chỉ số cần đổi. Ví dụ dưới đây chỉ đổi RPD và giữ RPM, TPM từ profile. Mỗi override có thời điểm và mã tham chiếu riêng. Dùng `null` cho model cần loại khỏi profile của Project đó. Nếu model chưa có trong profile thì cần khai báo đủ ba hạn mức.

```dotenv
GEMINI_GATEWAY_FREE_OVERRIDES='{"project-thu-hai":{"observed_at":"THOI_DIEM_ISO_8601","evidence_ref":"ai-studio/project-thu-hai","models":{"gemini-3.5-flash-lite":{"rpd":RPD_RIENG}}}}'
```

- Các slot cùng Project dùng một quota theo model. Hai Project dùng chung profile vẫn có số usage riêng. Quota đã hết hạn hoặc override đã hết hạn chặn model tương ứng.
- Free Tier Routing ưu tiên model đủ năng lực dựa trên độ khó, sức chứa quota và latency. Chi phí Paid Tier tham chiếu vẫn được ghi hoặc dự trù ở ledger theo dữ liệu giá hiện có.
- Docker Compose truyền pool JSON cho API. Worker đọc account đã mã hóa và quota từ PostgreSQL dùng chung.
- `GEMINI_GATEWAY_PROJECTS` vẫn dùng được cho cấu hình chi tiết hiện có. Mỗi Project khai báo bằng một cách.

## Dự phòng chỉ với API key

Chế độ dành cho môi trường local/Docker với nguồn `MOCK` và dữ liệu `SYNTHETIC`.
Điền các key của máy bạn vào `GEMINI_API_KEYS` rồi bật ba biến sau trong `infra/.env`.

```dotenv
GEMINI_GATEWAY_ENABLED=true
GEMINI_GATEWAY_KEY_ONLY=true
GEMINI_GATEWAY_DATA_CLASS=SYNTHETIC
```

Nếu `GEMINI_GATEWAY_ENCRYPTION_KEY` còn trống, tạo khóa mã hóa cục bộ bằng lệnh sau
rồi lưu kết quả vào biến đó trong `infra/.env`. Giữ lại khóa đã có để API và Worker
đọc được credential đã mã hóa trong PostgreSQL.

```powershell
python -c "import base64, secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
```

Gateway dùng catalog của từng slot và chỉ chọn model text có giá tham chiếu trong
pricebook. Mọi key và model dùng chung trần gửi nội bộ `GEMINI_GATEWAY_ENV_RPM`,
`GEMINI_GATEWAY_ENV_TPM`, `GEMINI_GATEWAY_ENV_RPD` và một lượt đang gửi giữa các Worker.
Trần nội bộ và chi phí tham chiếu do FinResolve ghi nhận. Quota của Google vẫn
phụ thuộc Project của key.

Khi Gemini xác nhận credential không hợp lệ, Gateway có thể thử tối đa một key
dự phòng. HTTP 429 đưa cả pool vào cooldown dùng chung. HTTP 503 và timeout trả
lỗi về luồng gọi. Admin Dashboard gắn giới hạn của pool là `LOCAL_CAP`.

Chạy từ thư mục `FinResolve/infra`.

```powershell
docker compose --env-file .env up -d --build api worker
```

## Kiểm tra inference độc lập

Preflight của Lightweight Performance và probe theo account trên Dashboard kiểm tra Project, quota và quyền chạy trước khi gửi request. Lệnh smoke riêng dưới đây đọc key và Free Tier Profile từ môi trường, dò catalog của từng key rồi chọn một model phù hợp trong profile tham chiếu. Nó chỉ gửi bài tính SYNTHETIC cố định, xử lý tuần tự và gửi tối đa một generation cho mỗi giá trị key. Ngân sách chung bao gồm cả các trang catalog và generation. Lỗi 429 hoặc quota dừng toàn bộ lượt. Báo cáo lưu HTTP, latency, token Gemini trả và lỗi đã chuẩn hóa. Một key có thể qua smoke mà vẫn chờ mapping và quota để vào Managed Runtime. [Models API](https://ai.google.dev/api/models) · [Quota theo Project](https://ai.google.dev/gemini-api/docs/rate-limits)

Chạy từ thư mục `FinResolve/backend` trong môi trường đã cài dependency.

```bash
python -m scripts.gemini_inference_smoke --env-file ../infra/.env \
  --max-requests 32 --output gemini-inference-smoke.json
```

Smoke CLI dùng ngân sách riêng của lượt kiểm tra. Dùng `--use-gateway-catalog` để tái sử dụng catalog PostgreSQL còn hạn theo đúng slot và credential. Nếu thiếu cache, CLI tự đọc catalog trong cùng ngân sách. Lệnh `--publish-report` nhập receipt SYNTHETIC vào Dashboard. Mốc thời gian và credential phải khớp với account hiện tại. Nhập lại cùng receipt chỉ ghi một lần.

```bash
python -m scripts.gemini_inference_smoke --slots 2 6 --timeout-seconds 15 \
  --use-gateway-catalog --max-requests 4 --output retry.json
python -m scripts.gemini_inference_smoke --publish-report gemini-inference-smoke.json retry.json
```

Dashboard hiển thị model, latency, HTTP status và lỗi từ receipt smoke mới nhất trong TTL hiện có. Managed Runtime vẫn dùng receipt `GENERATE` và quota xác minh theo Project + model để đánh giá khả dụng. Routing dùng latency quan sát từ workload managed. Các receipt `SMOKE` có mục đích chẩn đoán kết nối bằng prompt cố định.

Lượt Docker kết thúc lúc 11:18 ngày 02/12/2026, giờ Việt Nam. 13/13 key có catalog HTTP 200, mỗi key thấy 47 model. Cả 13 slot chọn `gemini-3.1-flash-lite` từ catalog của chính key. 11 slot nhận HTTP 200 và trả đúng JSON của bài kiểm tra. Slot 2 và 6 hết timeout 8 giây trước khi ghi nhận HTTP status hoặc token. 26/32 request đã dùng, gồm 13 catalog và 13 generation. Không ghi nhận 429 hoặc retry. [Receipt từng slot](gemini-inference-smoke-20261202.json)

Lượt thử lại dùng deadline 15 giây và cache của cả hai slot. Slot 2 trả HTTP 200 sau 982,1 ms. Slot 6 trả HTTP 200 sau 13.362,6 ms. Mỗi lượt có 36 input, 18 output và 54 tổng token. Google bỏ trường thinking. Hai request generation đưa số key từng xác nhận inference lên 13/13. [Receipt thử lại](gemini-inference-smoke-retry-20261202.json)

Với PostgreSQL test đã chạy migration và tên kết thúc bằng `_perf_test`, harness tự chọn Project có ít nhất hai model hợp lệ cho so sánh Static/Dynamic. Đặt `FINRESOLVE_PERF_DATABASE_URL` vào DB test và chạy ở backend trong Linux hoặc container.

```bash
python -m scripts.lightweight_performance --live --env-file /secrets/finresolve.env \
  --max-calls 12 --max-usd 0.10 --output lightweight-gateway-live.json
```

Harness giới hạn request, token dự trù và chi phí tham chiếu, và dừng generation khi có lỗi 429. Nó chỉ nhập biến Gemini từ file đã chỉ định. DB và chế độ dữ liệu MOCK của harness được chọn riêng. Có thể ghim đối chứng bằng `--static-model` hoặc giới hạn Project bằng `--project`.

## Kết quả đo ngày 02/12/2026

Thử 8 cặp cùng key slot 11, cùng endpoint `models.list`, xen kẽ thứ tự giữa client mới và pool qua cùng ledger PostgreSQL. Google trả HTTP 200 cho cả 16 request. P95 theo nearest rank, tương đương thời gian lớn nhất của mỗi nhóm tám lượt.

| Chỉ số catalog thật | Client mới | HTTP pool |
|---|---:|---:|
| P50 | 272,2 ms | 120,8 ms |
| P95 | 519,4 ms | 291,2 ms |
| Request/giây theo tổng thời gian xử lý | 3,36 | 6,78 |
| CPU process | 371,2 ms | 231,8 ms |
| Peak RSS lấy mẫu | 122,8 MiB | 122,8 MiB |
| SQL SELECT | 208 | 208 |
| Generation, input/output/thinking token và phí generation | 0 | 0 |

Đây là phép đo transport và ledger của endpoint catalog. Cache của quy trình đồng bộ còn tránh cả lần gọi Google khi catalog chưa hết hạn. [Số đo từng request](gemini-gateway-transport-20261202.json)

| Runtime trên 12 case tổng hợp và các nhóm con | Trước, lượt lặp 01/12 | Sau, 02/12 |
|---|---:|---:|
| Rules đạt | 12/12 | 12/12 |
| Rules P50 / P95 | 172,8 / 548,9 ms | 205,9 / 872,3 ms |
| Rules case/giây | 4,77 | 3,74 |
| Rules CPU / RSS / SQL SELECT | 1.863,0 ms / 130,6 MiB / 1.370 | 2.254,5 ms / 130,4 MiB / 1.370 |
| Fast Path đạt | 6/6 | 6/6 |
| AC-01 song song đạt và SQL SELECT | 4/4 và 4.082 | 4/4 và 4.128 |
| Lượt đọc vật lý Shared Memory tắt → bật | 24 → 12 | 24 → 12 |
| Worker 1 → 2, case/giây | 3,37 → 6,81 | 3,57 → 6,16 |

Hai lượt runtime chạy ở thời điểm và tải máy khác nhau. Chúng xác nhận kết quả nghiệp vụ trên các fixture, với 0 violation ở các phép kiểm tra nghiệp vụ. SQL tổng của nhóm AC-01 song song tăng trong lượt này dù Coordinator bỏ bước kiểm tra receipt ngoài dependency. [Lượt trước](lightweight-performance-repeat-20261201.json) · [Lượt sau](lightweight-gateway-20261202.json)

Phép đo SQL riêng chạy xen kẽ bốn case AC-01 tuần tự trên cùng mã runtime, chỉ đổi điều kiện chọn receipt. Câu SELECT kiểm tra receipt giảm **18 → 0** và tổng SELECT **4.202 → 4.152**. Cả hai arm đạt 4/4 với 10 lượt đọc nguồn. [Trace từng case](gemini-coordinator-receipt-20261202.json)

`--live --env-file` ở lượt trước khi bổ sung cú pháp mapping ngắn dừng generation ở `NAMED_GEMINI_PROJECT_REQUIRED`. Token, chi phí Paid Tier ước tính và độ trễ của các arm generation chưa có số đo.

Sau khi có mapping slot 4 do người vận hành xác nhận, một lượt kiểm tra với Gemini thật trong database test nhận HTTP 200 và lưu 47 model. Lượt đồng bộ thứ hai dùng cache. Ledger ghi đúng một request catalog và 0 generation. Project đang ở trạng thái chờ quota theo model.

## Kiểm chứng Docker với Free Tier Profile của slot 4

Đã nạp profile người vận hành xác nhận lúc 10:05 ngày 02/12/2026, giờ Việt Nam. Google `models.list` xác nhận cả năm Model ID và hai capability `generateContent`, `countTokens`. FinResolve đặt độ khó tối đa là 1 cho Lite, 2 cho Flash và 3 cho Hydrogen.

| Model ID | RPM | TPM | RPD |
|---|---:|---:|---:|
| `gemini-3.5-flash-lite` | 15 | 250.000 | 500 |
| `gemini-3.1-flash-lite` | 15 | 250.000 | 500 |
| `gemini-3.8-flash` | 5 | 250.000 | 20 |
| `gemini-3.6-flash` | 5 | 250.000 | 20 |
| `gemini-4-hydrogen` | 5 | 250.000 | 20 |

API, Worker, Monitor Worker và Web đã chạy image mới. DB đạt Alembic head `0026_gemini_manual_project`. Cả 13 key trả catalog riêng, mỗi catalog gồm 47 mục. Slot 4 có năm model đã cấu hình quota. Mười hai slot còn lại chỉ discovery vì đang thiếu Project ID đã xác nhận. Sau lần triển khai lại, ledger vẫn ghi tổng cộng 13 request catalog cho nhóm key này.

Hai lượt kiểm tra dùng cùng prompt JSON tổng hợp, cùng Project và cùng ledger quota của API đang chạy. Mỗi lượt gửi đúng một generation, không gọi `countTokens`, không retry và không fallback sang key khác.

| Lượt | Model được chọn | HTTP | Tổng thời gian | Input | Output | Thinking | Tổng token |
|---|---|---:|---:|---:|---:|---:|---:|
| Trước khi chỉnh điểm Free Tier | `gemini-3.6-flash` | 200 | 11.782 ms | 29 | 5 | Google không báo riêng | 34 |
| Sau khi chỉnh điểm Free Tier | `gemini-3.1-flash-lite` | 200 | 2.474 ms | 29 | 9 | 124 | 162 |

Cả hai lượt trả JSON đúng yêu cầu. Hai mẫu xác nhận generation và cách chọn model. Độ trễ và token có thể thay đổi theo lần gọi. Phạm vi dữ liệu `SYNTHETIC` chỉ áp dụng cho tiến trình kiểm tra. Data class chung và các cờ AC-01, Shared Reads của ứng dụng giữ cấu hình hiện có.
