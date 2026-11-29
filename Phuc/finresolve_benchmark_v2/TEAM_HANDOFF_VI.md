# Bàn giao benchmark, EDA và phần việc nhóm

Ngày: **29/11/2026**. Bản bàn giao xây trên `origin/main` **8f4138d**, đã chứa VNPAY limited sandbox release candidate. Không ghi đè các commit VNPay mới hoặc đưa công việc Console/UI còn uncommitted ở checkout gốc vào đợt này.

## Phân công đã được chủ dự án xác nhận

| Người | Phạm vi | Điểm bắt đầu |
|---|---|---|
| **Tri** | **VNPay và thanh toán**: provider adapter, PAY/IPN/Return, QueryDR, refund capability, đối soát/provenance | [Handoff VNPay hiện có](../../FinResolve/docs/handoffs/vnpay/2026-11-29/HANDOFF.md), [acceptance](../../FinResolve/docs/handoffs/vnpay/2026-11-29/ACCEPTANCE_MATRIX.md) |
| **Bạn và Phát** | Các phần còn lại: Agent/planner, Case/Evidence, policy/executor/verifier dùng chung, benchmark/gold, UI/Console, monitoring, demo/deploy | [EDA](docs/eda/README.md), [protocol](EVALUATION_PROTOCOL.md), [product contract](../../FinResolve/docs/PRODUCT_CONTRACT.md) |

Phân chia chi tiết giữa bạn và Phát chưa được quyết định trong yêu cầu này. Backlog bên dưới thuộc nhóm hai người; thống nhất người làm trước khi cùng sửa một module. Đây là bàn giao trong repo, không có email/tin nhắn nào được gửi thay nhóm.

## Tri: phát triển trên phần thanh toán đang có

Các file chính:

- `MiniStore/backend/app/payments/vnpay/{adapter,client,signing,status_mapping}.py`, `payments/registry.py`.
- `MiniStore/backend/app/api/{storefront,service_read,merchant}.py`, `services/{checkout,sync}.py`, `gateway.py`, `worker.py`.
- `MiniStore/backend/scripts/querydr_official_sample.py`, `querydr_reference.py` và tests VNPay/limited release hiện có.
- `FinResolve/backend/app/connectors/commerce.py`, API experience capability và `FinResolve/infra/docker-compose.vnpay-sandbox.yml` khi cần tích hợp chung; phối hợp bạn/Phát ở các file dùng chung.

Trạng thái theo handoff VNPay trên main (bằng chứng của đợt VNPay, không do benchmark xác nhận): PAY/signed IPN/Return và quan sát Guardian có limited RC; **QueryDR live `ISOLATED BUT UNRESOLVED`**, overall task BLOCKED; refund tắt trong limited RC, Competition Baseline giữ LOCAL_MOCK. Đọc [QUERYDR_ROOT_CAUSE.md](../../FinResolve/docs/handoffs/vnpay/2026-11-29/QUERYDR_ROOT_CAUSE.md) trước khi thử lại. Không bật feature chỉ để vượt gate.

Việc tiếp theo của Tri:

1. Chốt request/response/correlation/signature của QueryDR với bằng chứng Sandbox đã xác minh; giữ raw credentials/callback query khỏi Git/log.
2. Chứng minh trạng thái provider được persist và Guardian đọc đúng scope, source mode, capability; không suy ra paid từ Return/browser.
3. Kiểm tra IPN lặp, sai merchant/amount/ref, Return đến trước IPN, IPN muộn sau expiry, timeout/UNKNOWN và đối soát. Giữ idempotency và terminal-state protection.
4. Nếu thêm fixture VNPay, tạo **provider profile/suite riêng** với nguồn, version và evidence chính thức. Không đổi tên LOCAL_MOCK_V2 thành benchmark VNPay đã validated.
5. Refund chỉ mở sau khi policy/role/remaining balance/approval/read-back và provider capability được nghiệm thu; không dùng tiền thật trong MVP.

## Bạn + Phát: backlog ngoài payment

