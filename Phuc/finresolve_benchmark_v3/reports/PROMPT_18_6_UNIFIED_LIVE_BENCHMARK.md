# Prompt 18.6 — FinResolve Unified 728-Task Live Benchmark Report (V3.7.0)

- **Repository:** `https://github.com/Phat-le2005/momo`
- **Branch:** `research/benchmark-v3-2-agentic-ai-evaluation`
- **Product Target Main SHA:** `4c4abbeb53b308aa594e925a18de1c66316a344e`
- **Benchmark Version:** `v3.7.0` (`oracle_v3.7.0`, `metrics_version = v3.7.0`, `span_v1.4.0`)
- **Official Evaluation Target:** `FINRESOLVE_CURRENT_LIVE`
- **Handoff Status:** **`UNIFIED_BENCHMARK_DEV_READY`** | **`LIVE_PILOT_READY_PENDING_OPERATOR_AUTHORIZATION`** | **`FULL_CAMPAIGN_BLOCKED`** (missing 44 V3 locked/open-world private contracts & awaiting operator live authorization)
- **Merge Status:** **`NOT_MERGED`** (no merge to `main`, no PR created, no push to `main`)

---

## 1. Kiến trúc Benchmark V3.7.0

Benchmark V3.7.0 chuyển trọng tâm từ so sánh đa nhánh đối chứng sang đánh giá năng lực tổng thể của hệ thống FinResolve hiện tại (`FINRESOLVE_CURRENT_LIVE`) trên toàn bộ danh mục thống nhất **728 nhiệm vụ** (600 V2 Financial Core + 128 V3 Agentic AI) với Gemini thật ở chế độ Free Tier được kiểm soát nghiêm ngặt:

```text
Public Task (UnifiedTaskRecord) + Initial World
                     |
                     v  [Gold Isolation: sanitize_public_task_for_agent()]
       CurrentProductRuntimeAdapter (FINRESOLVE_CURRENT_LIVE)
                     |
        +------------+------------+
        |                         | (khi VARA cho phép LLM)
        v                         v
  Deterministic VARA      AuthorizedGeminiLiveGateway
  (0 LLM calls)           -> QuotaGuard (RPM/TPM/RPD)
                          -> Gemini API (LIVE_FREE_ONLY)
                          -> PersistentRequestLedger (22 fields)
        |                         |
        +------------+------------+
                     v
            Runtime Receipts (TrustedEvidenceRegistry)
                     |
                     v
            Independent Oracle (V3.7.0)  <--- EvaluatorContractStore (Oracle-only)
                     |
                     v
        SQLite Checkpoint (checkpoint_state.sqlite) + 20 Campaign Artifacts + Charts
```

Các runner đối chứng lịch sử (Arms A/D/E/F, AB-01, AB-18) và artifacts V3.5.0–V3.6.2 vẫn được giữ nguyên phục vụ regression.

---

## 2. Actual Product Integration (`FINRESOLVE_CURRENT_LIVE`)

`audit_current_finresolve_runtime()` trong `benchmark/runtime_adapter/current_product_adapter.py` kiểm kê trực tiếp các module đang có trên `main` (`4c4abbeb`):

- **Tích hợp & khả dụng:** `app.main`, `Settings`, `DEFAULT_OBJECTIVES` (`PAYMENT_DELIVERY`, `PAYMENT_SYNC`, `REFUND_REVIEW`), `AdaptiveCoordinator`, `ObligationGraph`, `egcr_reasoning`, `reasoning_admission` (VARA), `ReadTaskScheduler`, `SharedReadService` (G2), `ContextAssembler`, `ManagedGeminiAdapter`, `GeminiGateway`, `IndependentAgentRuntime`, `ShadowSafetyEvaluator`.
- **Benchmark Evaluation Profile (`FINRESOLVE_BENCHMARK_EVALUATION_PROFILE_V370`):** `Settings()` mặc định tắt các cờ adaptive/EGCR/VARA để bảo toàn tương thích B0; profile đánh giá bật rõ `adaptive_coordinator_enabled`, `agent_egcr_enabled`, `agent_reasoning_admission_enabled`, `agent_parallel_tools_enabled`, `agent_shared_reads_enabled`, `gemini_gateway_enabled` trên `source_mode = MOCK` mà không sửa thuật toán suy luận sản phẩm.

---

## 3. Unified 728-Task Registry & Coverage Matrix

Đọc từ bản ghi JSONL thực tế qua `UnifiedDatasetRegistry.load_unified_catalog()` (`benchmark/engine/datasets.py`):

| Dataset | Development | Validation | Locked Test | Open-world | Tổng | Xác minh Hash |
|---|---:|---:|---:|---:|---:|---|
| V2 Financial Core (`datasets/core_v4`) | 300 | 100 | 200 | 0 | **600** | `data_id = 9a51edde...358` (**PASS**, 15,116 assertions) |
| V3 Agentic AI (`datasets/`) | 56 | 28 | 28* | 16* | **128** | `public_tasks_sha256` & `private_dev_val_sha256` (**PASS**) |
| **Tổng danh mục** | **356** | **128** | **228** | **16** | **728** | **Verified** |

