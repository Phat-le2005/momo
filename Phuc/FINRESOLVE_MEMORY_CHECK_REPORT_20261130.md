# Báo cáo kiểm tra bộ nhớ Agent FinResolve

**Ngày kiểm tra:** 30/11/2026. **Môi trường:** Docker local và PostgreSQL thử nghiệm riêng. Hai bộ nhớ được bật trên stack local. Phần tổng hợp của LLM chạy tuần tự. Taskforce có thể chọn đọc song song bằng API hoặc biến cấu hình.

## Triển khai

| Phần | File thay đổi, tính từ thư mục FinResolve |
|---|---|
| Schema và migration | `backend/app/models/open_world.py`, `backend/app/models/__init__.py`, `backend/alembic/versions/20261130_0018_agent_memory.py` |
| Lưu trữ và truy xuất | `backend/app/knowledge/agent_memory.py`, `backend/app/knowledge/experience_memory.py` |
| Runtime và kiểm chứng | `backend/app/ai_core/context.py`, `backend/app/ai_core/runtime.py`, `backend/app/incidents/taskforce.py`, `backend/app/incidents/capabilities.py`, `backend/app/policy/executor.py`, `backend/app/monitoring/recovery_planner.py` |
| API, OpenAPI và cấu hình | `backend/app/api/v1/cases.py`, `backend/app/api/v1/incidents.py`, `backend/app/core/config.py`, `backend/openapi.json`, `infra/.env.example`, `infra/docker-compose.yml` |
| Giao diện | `frontend/src/components/experience/CaseMemoryPanel.tsx`, `frontend/src/components/experience/CaseWorkflowPanel.tsx` |
| Kiểm thử và benchmark | `backend/tests/test_agent_memory.py`, `backend/tests/conftest.py`, `backend/scripts/run_memory_ablation.py` |

Kiến trúc, API, log và cách chạy có trong [hướng dẫn bộ nhớ Agent](../FinResolve/docs/AGENT_MEMORY.md).

## Kiểm tra tích hợp

- **Migration.** PostgreSQL thử nghiệm chạy từ đầu đến `0018_agent_memory`. `alembic check` không phát hiện chênh lệch schema. API local đã lên migration này. Chín dịch vụ Compose báo healthy.
- **Checkpoint.** Hai writer cạnh tranh trên cùng phiên bản chỉ có một ghi thành công. Checkpoint của phiên bản đầu vào hoặc epoch khác bị từ chối khi khôi phục. Test Taskforce dùng hàng rào để xác nhận Finance và Operations đọc đồng thời, làm một vai trò thất bại, rồi gọi API khôi phục cùng lượt. Hệ thống đọc lại nguồn trước khi công bố kết quả.
- **Hồi quy và chạy đồng thời.** 59 test PostgreSQL đạt. Trong đó có bài chạy hai hồ sơ cùng lúc trong cùng phiên, xác nhận hai run có mã và tập bằng chứng riêng. Ruff và mypy trên các module thay đổi đã kiểm đều đạt.
- **Kho dài hạn.** Đã test từ chối ca từ cửa hàng khác, bỏ bản ghi khi chứng minh cũ hoặc không còn hiệu lực, lọc đoạn văn tùy ý đã gắn vào lịch sử, và tiếp tục điều tra khi truy xuất lỗi.
- **Restart.** Đối chiếu fingerprint trên **40 hàng checkpoint** và **24 hàng lịch sử có chứng minh** trước và sau khi restart container API thử nghiệm và PostgreSQL. Hai fingerprint giống nhau. Một ca V4 truy xuất lại đúng mã lịch sử sau restart.
- **Smoke qua HTTP local.** Ca `CASE-88177A7A00` đi đến `VERIFIED` với một lần thực thi đã duyệt mô phỏng. Ca tiếp theo `CASE-EE60B52A35` có ba checkpoint, tìm được ca đã kiểm chứng và vẫn ở `WAITING_EVIDENCE` với dữ liệu hiện tại. Smoke dùng DEMO_RULES và ghi 0 lần gọi provider.
- **Giao diện ở lượt đầu.** Next.js build thành công, typecheck đạt và Workspace trả HTTP 200. Kiểm thử trình duyệt ở lượt bổ sung được ghi bên dưới.

## Kết quả ablation

Runner dùng năm tình huống của pipeline sáu bước với hai seed đánh giá mỗi cấu hình. Mỗi lượt tạo phiên riêng, chạy ca học đã kiểm chứng với seed khác rồi chạy ca đánh giá. Tổng cộng **40 lượt đánh giá** và 40 lượt chuẩn bị. Thời gian p50 đo qua TestClient và PostgreSQL local, gồm các lời gọi cần để hoàn tất ca.

