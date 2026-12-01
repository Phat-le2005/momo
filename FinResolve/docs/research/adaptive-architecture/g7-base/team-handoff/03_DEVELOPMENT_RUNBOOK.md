# 03 — Runbook phát triển an toàn, kiểm thử và rollback

## 1. Checkout và môi trường

Code base a06b3cd đã được nghiệm thu trong checkout cô lập. Sau merge, bắt đầu từ main đã đồng bộ, không force-push, không overwrite local changes. Ví dụ trong checkout sạch:
```bash
git status --short
git fetch origin
git switch main
git pull --ff-only origin main
git switch -c <ten-nhanh-phat-trien>
```
Nếu checkout có thay đổi hoặc branch riêng chưa merge, giữ nguyên và kiểm tra diff/merge-base trước. Không chạy các lệnh trên trong thư mục đang chứa công việc chưa sao lưu. Không dùng reset --hard, git clean -fd, recursive restore/format.

Môi trường chuẩn: Python 3.12, PostgreSQL (CI 17), Node.js 22, Docker Compose. Xem CI và runtime workflow tại .github/workflows/. Backend dev dependencies: `python -m pip install -e ".[dev]"` trong FinResolve/backend; OCR test cần Tesseract eng/vie nếu chạy test liên quan. Dùng venv riêng. Không dùng DB production hay DB demo chung cho test.

**Cảnh báo quan trọng:** tests/conftest.py TRUNCATE dữ liệu nhiều bảng có CASCADE. TEST_DATABASE_URL phải trỏ DB test disposable; kiểm tra host/db name trước khi chạy. Fixture set SOURCE_MODE=MOCK, APP_ENV=test và clear model key. Không coi fixture là cách bảo vệ DB sai cấu hình.

## 2. Migration

Các revision sau main cũ: 0021 gemini durable attempts → 0022 shared reads → 0023 shared read reservations → 0024 adaptive task contract. Xem Alembic file thực tế trong backend/alembic/versions. Trong DB dev/test mới, đặt DATABASE_URL và TEST_DATABASE_URL đúng DB cô lập rồi chạy:
```bash
cd FinResolve/backend
python -m alembic upgrade head
python -m alembic heads
python -m alembic check
```
0024 thêm hai nullable JSON columns vào agent_tasks; không backfill financial authority. Fresh và upgrade từ 0021 đã được báo cáo kiểm chứng tại g7; row-by-row historical migration còn mở. Không tạo migration head song song mà không hòa giải.

## 3. Flag và modes

| Setting | Default / dùng trong base |
|---|---|
| SOURCE_MODE | MOCK (simulator, không commerce live) |
| ADAPTIVE_COORDINATOR_ENABLED | false; true chỉ trên môi trường dev cô lập |
| AGENT_SPECIALIST_B1_ENABLED | false; bật cùng Coordinator cho cooperative graph |
| AGENT_PARALLEL_TOOLS_ENABLED | B1 parallel path; theo config/workflow |
| AGENT_SHARED_READS_ENABLED | false default; cấu hình theo path test hiện hữu; không giả định bật cache/reuse tổng quát |
| GEMINI_GATEWAY_ENABLED | false; managed reasoning cần true và ModelMode.LLM_API, dùng mock transport trong test |
| GEMINI_GATEWAY_ENV_POOL | false; không tự bật key pool |
| GEMINI_GATEWAY_DATA_CLASS | fixture SYNTHETIC; không gửi dữ liệu thật |
| COMMERCE_SOURCE_MODE | MOCK, tắt live checkout/query/callback/refund/provider flags |

API và worker phải dùng nhất quán flag/schema. Compose docker-compose.yml truyền Coordinator/Specialist/Gateway flags vào cả api và worker, mặc định false. Không đặt key live hoặc bật gateway trên môi trường thường để thử reasoning. **Cách tái hiện managed reasoning offline là focused pytest với gateway_env và ManagedGeminiAdapter HTTPX MockTransport**, không phải bật config rồi gọi Gemini thật. Đường Coordinator cần eligible simulator Case và một exact IncidentCase link; source_binding_id None. Unsupported case tiếp tục qua đường compatible hoặc fail-closed theo code.