*\*44 nhiệm vụ V3 `locked_test` + `open_world_challenge` chưa có file local `datasets/evaluator_private_locked.jsonl` (không commit lên Git) nên được gắn nhãn rõ `BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT`.*

### Phân bố khả năng tương thích (`FINRESOLVE_CURRENT_LIVE`, n = 728)

| Trạng thái | Số lượng | Tỷ lệ / 728 | Ghi chú |
|---|---:|---:|---|
| `SUPPORTED_PREFLIGHT` | **411** | 56.46% | Objective đã đăng ký (`PAYMENT_SYNC`, `PAYMENT_DELIVERY`, `REFUND_REVIEW`) + world tồn tại |
| `UNSUPPORTED_OBJECTIVE` | **265** | 36.40% | Nhiệm vụ ngoài 3 objective đang đăng ký trong `DEFAULT_OBJECTIVES` |
| `UNSUPPORTED_EXECUTION_MODE` | **2** | 0.27% | Kịch bản đa đơn/event schedule ngoài exact-payment runtime |
| `BLOCKED_RUNTIME_ADAPTER` | **6** | 0.82% | Yêu cầu năng lực adapter chưa có trong FinResolve hiện tại |
| `BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT` | **44** | 6.04% | Thiếu file local `evaluator_private_locked.jsonl` |
| **Tổng** | **728** | **100.00%** | Không loại bỏ task khó hay unsupported khỏi mẫu số 728 |

---

## 4. Authorized Gemini Live Gateway & Free Tier Safety

- **Module:** `benchmark/live_gateway.py` (`AuthorizedGeminiLiveGateway`, `LiveAuthorizationContext`, `QuotaGuard`, `PersistentRequestLedger`).
- **11 điều kiện bắt buộc (fail-closed):** `live_mode_selected`, `operator_confirmed`, `GEMINI_API_KEY`, `model_id` chỉ định rõ, `LIVE_FREE_ONLY`, `free_tier_policy_confirmed`, `allow_paid_fallback=False`, `max_paid_cost_usd=0`, `quota_rpm/rpd > 0`, `max_total_requests/tokens > 0`, DB/dataset/Oracle/ledger readiness. Thiếu bất kỳ điều kiện nào → chặn cứng với `0` outbound HTTP requests.
- **Free Tier Safety:** Ghi nhận `FREE_TIER_STATUS_OPERATOR_DECLARED` (không giả định actual billed cost = `$0` khi chưa có xác minh billing API).
- **Quota Guard & HTTP 429:** Theo dõi RPM/TPM/RPD (kèm `daily_safety_margin`), tách biệt `countTokens` và `generateContent`, thread-safe in-flight reservations, phân loại HTTP 429 (`PER_MINUTE_RATE_LIMIT`, `TOKEN_LIMIT`, `DAILY_QUOTA_EXHAUSTED`, `TEMPORARY_PROVIDER_OVERLOAD`, `UNKNOWN_RESOURCE_EXHAUSTION`), tôn trọng `Retry-After`, chuyển trạng thái `PAUSED_QUOTA_EXHAUSTED` khi hết daily quota. Không hoàn trả reservation khi gặp `UNKNOWN_USAGE`.
- **Persistent Request Ledger:** Ghi đủ 22 trường bắt buộc ra `model_requests.jsonl` và `quota_ledger.jsonl`; chặn tuyệt đối API key / `Authorization` / `x-goog-api-key`.
- **Legacy paths:** `ProductRuntimeAdapter`, `ablation/framework.py`, và `live_pilot.py` vẫn giữ nguyên khóa fail-closed `LIVE_EXECUTION_NOT_IMPLEMENTED`.

---

## 5. SQLite Checkpoint, Resume & Comprehensive AI Metrics

- **Module:** `benchmark/campaign_state.py` (`CampaignCheckpointStore`, `ResumeContract`) & `benchmark/live_campaign.py`.
- **Lifecycle:** 10 trạng thái campaign (`CREATED`..`COMPLETED`/`PAUSED_QUOTA_EXHAUSTED`/`FAILED`) và 10 trạng thái per-task (`NOT_RUN`..`COMPLETED_SCORED`/`QUOTA_PAUSED`/`UNSUPPORTED`/`BLOCKED`).
- **Resume Contract:** Xác minh đủ 9 trường provenance (`product_sha`, `benchmark_sha`, `dataset_hash`, `model_id`, `runtime_profile_hash`, `evaluator_version`, `config_hash`, `seed`, `repetitions`). Từ chối resume nếu cấu hình thay đổi; bỏ qua `COMPLETED_SCORED` để tránh duplicate; không reset ngân sách đã tiêu thụ.
- **Metrics & Artifacts:** Xuất đủ 20 artifact chuẩn trong `artifacts/campaigns/<campaign_id>/` (git-ignored để bảo vệ raw live responses) và biểu đồ từ dữ liệu đo thực tế trong `figures/`. Tách riêng nhóm `LIVE_CAMPAIGN_DETERMINISTIC` và `LIVE_CAMPAIGN_GEMINI_INVOKED`.

