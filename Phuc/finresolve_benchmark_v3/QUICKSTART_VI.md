# Hướng dẫn nhanh chạy FinResolve Unified Live Benchmark `v3.7.7` (Windows & Linux)

Tài liệu này giúp đồng đội thiết lập môi trường (đồng bộ với `main` `fad694a` và Alembic head `0028_caro_gemini_merge`), cấu hình Native Gemini Gateway Free Tier local (từ mẫu không chứa secret [`.env.gemini.example`](.env.gemini.example) với `--gemini-env .env.gemini.local`) và chạy benchmark 728 nhiệm vụ mà không cần chỉnh sửa mã nguồn.

- **Hướng dẫn bàn giao đầy đủ 23 mục cho AI Agent / Đồng đội:** [README_AGENT_HANDOFF.md](README_AGENT_HANDOFF.md)
- **Báo cáo sửa lỗi độ tin cậy & tái thẩm định `v3.7.7`:** [reports/V377_BENCHMARK_INTEGRITY_REPAIR.md](reports/V377_BENCHMARK_INTEGRITY_REPAIR.md)
- **Báo cáo tái thẩm định 20 tình huống (EXP-A & EXP-B):** [reports/20_case_revalidation/REPORT_20_CASE_REVALIDATION.md](reports/20_case_revalidation/REPORT_20_CASE_REVALIDATION.md)
- **Báo cáo tổng hợp 3 phần (Unified Benchmark / Native Product Experiments / Historical Ablations):** [reports/FINRESOLVE_FINAL_EVALUATION.md](reports/FINRESOLVE_FINAL_EVALUATION.md)

---

## 1. Chuẩn bị môi trường

```bash
git checkout fix/benchmark-v377-integrity
git pull origin fix/benchmark-v377-integrity
cd Phuc/finresolve_benchmark_v3
```

Kích hoạt Python >= 3.12 virtual environment (có `pytest`, `httpx`, `pydantic`, `matplotlib`), sau đó chạy script thiết lập tự động:

```bash
python setup_benchmark.py
```

Script sẽ tự động:
1. Kiểm tra Python, Git, dependencies, Docker/PostgreSQL.
2. Sinh và validate bộ dữ liệu V2 (`Phuc/finresolve_benchmark_v2/datasets/core_v4`, `data_id = 501d9a84...24a` đồng nhất LF giữa Windows và Linux) nếu chưa có.
3. Kiểm tra SHA-256 của bộ dữ liệu V3 (128 tasks).
4. Tạo file `configs/live_benchmark.local.json` từ mẫu (không ghi đè nếu đã tồn tại).
5. Chạy offline smoke test (0 lần gọi Gemini) và xuất `setup_readiness_report.json`.

---

## 2. Kiểm tra trạng thái 728 nhiệm vụ (Preflight)

```bash
python run_benchmark.py --preflight
```

Kết quả sẽ hiển thị số nhiệm vụ `supported` / `unsupported` / `blocked` trên tổng số 728 và tình trạng các hợp đồng `evaluator_private_locked.jsonl`.

*(Tuỳ chọn)* Nếu người quản lý benchmark cung cấp file hợp đồng ẩn `evaluator_private_locked.jsonl`, đặt file đó tại `Phuc/finresolve_benchmark_v3/datasets/evaluator_private_locked.jsonl` (đã được `.gitignore` chặn commit).

---

## 3. Chạy Offline Smoke Test (không cần API key)

```bash
python run_benchmark.py --mode offline --split development --limit 5
```

---

## 4. Cấu hình & Chạy Live Gemini (Free Tier)

1. Tạo file `.env` từ `.env.example` (hoặc export biến môi trường — **tuyệt đối không commit API key**):
   - **Windows (PowerShell):**
     ```powershell
     $env:GEMINI_API_KEY = "YOUR_FREE_TIER_API_KEY"
     ```
   - **Linux / macOS:**
     ```bash
     export GEMINI_API_KEY="YOUR_FREE_TIER_API_KEY"
     ```
2. Mở `configs/live_benchmark.local.json` (git-ignored) và điền rõ:
   - `"model"`: tên model Gemini Free Tier hiện tại (ví dụ theo hạn mức Google AI Studio của bạn).
   - `"free_tier_policy_confirmed": true`
   - `"quota.requests_per_minute"`, `"quota.tokens_per_minute"`, `"quota.requests_per_day"` theo hạn mức thực tế.
   - `"budget.max_total_requests"` và `"budget.max_total_tokens"`.
   - Giữ `"max_paid_cost_usd": 0` và `"allow_paid_fallback": false`.

3. Chạy **Live Gemini Pilot (5 nhiệm vụ development)**:
   ```bash
   python run_benchmark.py --mode live --split development --limit 5 --authorize-live --confirm-free-tier
   ```

4. Chạy **Development / Validation / Full Campaign** (có checkpoint SQLite sau từng task):
   ```bash
   python run_benchmark.py --mode live --split development --authorize-live --confirm-free-tier
   ```

5. **Resume** khi gặp `PAUSED_QUOTA_EXHAUSTED` hoặc dừng giữa chừng (không chạy lại task đã `COMPLETED_SCORED`):
   ```bash
   python run_benchmark.py --resume <campaign_id> --mode live --authorize-live --confirm-free-tier
   ```

6. **Xem tiến độ & Báo cáo:**
   ```bash
   python run_benchmark.py --status <campaign_id>
   python run_benchmark.py --report <campaign_id>
   ```

Hoặc chạy menu tương tác:
```bash
python run_benchmark.py
```

Kết quả chiến dịch được lưu riêng tại `artifacts/campaigns/<campaign_id>/` (git-ignored để bảo vệ raw live logs).
