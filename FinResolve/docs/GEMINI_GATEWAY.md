# Vận hành Gemini Gateway

Gateway dùng PostgreSQL hiện có và tích hợp tại ModelAdapter của Planner, Incident Correlator và Taskforce. Case, bằng chứng, Shared Memory, Policy và Verifier giữ hợp đồng nghiệp vụ.

Với API key có sẵn, ưu tiên khai báo slot, Project và quota theo model trong `.env`. API tự đồng bộ cấu hình lúc khởi động, và quy trình này dùng Gemini API key trực tiếp. [Cấu hình .env và kết quả đo](research/adaptive-architecture/model-allocation/GEMINI_GATEWAY_ENV.md)

```mermaid
flowchart LR
    A["Planner · Correlator · Taskforce"] --> M["ModelAdapter"]
    M --> R["Chọn model theo tác vụ, độ khó và giá"]
    R --> Q["PostgreSQL · quota và hàng chờ"]
    Q --> G["Gemini · countTokens và generateContent"]
    G --> L["PostgreSQL · trạng thái, token, độ trễ và chi phí"]
    L --> U["Trang quản trị"]
```

## Thiết lập qua API quản trị và IAM

1. Tạo hai bí mật riêng cho `GEMINI_GATEWAY_ADMIN_TOKEN` và `GEMINI_GATEWAY_ENCRYPTION_KEY`. Token quản trị cần ít nhất 32 ký tự. Khóa mã hóa là khóa Fernet 32 byte ở dạng base64 URL-safe. Lưu các giá trị trong kho secrets hoặc `FinResolve/infra/.env` được Git bỏ qua. Giữ bản sao bảo mật khóa mã hóa vì API và Worker cần dùng cùng khóa. Có thể tạo giá trị bằng `secrets.token_urlsafe(40)` và `base64.urlsafe_b64encode(secrets.token_bytes(32))` trong Python.
2. Cấp Application Default Credentials (ADC) cho API. Tài khoản xác thực cần quyền `apikeys.keys.lookup` trên từng Project được phép dùng. Trong Docker local, đặt biến `GEMINI_GATEWAY_ADC_FILE` trỏ đến tệp ADC đã có và đọc được bởi container. Môi trường cloud có thể dùng Workload Identity. Chỉ API cần ADC để xác minh key. [Google Cloud LookupKey](https://docs.cloud.google.com/api-keys/docs/reference/rest/v2/keys/lookupKey)
3. Deploy image mới với `GEMINI_GATEWAY_ENABLED=false` để chuẩn bị pool. API tự chạy migration Alembic khi khởi động. Chạy từ thư mục workspace.

```powershell
docker compose --env-file FinResolve/infra/.env -f FinResolve/infra/docker-compose.yml -f FinResolve/infra/docker-compose.gemini-adc.yml up -d --build api worker web
```

## Thêm key và kiểm tra

1. Mở `http://localhost:3000/admin/gemini-gateway` tại máy local. Ngoài loopback, dùng HTTPS và giới hạn truy cập mạng tới trang quản trị. Kết nối bằng token quản trị riêng.
2. Chọn **Thêm key**. Nhập số Project Google Cloud, key và tên chính xác từng model. Gateway tra Project qua Google Cloud và kiểm tra danh mục Gemini cho hai phương thức `countTokens` và `generateContent`. Project sai, key trùng hoặc model không đáp ứng bị từ chối. Key hợp lệ được lưu mã hóa và ở trạng thái tắt. [Gemini Models API](https://ai.google.dev/api/models)
3. Chọn **Ghi hạn mức đã kiểm tra trong AI Studio**. Cung cấp RPM, TPM, RPD của Project và model, thời điểm và mã tham chiếu nội bộ. Đặt trần FinResolve bằng hoặc thấp hơn. Khi Google ghi RPD không giới hạn, để trống RPD của Google và vẫn đặt trần cục bộ. Nếu Project còn phục vụ ứng dụng khác, chừa dung lượng cho chúng. Chọn loại tác vụ, độ khó và giá USD trên một triệu token nếu có. Dashboard ghi rõ nguồn operator/AI Studio. Bằng chứng quota mặc định có hạn 7 ngày, còn kiểm tra key có hạn 24 giờ. [AI Studio rate limits](https://aistudio.google.com/docs/rate-limits) · [Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing)
4. Bấm **Bật** trên tài khoản. Khi có route cho các loại tác vụ cần chạy, đặt `GEMINI_GATEWAY_ENABLED=true` và áp dụng cấu hình cho API và Worker bằng lệnh Compose trên. Bấm **Gọi thử** cạnh model để xác nhận một lượt Gemini thật qua chính gateway. Mẫu chỉ dùng nội dung tổng hợp cố định và chạy tối đa một generation. Lượt gọi được ghi vào quota, usage và chi phí ước tính.
5. Các lần sau, thêm, bật/tắt hoặc xóa key qua trang hoặc API quản trị. Worker dùng cấu hình mới khi chọn route tiếp theo. Key cùng Project dùng chung quota model. Tắt hoặc xóa chặn các lượt chưa được cấp quyền gửi. Xóa bỏ ciphertext và giữ lịch sử usage.

## Định tuyến, số đo và giới hạn

- Gateway chọn Project theo ưu tiên tài khoản đủ điều kiện. Trong Project chính, chọn model hỗ trợ loại tác vụ và độ khó, ưu tiên giá thấp hơn khi có giá. Dự phòng khác Project cần bật cờ dự phòng cùng quyền và quota hợp lệ. Lỗi xác thực hoặc tình trạng upstream không sẵn sàng có thể chuyển tuyến theo ngân sách. HTTP 429 kích hoạt cooldown và hàng chờ theo phạm vi, dừng chuyển key/Project cho lượt đó.
- PostgreSQL cấp quyền gửi theo thứ tự và đếm RPM/TPM trong 60 giây, RPD từ nửa đêm giờ Pacific. `countTokens` có bộ đếm riêng theo Project. Không lưu prompt hoặc output trong bảng Gateway. Các bộ đếm thể hiện FinResolve đã dùng. 429 vẫn có thể xảy ra khi Project nhận tải từ ứng dụng khác hoặc Google giảm năng lực.
- Các job độc lập của API và Worker có thể gọi đồng thời. Có thể tăng Worker bằng `--scale worker=2`. Adapter có `generate_independent` cho lô độc lập trong cùng Project. Các vai trò Taskforce dùng kết quả bàn giao của nhau vẫn chạy theo thứ tự hiện có. Tắt cờ gateway sẽ phục hồi adapter theo môi trường.
- Paid Tier ước tính dựa vào input, cached input, output và thinking do Gemini trả về. Số tiền thực tế đến từ Cloud Billing cấp Project/tháng sau tín dụng. Operator có thể nhập kết quả đã lọc dịch vụ Gemini qua `PUT /api/v1/admin/gemini-gateway/projects/{project}/billing/{YYYY-MM-01}` với `net_cost`, `currency` và `evidence_ref`. Khi chưa đối soát, dashboard để trống. [Cloud Billing export](https://docs.cloud.google.com/billing/docs/how-to/export-data-bigquery-tables/detailed-usage)

API quản trị ở `/api/v1/admin/gemini-gateway` và dùng header `X-Gemini-Admin-Token`. Dùng `POST /accounts/{id}/health` với `{"models":["tên-model"]}` để xác minh lại danh mục nếu muốn khôi phục một model đã bị từ chối. Tắt ghi request body ở proxy cho nhóm route quản trị.

## Benchmark Sequential và Parallel

Chạy từ thư mục backend trong môi trường thử nghiệm có PostgreSQL đã migrate, pool đã xác minh và `GEMINI_GATEWAY_ENABLED=true`. Dùng Project có route `ROLE_SYNTHESIS` độ khó 1 và `CORRELATION` độ khó 2. Để đo hai model trong cùng Project, cấu hình loại tác vụ và độ khó để chúng định tuyến khác nhau.

```powershell
python -m scripts.benchmark_gemini_gateway --project <PROJECT_NUMBER> --pairs 1 --output <NEW_OUTPUT_JSON>
```

Runner dùng hai tác vụ JSON độc lập, tối đa bốn lượt generation mỗi cặp và không retry. Ledger ghi đúng các request của benchmark, kèm token, HTTP status và độ trễ. Nếu chưa có route xác minh, runner báo `BLOCKED`. Kịch bản này đo đường gọi model và hợp đồng JSON. Các bài kiểm tra nghiệp vụ có trong bộ FinResolve hiện tại.

## Kết quả kiểm tra local ngày 30/11/2026

- Migration `0019_gemini_gateway` đã chạy trên PostgreSQL thử nghiệm. **76 kiểm thử** đạt, gồm kiểm thử gateway và hồi quy Planner, Taskforce, Shared Memory, luồng sáu bước và API. Gateway dùng HTTP transport được kiểm soát trong test để tái hiện các lỗi. PostgreSQL, API quản trị và hai tiến trình Worker kiểm thử quota chạy thật.
- Key đang dùng của adapter cũ nhận HTTP 200 ở danh mục `gemini-3.5-flash-lite` và ở `countTokens` với payload mới. Key chưa được nhập vào pool vì môi trường này chưa có ADC được cấp quyền tra Project. Runner managed ghi `BLOCKED / NO_VERIFIED_ROUTE` và 0 lượt.
- Một phép đo Gemini thật qua adapter một key có hai tác vụ JSON cho mỗi chế độ. Tuần tự mất **2.305,42 ms**, song song mất **791,77 ms**. Mỗi chế độ gửi 2 generation, nhận 2 HTTP 200, đúng 2/2 và dùng 67 token theo số provider báo. Mẫu chỉ có một cặp. Đây là đường gọi thử hai tác vụ độc lập trên model hiện có. Cloud Billing chưa có dữ liệu đối soát của lần này.
- Raw JSON nằm ở `Phuc/finresolve_benchmark_v2/validation/local/gemini-gateway-legacy-seq-parallel-20261130.json` và `Phuc/finresolve_benchmark_v2/validation/local/gemini-gateway-live-20261130.json`.

## Dùng các key đã có trong .env

Chế độ local này đọc `GEMINI_API_KEY_1`, `GEMINI_API_KEY_2` và `GEMINI_API_KEY_3`. Gateway kiểm tra danh mục của `MODEL_NAME` bằng từng key rồi nhập các key hợp lệ vào PostgreSQL ở dạng mã hóa. Key trùng được gộp. Nếu `MODEL_API_KEY` hiện tại nằm trong nhóm hợp lệ, nó được ưu tiên làm key chính.

Nhóm key chia sẻ một bộ giới hạn PostgreSQL cho model đang cấu hình. Các trần mặc định là **5 RPM, 20.000 TPM đầu vào và 30 RPD**, cấu hình qua `GEMINI_GATEWAY_ENV_RPM`, `GEMINI_GATEWAY_ENV_TPM` và `GEMINI_GATEWAY_ENV_RPD`. Dashboard hiển thị trần cục bộ, tình trạng kiểm tra của từng key và request đã gửi. Chế độ này chưa đối chiếu Project hoặc quota Google. HTTP 429 khóa nhóm trong thời gian cooldown. Key dự phòng có thể được dùng khi key chính bị từ chối.

Sau khi cập nhật ba key hoặc các trần trong `FinResolve/infra/.env`, nhập lại từ thư mục workspace. Lệnh sau cần image mới và PostgreSQL đã chạy migration.

```powershell
docker compose --env-file FinResolve/infra/.env -f FinResolve/infra/docker-compose.yml run --rm --no-deps -e GEMINI_GATEWAY_ENV_POOL=true api python -m app.ai_core.gemini_env_pool
```

Bật `GEMINI_GATEWAY_ENV_POOL=true` và `GEMINI_GATEWAY_ENABLED=true` cho API và Worker để định tuyến qua nhóm này. Chọn **Gọi thử** cạnh một key trong trang quản trị để kiểm tra đường gọi Gemini. Khi muốn quay lại pool xác minh theo Project, đặt `GEMINI_GATEWAY_ENV_POOL=false` và dùng cấu hình ADC ở phần đầu tài liệu.