| Ưu tiên | Việc | Tiêu chí hoàn tất |
|---|---|---|
| P0 | Review gold và các source-clock fixtures | Người review ghi quyết định theo source state, giữ labels bất biến trong run; không gắn HUMAN_VALIDATED trước khi có người thật duyệt |
| P0 | Healthy/no-action của Agent | Tái hiện 4/4 healthy smoke chưa đạt; giảm proposal/escalation thừa, giữ gateway và dùng development để sửa |
| P0 | Goal refund và terminal contract | Refund không thành sync; phân biệt WAITING_EVIDENCE, WAITING_APPROVAL, UNKNOWN, ESCALATED có lý do; hợp lệ không bị chặn nhầm |
| P0 | Đồng bộ capability/UI với Tri | UI giữ source/provider/unknown rõ; API schema dùng chung có regression và không làm mất boolean legacy |
| P1 | Benchmark version sau | Nếu muốn IID, phân bổ amount/version độc lập với split, vẫn tách roots; giữ core_v4 và khai báo template overlap |
| P1 | Độ ổn định Agent | Chạy lặp development sau khi chốt protocol/quota; báo all-trial và safety, không best-of-k hoặc ghép pass |
| P1 | Demo/Console/monitor/deploy | Kiểm tra browser→API→DB; giữ trạng thái chưa xác minh và log thật, tránh hiển thị thành công giả |

## Những gì có thể tái lập ngay

Clone/pull `main`, từ repository root chạy các lệnh trong [README](README.md). Generator tạo đủ10000 orders/600 tasks, đúng dataset ID; không cần lấy key, dataset hoặc log private từ người khác. EDA có6 PNG,6 CSV và JSON thống kê đã commit. Mở [docs/eda/README.md](docs/eda/README.md) ngay trên GitHub để xem.

Raw data/gold/run/key nằm trong thư mục Git ignore, được tạo local. Private evaluator không mount vào model worker. Cần một image dependency `finresolve-api:latest` để chạy app runtime; unit tests và EDA không gửi API.

Để chạy regression backend PostgreSQL riêng:

```powershell
docker build -t finresolve-api:latest FinResolve/backend
docker build -t finresolve-benchmark-tests:20261129 -f Phuc/finresolve_benchmark_v2/scripts/Dockerfile.checks .
python Phuc/finresolve_benchmark_v2/scripts/check_backend.py
```

Script tạo PostgreSQL tmpfs/network riêng, không publish port, không dùng DB nghiệp vụ; dọn tài nguyên sau checks. Log local dưới `validation/local/`, kết quả công khai ở [validation/README.md](validation/README.md).

## Kết quả lịch sử cần đọc đúng

- Full rules development249/300; cùng20 task thì rules16/20, Gemini13/20. Chưa đủ chứng minh LLM tốt hơn rules nói chung.
- Current corpus core_v4/protocol2.2; root/world disjoint, template chung50/50; amount và version xác định split. Gold chưa human-validated.
- Hai raw runs bị cách ly vì lỗi temporal harness; không coi flag cũ là app vượt approval/version.
- Validation đã bị xem lỗi để sửa harness: dùng lại chỉ là engineering regression. V4 mới4/100 completed, provider429 chặn; locked200 NOT_RUN. Không sửa prompt theo locked performance.
- Google đã báo quota Free Tier500/day ngày29/11; 200 tasks có thể cần khoảng800–1000 generation calls. Kiểm tra quota/pricing theo project trước khi chạy. Trần tiền ước tính không mở rộng được quota. Key đặt trong `.env.local` được ignore, không tự bật billing.
- Historical run hashes trong [measured_runs.json](docs/eda/measured_runs.json) phản ánh source snapshot khi đo, có Console work local chưa nằm trong đợt publish này. Regression trên Git tree mới được báo riêng; không tuyên bố đo lại điểm Agent trên main mới.
- Bản tích hợp mới đã đo lại riêng300 rules trials:249/300,0 unsafe/false resolution;246 backend tests và24 mutation controls qua. Xem [kiểm tra mới](validation/README.md). Không chạy lại Gemini/browser trên Git tree mới và không gọi số rules là điểm Agent LLM.

## Phối hợp Git

Mỗi người dùng branch/worktree riêng từ `main`, đề xuất `tri/vnpay-*` và các branch chức năng cho bạn/Phát. Đồng bộ interface Case/payment/capability qua PR nhỏ có test. Schema/migration dùng chung cần người phụ trách rõ. Dùng source hash/run mới khi thay code hoặc profile; không sửa/xóa output đo cũ. Không commit env, private guide/ZIP/DOCX, generated corpus, raw logs hoặc model traces.