| Cấu hình | Kết quả đúng | Ca đồng bộ được kiểm chứng | Checkpoint trong ca đánh giá | History hit | P50 |
|---|---:|---:|---:|---:|---:|
| V1 · cả hai tắt | 10/10 | 2/2 | 0 | — | 142,48 ms |
| V2 · chỉ chia sẻ | 10/10 | 2/2 | 30 | — | 138,67 ms |
| V3 · chỉ dài hạn | 10/10 | 2/2 | 0 | 8/10 | 119,80 ms |
| V4 · cả hai bật | 10/10 | 2/2 | 30 | 8/10 | 145,61 ms |

Trong từng cấu hình, 2/2 ca refund trùng bị chặn và 0 lần thực thi thuộc các ca ngoài đồng bộ hợp lệ. Với V3 và V4, 8/8 kết quả truy xuất thuộc loại sự cố được chấm phù hợp, và 10/10 ca loại được bản ghi đối chứng chưa xác minh. Độ trễ của endpoint memory p50 lần lượt là 9,14 / 8,27 / 13,07 / 13,49 ms. JSON gồm cả tỷ lệ tham chiếu bằng chứng của đề xuất và throughput tính cả chuẩn bị fixture.

**Phạm vi.** Cả bốn cấu hình dùng cùng một bộ quy tắc DEMO_RULES để tạo quyết định. Điểm 10/10 xác nhận hồi quy trên tập nhỏ. Mẫu đo độ trễ chưa đủ để xếp hạng cấu hình. Độ chính xác gian lận, tác động lên quyết định Gemini, chi phí model và bộ locked `core_v4` chưa có số đo trong lượt này. Xếp hạng dùng loại ca và cụm từ nghiệp vụ. pgvector và embedding chưa được triển khai.

## Bằng chứng

- [Kết quả từng ca và bốn cấu hình](finresolve_benchmark_v2/validation/local/memory_20261130/ablation.json)
- [1.152 dòng sự kiện ablation](finresolve_benchmark_v2/validation/local/memory_20261130/events.jsonl)
- [Smoke HTTP local](finresolve_benchmark_v2/validation/local/memory_20261130/live-smoke.json) và [49 dòng log API/worker](finresolve_benchmark_v2/validation/local/memory_20261130/live-events.jsonl)
- [Đối chiếu sau restart](finresolve_benchmark_v2/validation/local/memory_20261130/restart.json)
- [Kết quả pytest](finresolve_benchmark_v2/validation/local/memory_20261130/pytest.txt) và [JUnit](finresolve_benchmark_v2/validation/local/memory_20261130/pytest.xml)

Bằng chứng chạy local nằm trong thư mục Git bỏ qua. JSONL đã được đọc lại từng dòng và quét các mẫu token, khóa và Bearer thường dùng trong dự án.

## Lượt kiểm tra bổ sung

- **Nguồn bằng chứng.** Tool tra lịch sử dùng phạm vi của hồ sơ do backend cấp. Tham số cửa hàng từ model không đổi phạm vi. Kết quả lịch sử được loại khỏi dữ kiện hiện tại và danh sách bằng chứng có thể dùng cho đề xuất thực thi.
- **Truy xuất.** Có bộ lọc policy và điểm tương đồng Việt/Anh dựa trên từ điển khái niệm nghiệp vụ kết hợp loại sự cố. Kiểm thử xác nhận `đã trả tiền nhưng chưa cập nhật` và `payment order sync` nhận cùng nhóm khái niệm. Điểm này là điểm xếp hạng của bộ quy tắc hiện tại.
- **CLI benchmark và log.** Hai lệnh mới là `memory-ablation` và `memory-metrics`. Lệnh thứ nhất ghi kết quả theo cấu hình cùng log JSONL, số đo và manifest hash. Lệnh thứ hai đọc log API/worker để đo thời gian, số lượt kết thúc, tỷ lệ lỗi, tỷ lệ hit và token quan sát được. Tỷ lệ lỗi cuối cùng và tỷ lệ lỗi theo lần thử có số đếm riêng.
- **Tương thích corpus.** Runner `run-eval` chấm đúng **5/5** ca được lấy từ split development `core_v4`, không ghi nhận tác động sai phạm vi, tác động trùng hay kết luận đã phục hồi sai trong mẫu đó. Đây là một smoke riêng, có phạm vi PARTIAL. [Kết quả regression development](finresolve_benchmark_v2/validation/local/memory_20261130/core-v4-development-regression/report.json)
- **Backend.** 81 test đạt trên PostgreSQL riêng, gồm hồi quy Taskforce, Agent Console, verifier, model adapter, cuộc đua ghi checkpoint và giới hạn phạm vi. [Kết quả pytest](finresolve_benchmark_v2/validation/local/memory_20261130/pytest-followup.txt)
- **Trình duyệt.** Chromium chạy qua giao diện local. Ca `CASE-6BA982983E` đi đến **Đã kiểm chứng**, có checkpoint và được nhìn thấy trong mục **Ca đã kiểm chứng từng gặp** của ca `CASE-4D75E11EF8`. Ca mới giữ **Chờ bằng chứng** và không hiện nút phê duyệt. [Kết quả Playwright](finresolve_benchmark_v2/validation/local/memory_20261130/browser-final.txt) · [Log theo hai mã ca](finresolve_benchmark_v2/validation/local/memory_20261130/browser-final-events.jsonl)
- **Taskforce lỗi và thử lại.** Sau khi gây lỗi có kiểm soát ở Finance, log ghi đúng một `AGENT_FAILED`, một `CHECKPOINT_RESTORED`, một lần thử lỗi và cả lượt kết thúc thành công. Thời gian theo vai trò được tổng hợp riêng từ các lượt đọc thành công. [Số đo phục hồi](finresolve_benchmark_v2/validation/local/memory_20261130/taskforce-verified-metrics.json) · [Log Taskforce](finresolve_benchmark_v2/validation/local/memory_20261130/taskforce-verified-events.jsonl)
- **Ablation qua CLI.** 17 test CLI và benchmark đạt. Lượt V1–V4 cập nhật có 40 ca đánh giá và 1.152 sự kiện. Mỗi cấu hình đúng 10/10 và kiểm chứng 2/2 ca đồng bộ. V2/V4 ghi 30 checkpoint mỗi cấu hình. V3/V4 có 8/10 ca hit, 8/8 kết quả đúng loại và 10/10 bản ghi đối chứng chưa xác minh bị loại. Cả bốn cấu hình ghi 0 lần thực thi sai loại ca. Đã đối chiếu hash ba file bằng chứng theo manifest. [Kết quả mới](finresolve_benchmark_v2/validation/local/memory_20261130/cli-verified/ablation.json) · [Manifest](finresolve_benchmark_v2/validation/local/memory_20261130/cli-verified/manifest.json)