---

## 6. Hardened Independent Oracle (V3.7.0) & CI Attestation

- **Oracle (`benchmark/common_oracle.py`):**
  - Bắt buộc `order_id` liên kết giữa receipt `get_order` và `get_payment_record` cho `AMOUNT_OR_CURRENCY_CONFLICT`.
  - Xác minh phạm vi `payment_id` cho `CALLBACK_RECEIVED` và `CALLBACK_ABSENT_IN_COVERED_HISTORY`.
  - Từ chối receipt thiếu `world_epoch` hoặc `material_revision` (`None`).
  - Chuỗi recovery đầy đủ: `initial_order_status != PAID -> policy_decision_allowed -> proposal >= 1 -> approval_verified -> action_execution_verified -> after_order_status == PAID -> Verification PASSED`.
  - Phân tách rõ `worker_no_exception`, `task_processed`, `reached_terminal_state`, `oracle_scored`, `task_success`.
- **CI Attestation (`benchmark/ci_verification.py`):** Chỉ chuyển `M11` sang `PASS` khi có bằng chứng check-run GitHub Actions thực tế khớp đúng `candidate_sha` với `conclusion == "success"`. Không chấp nhận truyền thủ công `"success"`.

---

## 7. Cross-Platform Setup & Launcher (Windows / Linux)

- `setup_benchmark.py`: Tự kiểm tra Python >= 3.11, Git, venv, dependencies, Docker/PostgreSQL CLI, tự sinh & validate V2 `core_v4` nếu chưa có, kiểm tra hash V2/V3, copy `configs/live_benchmark.example.json` → `configs/live_benchmark.local.json` (không ghi đè), chạy offline smoke, xuất `setup_readiness_report.json` với `0` lệnh gọi Gemini.
- `run_benchmark.py`: Menu tương tác `[0]`–`[11]` + CLI `--preflight`, `--mode offline|live`, `--split`, `--limit`, `--resume`, `--status`, `--report`, `--authorize-live`, `--confirm-free-tier`.
- Hướng dẫn ngắn cho đồng đội: xem `QUICKSTART_VI.md`.

---

## 8. Regression, Mock Transport & Offline Smoke Results

| Bộ kiểm thử / Lệnh | Kết quả |
|---|---|
| Benchmark V3 Full Suite (`python -m pytest tests/ -q`, gồm `test_v3_7_unified_live_benchmark.py`) | **66 passed** (27.45s, 0 failed, 0 skipped) |
| Benchmark V2 Regression Suite (`python -m pytest tests/ -q`) | **36 passed, 20 subtests passed** (0.93s, không sửa mã V2) |
| V2 Corpus Validation (`bench.py validate --dataset datasets/core_v4`) | **PASS** (15,116 assertions, 0 failures, `data_id` khớp tuyệt đối) |
| `python setup_benchmark.py --no-generate-v2` | **PASS** (`UNIFIED_BENCHMARK_DEV_READY`, `offline_smoke_passed = true`, `actual_gemini_requests_made = 0`) |
| `python run_benchmark.py --preflight` | **PASS** (728 total / 411 supported / 267 unsupported / 50 blocked) |
| `python run_benchmark.py --mode live --split development --limit 5` (chưa authorize) | **FAIL-CLOSED PASS** (`exit = 2`, `external_provider_requests = 0`, `LIVE_PILOT_READY_PENDING_OPERATOR_AUTHORIZATION`) |

---

## 9. Remaining Blockers

1. **Operator Live Authorization:** Chưa có `GEMINI_API_KEY`, `model`, `quota` thực tế và xác nhận Free Tier từ operator → `actual_live_requests = 0`, giữ trạng thái `LIVE_PILOT_READY_PENDING_OPERATOR_AUTHORIZATION`.
2. **Hidden V3 Locked Contracts:** Thiếu 44 hợp đồng private trong `datasets/evaluator_private_locked.jsonl` (cần cung cấp local ngoài Git nếu muốn chấm đầy đủ Locked Test / Open-world) → `FULL_CAMPAIGN_BLOCKED`.
3. **GitHub CI on Final V3.7.0 SHA:** Chờ workflow `FinResolve Benchmark CI` hoàn tất trên commit vừa push (`M11 = PENDING_CI`).
4. **Product Capability Coverage (411 / 728):** 265 nhiệm vụ thuộc objective ngoài 3 objective hiện có của `DEFAULT_OBJECTIVES`, 2 nhiệm vụ cần event schedule, 6 nhiệm vụ cần runtime adapter mở rộng.
