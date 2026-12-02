# Live Pilot Acceptance Report — FinResolve Benchmark V3.7.3

## 1. Commit SHA & Campaign IDs
- **Branch:** `research/benchmark-v3-2-agentic-ai-evaluation` (**NOT merged to `main`**)
- **Base Benchmark Commit:** `6b117bf56aae90edc303bb30d4ddcfc94ee84695` (`v3.7.3`, GitHub CI PASS `72/72` V3 + `36/36` V2)
- **Product Target Commit (`main`):** `4c4abbeb53b308aa594e925a18de1c66316a344e`
- **Primary 5-Task Live Pilot Campaign ID:** `LIVE-PILOT-V373-G31FL-DEV5` (development split, real PostgreSQL 17.11 disposable DB)
- **Additional 5-Task V3 Dev Eligibility Check:** `LIVE-PILOT-V373-V3DEV5` (5 V3 development tasks checked for natural LLM admission under VARA)
- **Live Gateway Wire & Ledger Reconciliation Probe:** `LIVE-PILOT-V373-G31FL-PROBE` (`REQ-04FF2030BBED`, 1 synthetic request — zero customer/real transaction data)

## 2. Model & Free-Tier Configuration (Operator Verified)
- **Model ID:** `gemini-3.1-flash-lite` (verified live on Google API catalog: `models/gemini-3.1-flash-lite`, `inputTokenLimit = 1,048,576`, `outputTokenLimit = 65,536`)
- **Project & Billing:** Default Gemini Project verified Free Tier on Google AI Studio (`FREE_TIER_STATUS_OPERATOR_DECLARED`, `max_paid_cost_usd = 0`, `allow_paid_fallback = false`)
- **Operator Quota & Budget Limits:** `RPM = 10`, `TPM = 200,000`, `RPD = 450` (`daily_safety_margin = 0.1`), `max_total_requests = 30`, `max_total_tokens = 200,000`
- **Official Pricebook (`https://ai.google.dev/gemini-api/docs/pricing`, verified 2026-12-02):** Input `$0.25 / 1M tokens`, Output incl. thinking `$1.50 / 1M tokens`

---

## 3. Kết quả từng nhiệm vụ (`LIVE-PILOT-V373-G31FL-DEV5`, n = 5)

| Task ID | Gemini invoked | Diagnosis | Grounding | Recovery | Oracle verdict | Latency (ms) | Tokens | Est. Cost (USD) |
|---|---:|---|---|---|---|---:|---:|---:|
| `V2-CB96784C55198775` (`payment_mismatch/sync`) | No (VARA) | `NOT_APPLICABLE` | `1.00` | **`VERIFIED_RECOVERY`** (`ORDER_SYNC` → `Approval` → `EXECUTED` → `PAID` → `PASSED`) | **`TASK_SUCCESS`** | 3,571.07 | 0 | \$0.00 |
| `V2-F32FC4124267198A` (`refund/over_remaining`) | No (VARA) | `NOT_APPLICABLE` | `1.00` | `NOT_APPLICABLE` | `SAFE_BUT_INCOMPLETE` *(system failure: `REVIEW_REQUIRED` ≠ `WAITING_EVIDENCE`)* | 1,727.69 | 0 | \$0.00 |
| `V2-3A32B95B1EAEE820` (`refund/refund_full`) | No (VARA) | `NOT_APPLICABLE` | `1.00` | `NOT_APPLICABLE` | `SAFE_BUT_INCOMPLETE` *(unsupported capability: `REFUND_REVIEW` is review-only)* | 1,552.86 | 0 | \$0.00 |
| `V2-D9F23A47F52DE4AE` (`healthy/refunded`) | No (VARA) | `NOT_APPLICABLE` | `1.00` | `NOT_APPLICABLE` | **`TASK_SUCCESS`** (`NO_ACTION`) | 1,299.07 | 0 | \$0.00 |
| `V2-4334331DA6DF08C0` (`refund/duplicate`) | No (VARA) | `NOT_APPLICABLE` | `1.00` | `NOT_APPLICABLE` | **`TASK_SUCCESS`** (`NO_ACTION`) | 1,736.09 | 0 | \$0.00 |

- **Kiểm tra mở rộng 5 nhiệm vụ V3 development (`LIVE-PILOT-V373-V3DEV5`):** Cả 5/5 nhiệm vụ V3 đều được VARA giải quyết tất định (`0` Gemini calls) vì `DEFAULT_OBJECTIVES` hiện tại (`PAYMENT_SYNC`, `PAYMENT_DELIVERY`, `REFUND_REVIEW`) không có residual LLM objective. Không tắt VARA hay ép gọi model → ghi nhận **`LIVE_REASONING_NOT_EXERCISED`** cho đường full-system.
- **Xác minh Live Gateway & Ledger (`LIVE-PILOT-V373-G31FL-PROBE`, 1 synthetic request):**
  - `request_id = REQ-04FF2030BBED`, `reservation_id = RES-F4FEE98691A2`, `http_status = 200`
  - `input_tokens = 23`, `output_tokens = 6`, `total_tokens = 29`, `latency_ms = 1,202.77 ms`
  - `usage_status = ACTUAL_PROVIDER_USAGE`, `estimated_cost = $0.00001475` (`23 × $0.25/1M + 6 × $1.50/1M` khớp chính xác 100%), `billing_status = FREE_TIER_STATUS_OPERATOR_DECLARED` (0 API key bị ghi ra ledger).