Compose mặc định có 9 service db/api/worker/monitor-worker/web/commerce-db/commerce-api/commerce-worker/commerce-web. Dùng env và volumes riêng, project name riêng, xác nhận không đụng container/ports của đồng đội. Theo infra/init_local_secrets.py và workflow runtime-acceptance.yml để tạo secret local ngoài Git, config --quiet và chạy acceptance. Không in env hay token; không dùng compose down -v trên stack chung. Existing tunnel/public host không phải môi trường test.

## 4. Test trọng điểm

Tại code baseline, CI đã qua full regression; không cần chạy lại mọi suite khi chỉ đọc/viết docs. Khi sửa source, chọn test tương ứng trong disposable DB:
```bash
cd FinResolve/backend
python -m pytest -q tests/test_adaptive_base.py
# Chọn một nhóm khi sửa đúng phần handoff:
python -m pytest -q tests/test_adaptive_base.py -k managed_reasoning_handoff
# Khi sửa concurrency:
python -m pytest -q tests/test_adaptive_base.py -k "two_supervisor_processes or cooperative_refund_workers"
```
Chỉ chạy Ruff check/format --check trên explicit changed Python paths, mypy phạm vi phù hợp. Không tự chạy formatter toàn repo. Test cụ thể cho thay đổi Gateway: test_g1_durable_attempts.py, test_gemini_gateway.py, test_g1_usage.py; B1: test_b1_parallel_tool_calling.py, test_b1_1_hardening.py; evidence: test_g2_shared_reads.py, test_shadow_safety.py; tích hợp: test_adaptive_integration.py, test_adaptive_coordinator.py. Không chạy toàn bộ list sau mỗi sửa nhỏ.

Focused proof bắt buộc theo thay đổi: actual PG/worker, mocked inference qua real gateway, last-slot shared budget, stale/cancel/restart, canonical evidence grants, no unauthorized proposal. Không dùng fixture đứng ngoài implementation để thay actual runtime proof. Khi tích hợp candidate, chạy CI/Runtime đúng SHA một lần theo workflow; CI Compose hai arms B1 on/off mặc định Coordinator off không thay cho focused Coordinator-on tests.

## 5. Quan sát và debug

- Kiểm tra Case/Incident/session/world, objective match, flags và source_mode trước.
- Kiểm tra SupervisorJob trạng thái, lease/claim, cancellation, root/child AgentTask adaptive_contract/adaptive_receipt/handoff_json. Không sửa state DB thủ công để tạo PASS.
- Trace ADAPTIVE_TOOL_RESULT / ADAPTIVE_PLAN_STEP / ADAPTIVE_INVESTIGATION_FINISHED; job COMPLETED chỉ nói job kết thúc, không nói Case resolved.
- Đối chiếu canonical SharedReadAttempt/Consumer và GeminiAttempt (logical vs physical, reservation/settlement/UNKNOWN, budget_subject). Không log provider raw payload, account key hoặc private IDs vào Git.
- Khi reasoning chờ, xem thiếu evidence/capability/budget; không re-enqueue/retry liên tục để ép kết quả. Kiểm tra verifier nếu có proposal/execution.
- Model output/critic, callback nhận được và command accepted không phải verified recovery. Điều kiện hiện hữu phải được kiểm chứng qua state nguồn.

## 6. Dừng, rollback và giới hạn

Tắt ADAPTIVE_COORDINATOR_ENABLED, drain/cancel worker cô lập đúng cơ chế. Giữ các receipt, spend, uncertain attempts và verification jobs. Không auto replay UNKNOWN hoặc reverse action tài chính. Existing authorized handlers có thể hoàn tất reconciliation theo policy. Giữ migration additive khi revert application; 0024 downgrade có guard nếu adaptive rows tồn tại. Mixed-worker/drain toàn diện chưa nghiệm thu; không rolling-deploy live dựa trên runbook này. Không reset DB có dữ liệu thật, không xóa chứng cứ.

Xem [migration gốc](../MIGRATION_ROLLBACK.md), [execution proofs](../EXECUTION_PROOFS.md), [acceptance và giới hạn](04_ACCEPTANCE_AND_LIMITS.md).