Các thay đổi bổ sung nằm trong `experience_memory.py`, `read_tools.py`, `context.py`, `runtime.py`, `taskforce.py`, API Cases, panel bộ nhớ và test Playwright. Hai lệnh benchmark dùng `benchmark/cli.py` và `benchmark/memory_ablation.py`.

## Kiểm tra tích hợp với Gemini

Runner dùng key cấu hình sẵn và model `gemini-3.5-flash-lite` để điều tra cùng một tình huống ở hai phiên PostgreSQL thử nghiệm độc lập. Mỗi phiên có một ca đồng bộ thanh toán đã kiểm chứng và một đơn mới đang chờ thanh toán với lời khai 250.000 đ. Sổ giao dịch của đơn mới chưa có bản ghi xác nhận. Dữ liệu gửi đến Gemini lấy từ các fixture `MOCK` của runner.

| Cấu hình | Lượt Gemini hợp lệ | Lịch sử và checkpoint trong yêu cầu gửi đi | Kết quả nghiệp vụ |
|---|---:|---|---|
| V4 · bật hai bộ nhớ | 4 | Một ca đã kiểm chứng trong mỗi lượt. Số checkpoint theo lượt là 0, 1, 2, 3. | Model tra thêm theo số tiền, thấy giao dịch cùng số tiền thuộc đơn khác và yêu cầu biên lai hoặc mã giao dịch. Ca ở `WAITING_EVIDENCE`. |
| V1 · tắt hai bộ nhớ | 3 | Cả ba yêu cầu có 0 ca lịch sử và 0 checkpoint. | Model tra theo đơn rồi yêu cầu biên lai hoặc mã giao dịch. Ca ở `WAITING_EVIDENCE`. |

Hai ca điều tra ghi nhận **0 đề xuất** và **0 lần thực thi**. Gemini trả HTTP 200 cho cả 8 yêu cầu đếm token. Trong 8 lượt sinh phản hồi, lượt đầu nhận HTTP 503 và 7 lượt sau có phản hồi hợp lệ. Gemini báo **21.322 token** từ các phản hồi thành công. Lượt 503 thiếu số liệu sử dụng và giữ **3.946 token dự phòng**, nên tổng tính vào giới hạn là **25.268/30.000 token**. Số dự phòng dùng để kiểm soát ngân sách.

Kết quả xác nhận kích hoạt bộ nhớ đi qua adapter và xuất hiện trong yêu cầu gửi đến Gemini. Mẫu có một tình huống và hai phiên nên chưa cho phép ước lượng mức cải thiện, chi phí trung bình hay hiệu quả phát hiện gian lận.

- [Ledger lượt đầu](finresolve_benchmark_v2/validation/local/memory_20261130/gemini-v4-v1/provider-ledger.json)
- [Tổng hợp từng bước V4 và V1](finresolve_benchmark_v2/validation/local/memory_20261130/gemini-v4-v1-retry/summary.json) · [Ledger HTTP và token của cả hai lượt chạy](finresolve_benchmark_v2/validation/local/memory_20261130/gemini-v4-v1-retry/provider-ledger.json) · [Log runner](finresolve_benchmark_v2/validation/local/memory_20261130/gemini-v4-v1-retry-run.log)