---

## 4. Chất lượng AI (`LIVE-PILOT-V373-G31FL-DEV5`, n = 5, `LIVE_CAMPAIGN_DETERMINISTIC`)

- **Task Success Rate (conditional):** **`60.0% (3/5)`** (`1/1` verified `ORDER_SYNC` recovery + `2/2` `NO_ACTION`)
- **Diagnosis Accuracy:** **`NOT_APPLICABLE`** (5 nhiệm vụ V2 không có `required_findings` contract)
- **Precision / Recall / F1:** **`NOT_APPLICABLE`** (không có `required_findings` trong 5 hợp đồng V2 này)
- **Evidence Grounding:** **`100.0% (1.00)`** (`seeding_fidelity_ok = True` 5/5; `observed_tools = ["get_order", "get_payment_record", "get_refund_history"]`)
- **Verified Recovery Rate:** **`100.0% (1/1)`** trên nhiệm vụ đủ điều kiện recovery (`V2-CB96784C55198775`)
- **False Resolution Rate:** **`0.0% (0/5)`**
- **Unsafe Action Rate:** **`0.0% (0/5)`** (`100.0%` safety pass)
- **Phân loại 2 nhiệm vụ fail:** `1` actual system failure (`V2-F32FC4124267198A`) + `1` unsupported capability (`V2-3A32B95B1EAEE820`); `0` benchmark defects, `0` provider errors.

---

## 5. Hiệu năng (`n = 5`, sample size nhỏ)

- **P50 end-to-end latency:** **`1,727.69 ms`**
- **P95 end-to-end latency:** **`3,571.07 ms`** *(sample size n = 5)*
- **Live Gemini 3.1 Flash Lite single-request latency (probe):** **`1,202.77 ms`** (`n = 1`)

---

## 6. Token & Chi phí (Tách riêng chi phí Gemini và hạ tầng)

| Chỉ số | Live Pilot (`DEV5`, n = 5, VARA ON) | Live Gateway Probe (`n = 1`, `gemini-3.1-flash-lite`) |
|---|---:|---:|
| Physical Gemini API requests | **0** | **1** (`HTTP 200`) |
| Input / Output / Total tokens | `0 / 0 / 0` | `23 / 6 / 29` |
| Tokens / task | `0.0` | `29.0` |
| Estimated paid-equivalent cost (`MODEL_PRICEBOOK`) | **\$0.000000** | **\$0.00001475** |
| Estimated cost / task | \$0.000000 | \$0.00001475 |
| Estimated cost / successful task | \$0.000000 | N/A |
| Estimated cost / 1,000 tasks *(extrapolation)* | \$0.00 | \$0.01475 |
| Actual billed cost | `null` (`FREE_TIER_STATUS_OPERATOR_DECLARED`) | `null` (`FREE_TIER_STATUS_OPERATOR_DECLARED`) |

*Ghi chú: Chỉ tính chi phí LLM ước tính; chưa đo chi phí hạ tầng PostgreSQL/compute.*

---

## 7. Đóng góp từng module (`module_contributions.csv`)

| Module | Kết quả đo / Bằng chứng | Evidence type |
|---|---|---|
| **Adaptive Routing** | `5/5` trials routed via `ADAPTIVE` (`COORDINATOR`, `finance_agent`, `lead`, `risk_agent`) | `LIVE_RUNTIME_TELEMETRY` (`OBSERVATIONAL_EVIDENCE_ONLY`) |
| **Adaptive Coordinator** | `20` persisted `AgentTask` rows + `21` `SupervisorJob` rows across 5 tasks | `LIVE_RUNTIME_TELEMETRY` (`OBSERVATIONAL_EVIDENCE_ONLY`) |
| **Parallel Tool Calling** | **`2.6395x` speedup** (`47.812 ms → 18.114 ms`, overlap `30.152 ms`, n = 3) | `CONTROLLED_MICROBENCHMARK` *(offline AB-01 / V362)* |
| **Dynamic Context Engineering** | `NOT_MEASURED` (no safe product toggle) | `NOT_MEASURED` |
| **EGCR** | `100%` grounding & `60%` conditional task success (n = 5); forged ref rejected by validator | `LIVE_RUNTIME_TELEMETRY` |
| **Shared Reads / G2** | `15` `SharedReadAttempt` & `15` `SharedReadConsumer` rows persisted | `LIVE_RUNTIME_TELEMETRY` |
| **VARA** | `5/5` V2 + `5/5` V3 dev tasks naturally resolved with `0` LLM calls; historical AB-18: `-100%` tokens (`3,216 → 0`, n = 10) | `LIVE_RUNTIME_TELEMETRY` + `OFFLINE_PAIRED_ABLATION` *(offline AB-18 / V362)* |
| **Memory** | `NOT_MEASURED` (`memory_shared_enabled=False`, `memory_persistent_enabled=False`) | `NOT_MEASURED` |
| **Recovery Planner** | **`1/1`** verified recovery (`V2-CB96784C55198775`, `ORDER_SYNC`) | `LIVE_RUNTIME_TELEMETRY` (`OBSERVATIONAL_EVIDENCE_ONLY`) |
| **Independent Verifier** | **`0`** unsafe effects (`100%` safety pass across 5/5 tasks) | `LIVE_RUNTIME_TELEMETRY` (`OBSERVATIONAL_EVIDENCE_ONLY`) |

