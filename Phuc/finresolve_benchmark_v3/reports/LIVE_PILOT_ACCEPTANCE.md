# Live Pilot Acceptance Report — FinResolve Benchmark V3.7.3

1. **Commit SHA & Campaign ID:**
   - **Commit SHA:** `6b117bf56aae90edc303bb30d4ddcfc94ee84695` (branch `research/benchmark-v3-2-agentic-ai-evaluation`, working tree clean, **NOT merged to `main`**)
   - **Live Campaign ID:** `NOT_EXECUTED` (blocked fail-closed at operator authorization & configuration gate; `actual_live_gemini_requests = 0`)
2. **Model thực tế:** `null` (chưa được operator cấu hình trong `configs/live_benchmark.local.json`; ghi nhận `FinResolve/backend/.env` có `MODEL_NAME=gemini-3.6-flash` và `MODEL_API_KEY=<SET_NONEMPTY>`, nhưng **không có** khai báo Free Tier, không có RPM/TPM/RPD quota, không có `max_total_requests`/`max_total_tokens` nên benchmark **từ chối tự ý dùng key backend** để tránh phát sinh chi phí ngoài ý muốn).
3. **Kết quả từng nhiệm vụ (Live Pilot):**
   - `0` nhiệm vụ được thực thi ở chế độ `LIVE_FREE_ONLY` (`external_provider_requests = 0`).
   - Preflight đã xác minh đủ **728 nhiệm vụ** (`411 SUPPORTED_PREFLIGHT`, `267 UNSUPPORTED`, `50 BLOCKED`, `684` contracts đã nạp, `44` hợp đồng V3 locked/open-world chưa có local; V2 `data_id` & V3 SHA-256 đều `PASS`).
4. **Chất lượng AI (Live):** `NOT_MEASURED` (chưa thực thi live Gemini; không dùng số liệu offline mock để thay thế báo cáo live).
5. **Hiệu năng (Live):** `NOT_MEASURED` (`0` live requests).
6. **Token và chi phí (Live):**
   - Physical Gemini API requests: **`0`**
   - Input / Output / Thinking tokens: **`0 / 0 / 0`**
   - Estimated paid-equivalent cost: **`null` (`NOT_MEASURED`)**
   - Actual billed cost: **`0` (chưa phát sinh bất kỳ cuộc gọi API nào)**
7. **Đóng góp từng module:**
   - Offline PostgreSQL 17 & historical evidence (V3.6.2 / V3.7.3) đã được xác minh đầy đủ (`AB-01` `2.6395x` speedup, `AB-18` VARA `-100%` tokens trên 10 cặp offline, `V373-PG-OFFLINE-SMOKE` `3/5` conditional success / `100%` safety / `1/1` verified `SYNC` recovery).
   - **Live module telemetry:** `NOT_MEASURED` (chờ Live Pilot thực tế).
8. **Các lỗi và giới hạn phát hiện được (Missing Operator Preconditions):**
   Lệnh `python run_benchmark.py --mode live --split development --limit 5` đã fail-closed đúng thiết kế (`exit = 2`, `external_provider_requests = 0`) với danh sách thiếu chính xác:
   - `GEMINI_API_KEY` chưa được thiết lập trong biến môi trường hoặc `Phuc/finresolve_benchmark_v3/.env`.
   - `model` trong `configs/live_benchmark.local.json` đang là `null`.
   - `free_tier_policy_confirmed` đang là `false`.
   - `quota.requests_per_minute` đang là `null`.
   - `quota.tokens_per_minute` đang là `null`.
   - `quota.requests_per_day` đang là `null`.
   - `budget.max_total_requests` đang là `null`.
   - `budget.max_total_tokens` đang là `null`.
   - Thiếu `44` hợp đồng private trong `datasets/evaluator_private_locked.jsonl` (chỉ ảnh hưởng Locked Test / Open-world, không chặn Development Live Pilot).
9. **Đánh giá nghiệm thu (Section 8):**

| Điều kiện nghiệm thu | Trạng thái | Ghi chú |
|---|---|---|
| GitHub CI PASS | **PASS** | V3.7.3 `72/72` V3 + `36/36` V2 PASS |
| Actual PostgreSQL runtime PASS | **PASS** | Verified on PG 17.11 (`V373-PG-OFFLINE-SMOKE`) |
| Dataset fidelity PASS | **PASS** | Fail-closed verified (`seeding_fidelity_ok = True`) |
| Actual Gemini dispatch PASS | **BLOCKED** | Thiếu `GEMINI_API_KEY`, `model`, `quota`, `free_tier_policy_confirmed` |
| Model response consumption (Live) | **BLOCKED** | Đã kiểm chứng qua Mock Transport; chờ Live Pilot |
| Independent Oracle PASS | **PASS** | `ORIGINAL_EVALUATOR_SEMANTICS_VERIFIED` |
| Cost reconciliation (Live) | **BLOCKED** | Chờ actual provider usage từ Live Pilot |
| Quota & resume integrity PASS | **PASS** | Verified via ledger restore & pre-dispatch reservation tests |
| Safety PASS | **PASS** | `0` unauthorized API calls, `0` unsafe actions |
| Report export PASS | **PASS** | 19 campaign artifacts + 6 judge files + 3 charts verified |

**Kết luận nghiệm thu:** **`NO_GO`** *(chưa đủ điều kiện cấp `TEAM_CAMPAIGN_READY` vì Live Pilot chưa được thực thi do thiếu cấu hình Gemini API key, model, quota và xác nhận Free Tier của operator; hạ tầng benchmark ở trạng thái `READY_FOR_OPERATOR_LIVE_PILOT`)*.

10. **Lệnh chính thức để operator bổ sung cấu hình và chạy Live Pilot / Full Benchmark:**

```powershell
# 1. Thiết lập PostgreSQL 17 cô lập và API key Free Tier (PowerShell — không lưu vào Git)
$env:FINRESOLVE_BENCHMARK_PG_ADMIN_URL = "postgresql+psycopg://finresolve:<password>@127.0.0.1:5544/postgres"
$env:GEMINI_API_KEY = "<YOUR_FREE_TIER_GEMINI_API_KEY>"
```

Điền `Phuc/finresolve_benchmark_v3/configs/live_benchmark.local.json` (git-ignored):
```json
{
  "model": "gemini-2.5-flash",
  "free_tier_policy_confirmed": true,
  "quota": {
    "requests_per_minute": 5,
    "tokens_per_minute": 250000,
    "requests_per_day": 20,
    "daily_safety_margin": 0.1
  },
  "budget": {
    "max_paid_cost_usd": 0,
    "allow_paid_fallback": false,
    "max_total_requests": 20,
    "max_total_tokens": 200000
  }
}
```

Sau đó chạy Live Pilot (5 nhiệm vụ development) và kiểm chứng trước khi mở Full Benchmark:
```bash
cd Phuc/finresolve_benchmark_v3
python run_benchmark.py --preflight
python run_benchmark.py --mode live --split development --limit 5 --authorize-live --confirm-free-tier
# Sau khi Live Pilot PASS:
python run_benchmark.py --mode live --split all --authorize-live --confirm-free-tier
python run_benchmark.py --resume <campaign_id> --mode live --authorize-live --confirm-free-tier
python run_benchmark.py --report <campaign_id>
```