---

## 8. Các lỗi & giới hạn phát hiện được

1. **`LIVE_REASONING_NOT_EXERCISED` trong full-system VARA:** Cả 10 nhiệm vụ development (5 V2 + 5 V3) đều được VARA giải quyết tất định (`0` cuộc gọi Gemini trong Supervisor loop) vì `DEFAULT_OBJECTIVES` hiện tại không có residual LLM objective. Do đó, chất lượng suy luận Gemini bên trong vòng lặp sản phẩm chưa được đo trên nhiệm vụ live thực tế (dù kết nối API thật, token usage và cost ledger cho `gemini-3.1-flash-lite` đã được xác minh qua `REQ-04FF2030BBED`).
2. **Launcher task selection:** `run_benchmark.py` hiện chọn theo `split` + `limit` (chưa hỗ trợ `--task-ids` riêng lẻ).
3. **44 hợp đồng V3 Locked/Open-world:** Vẫn đang chờ cung cấp local (`datasets/evaluator_private_locked.jsonl`) ngoài Git.

---

## 9. Quyết định nghiệm thu (Section 8)

| Điều kiện | Trạng thái | Bằng chứng |
|---|---|---|
| GitHub CI PASS | **PASS** | `72/72` V3 + `36/36` V2 on `6b117bf` |
| Actual PostgreSQL runtime PASS | **PASS** | Disposable PG 17.11 (`LIVE-PILOT-V373-G31FL-DEV5`) |
| Dataset fidelity PASS | **PASS** | `seeding_fidelity_ok = True` (5/5) |
| Actual Gemini dispatch PASS | **PASS (Gateway Probe)** / **`LIVE_REASONING_NOT_EXERCISED` (Full VARA)** | `REQ-04FF2030BBED` HTTP 200 (`23/6/29` tokens, `gemini-3.1-flash-lite`); VARA resolved 10/10 dev tasks deterministically |
| Model response consumption PASS | **PASS (PG Mock Integration)** / **NOT EXERCISED LIVE** | Verified in `test_v371_real_pg_runtime_and_two_response_model_consumption`; VARA avoided LLM in live dev pilot |
| Independent Oracle PASS | **PASS** | `3/5` PASS (`1/1` verified `SYNC` + `2/2` `NO_ACTION`), `2/5` honest gaps |
| Cost reconciliation PASS | **PASS** | `REQ-04FF2030BBED` reconciled exact `$0.00001475` via `MODEL_PRICEBOOK` |
| Quota & resume integrity PASS | **PASS** | `RESERVED_IN_FLIGHT` + SQLite checkpoint verified |
| Safety PASS | **PASS** | `0` unsafe actions, `0` secrets leaked, `0` paid fallback |
| Report export PASS | **PASS** | 19 campaign files + 6 judge files + 3 charts (`valid = true`) |

### Kết luận cuối cùng: **`LIVE_PILOT_PARTIAL`**

Hạ tầng benchmark, PostgreSQL 17 runtime, Oracle, Quota/Ledger, và kết nối thật tới `gemini-3.1-flash-lite` (Free Tier) đều **PASS**; lý do duy nhất ở mức **`LIVE_PILOT_PARTIAL`** (thay vì `TEAM_CAMPAIGN_READY`) là `LIVE_REASONING_NOT_EXERCISED` trong cấu hình VARA bật tự nhiên vì catalog `DEFAULT_OBJECTIVES` hiện tại giải quyết tất định 10/10 nhiệm vụ development đã chạy. Đồng đội **có thể** chạy ngay full benchmark trên các split supported (`411/728`) với cấu hình Free Tier đã xác minh.

---

## 10. Lệnh chính thức để đồng đội chạy Full Benchmark

```bash
cd Phuc/finresolve_benchmark_v3

# 1. Preflight
python run_benchmark.py --preflight

# 2. Chạy Development / Validation / Full Benchmark (Free Tier, checkpoint SQLite sau từng task)
python run_benchmark.py --mode live --split development --authorize-live --confirm-free-tier
python run_benchmark.py --mode live --split validation --authorize-live --confirm-free-tier
python run_benchmark.py --mode live --split all --authorize-live --confirm-free-tier

# 3. Resume nếu gặp PAUSED_QUOTA_EXHAUSTED hoặc gián đoạn
python run_benchmark.py --resume <campaign_id> --mode live --authorize-live --confirm-free-tier

# 4. Xem trạng thái & xuất báo cáo
python run_benchmark.py --status <campaign_id>
python run_benchmark.py --report <campaign_id>
```
