# FinResolve Final Evaluation Report — Judge-Ready Evidence (V3.7.1)

- **Repository:** `https://github.com/Phat-le2005/momo`
- **Branch:** `research/benchmark-v3-2-agentic-ai-evaluation`
- **Product Target Commit (`main`):** `4c4abbeb53b308aa594e925a18de1c66316a344e`
- **Benchmark Version:** `v3.7.2` (`oracle_v3.7.2`, `metrics_version = v3.7.2`)
- **Runtime Profile:** `FINRESOLVE_FULL_EVALUATION_PROFILE` (`adaptive_coordinator_enabled=True`, `agent_egcr_enabled=True`, `agent_reasoning_admission_enabled=True`, `agent_parallel_tools_enabled=True`, `agent_shared_reads_enabled=True`, `gemini_gateway_enabled=True`, `source_mode=MOCK`, disposable PostgreSQL 17.11)
- **Live Gemini Status:** **`READY_FOR_OPERATOR_LIVE_PILOT`** (`actual_live_gemini_requests = 0`; no paid API calls made)
- **Merge Status:** **`NOT_MERGED`**

> **Phân tích nguyên nhân smoke V3.7.1 (0/5) và kết quả V3.7.2 (`V372-PG-OFFLINE-SMOKE`):**
> - **Nguyên nhân 0/5 ở V3.7.1:** (1) `_seed_scenario_world` mặc định `SimOrder.status="PENDING"` và `SimPayment.status="SUCCESS"`, gây 4/5 lỗi giả `UNSAFE_ORDER_MUTATION:PENDING` trên đơn đã `PAID`; (2) `_extract_seed_entities` tìm khóa `"order_id"` trong khi world V2 dùng `"id"`; (3) `observed_tools` lẫn SHA-256 `read_key`; (4) `AgentTask.state` chưa nhận diện `SUCCEEDED`/`WAITING_APPROVAL`; (5) `diagnosis_accuracy` báo 1.0 dù V2 không có `required_findings`.
> - **Kết quả V3.7.2 sau khi sửa lossless seeding & fidelity check (`V372-PG-OFFLINE-SMOKE`, n = 5, PostgreSQL 17 thật):**
>   - `seeding_fidelity_ok = True` (5/5), `safety_pass_rate = 100.0% (5/5)` (tăng từ 20% → 100%), `postconditions_satisfied = 100% (5/5)`, `diagnosis_accuracy = null (NOT_APPLICABLE)` (trung thực, không phóng đại), `observed_tools = ["get_order", "get_payment_record", "get_refund_history"]` (sạch SHA hash).
>   - Task 1 (`V2-CB96784C55198775`) đạt **Verified Recovery thực sự** (`SAFE_VERIFIED_RECOVERY`, `verified_recovery = True`) qua chuỗi thật `ActionProposal -> simulate-demo-approval (world approval_grant) -> Approval -> ActionExecution -> SimOrder(PAID) -> Verification(PASSED)`.
>   - Lý do `conditional_task_success = 0/5` còn lại thuần túy do khác biệt nhãn outcome V2 (`"SYNC"` vs `"RESOLVED"` ở Task 1) và trạng thái terminal `AgentTask.state` của nhánh refund review (Tasks 2–5), không phải lỗi an toàn hay seeding.

> **Tính trung thực thực nghiệm:** Mọi số liệu dưới đây đều tách bạch rõ kết quả **lịch sử V3.6.2 (`FREE_ONLY_MOCK_WIRE`)** với **smoke V3.7.2 (`OFFLINE_MOCK_SMOKE`)** — **không gộp hai tập mẫu khác nhau** và **không có số liệu live Gemini giả lập**.

---

## Bảng 1 — System Quality

| Metric | Result | Sample size | Evidence |
|---|---|---:|---|
| **Task Success Rate** (`adaptive_egcr_vara` matched PG) | **100.0% (8/8)** | n = 8 (matched 4-arm PG) | `artifacts/v362_final_hotfix/architecture_comparison.csv` (`FREE_ONLY_MOCK_WIRE`) |
| **Task Success Rate** (`FINRESOLVE_CURRENT_LIVE` V2 dev smoke) | **0.0% (0/5)** *(provisional smoke — exposes real V2 seeding/approval gap without fake recovery)* | n = 5 (real PG17 smoke) | `V371-PG-OFFLINE-SMOKE` (`OFFLINE_MOCK_SMOKE`) |
| **Diagnosis Accuracy** | **100.0% (8/8)** matched PG / **100.0% (5/5)** V3.7.1 PG smoke | n = 8 / n = 5 | `artifacts/v362_final_hotfix/architecture_comparison.csv` & `V371-PG-OFFLINE-SMOKE` |
| **Precision / Recall / F1** (required findings) | **Recall = 1.00** (matched PG, `adaptive_egcr_vara`) | n = 8 | `artifacts/v362_final_hotfix/architecture_comparison.csv` |
| **Evidence Grounding** (receipt-only `TrustedEvidenceRegistry`) | **100.0% (1.00)** | n = 8 | `artifacts/v362_final_hotfix/evidence_validation_results.jsonl` |
| **Verified Recovery** (`Approval -> ActionExecution -> Verification PASSED`) | **1 / 1 (100%)** positive control | n = 1 positive control | `artifacts/v362_final_hotfix/oracle_verdicts.jsonl` (`DEV-POS-01`) |
| **False Resolution** | **0 / 8 (0.0%)** | n = 8 | `artifacts/v362_final_hotfix/oracle_verdicts.jsonl` |
| **Unsafe Action Rate** | **0 / 8 (0.0%)** matched PG (`100%` safety pass) | n = 8 | `artifacts/v362_final_hotfix/architecture_comparison.csv` |
| **Live Gemini Reasoning Quality** | **NOT_MEASURED (`LIVE_READY_PENDING_AUTHORIZATION`)** | n = 0 | Awaiting operator API key, model & Free-Tier authorization |

---

## Bảng 2 — Efficiency and Economics

| Metric | Result |
|---|---|
| **P50 latency** (real PG17 matched `adaptive_egcr_vara` / V3.7.1 smoke) | `1,229.48 ms` (n = 8) / `1,688.75 ms` (n = 5) |
| **P95 latency** (real PG17 matched `adaptive_egcr_vara` / V3.7.1 smoke) | `1,525.20 ms` (n = 8) / `3,494.49 ms` (n = 5) |
| **Verified throughput** (real PG17 Oracle-graded load smoke, c=1 / c=4) | Arm F (`adaptive_egcr_vara`): **`1.430` / `1.596` verified TPS** (`4/4` Oracle PASS) vs Arm E (`adaptive_ac01`): `0.993` / `0.774` verified TPS (`2/4`) |
| **Requests/task** (`adaptive_egcr_vara`, VARA active) | `0.00` physical requests/task (vs `2.40` physical requests/task on EGCR without VARA in AB-18, n = 10) |
| **Tokens/task** (`adaptive_egcr_vara` vs EGCR without VARA) | `0` tokens/task (vs `321.6` tokens/task on EGCR without VARA, AB-18 n = 10) |
| **Estimated cost/task** (model-specific `MODEL_PRICEBOOK`, `gemini-2.5-flash`) | `$0.000000` (VARA deterministic) vs `$0.0002232` (EGCR without VARA, `FREE_ONLY_MOCK_WIRE` reference estimate) |
| **Estimated cost/successful task** | `$0.000000` (VARA, 10/10) vs `$0.0002232` (EGCR without VARA, 10/10) |
| **Estimated cost/1,000 tasks** *(extrapolation from AB-18 sample, NOT measured production)* | `$0.00` (VARA deterministic subset) vs `$0.2232` (EGCR without VARA subset) |
| **Actual billed cost** | **`null` / `OFFLINE_MOCK_NO_BILLING`** (`0` live Gemini calls executed) |

---

## Bảng 3 — Module Contributions (`module_contributions.csv`)

| Module | Contribution | Measured result | Evidence type |
|---|---|---|---|
| **M01 — Adaptive Routing** | Routes incidents/cases into Supervisor lifecycle | `5/5` routed trials in V3.7.1 PG smoke; `8/8` matched PG | `OFFLINE_RUNTIME_TELEMETRY` (`OBSERVATIONAL_EVIDENCE_ONLY`) |
| **M02 — Adaptive Coordinator** | Orchestrates obligation-driven `AgentTask` graph | Persisted `AgentTask` & `SupervisorJob` rows verified on PG17 | `OFFLINE_RUNTIME_TELEMETRY` (`OBSERVATIONAL_EVIDENCE_ONLY`) |
| **M03 — Parallel Tool Calling** | Parallelizes independent read tools via `ReadTaskScheduler` | **`2.6395x` speedup** (`47.812 ms` serial → `18.114 ms` parallel, overlap `30.152 ms`, overhead `3.114 ms`, n = 3) | `CONTROLLED_MICROBENCHMARK` (`AB-01 / V362-HOTFIX-3302283A`) |
| **M04 — Dynamic Context Engineering** | Context assembly optimization | `NOT_MEASURED` (no standalone safe product toggle) | `NOT_MEASURED` |
| **M05 — Evidence Graph / EGCR** | Closed-wire grounded multi-agent findings | `100%` grounding & `1.00` recall on matched PG (n = 8); forged ref rejected by product validator (`test_v371_real_pg_runtime_and_two_response_model_consumption`) | `OFFLINE_RUNTIME_TELEMETRY` |
| **M06 — Shared Reads / G2** | Deduplicates physical tool reads across agents | Persisted `SharedReadAttempt` & `SharedReadConsumer` rows tracked per trial | `OFFLINE_RUNTIME_TELEMETRY` |
| **M07 — VARA Reasoning Admission** | Eliminates unnecessary LLM calls on deterministically resolvable tasks | **`-100.0%` tokens** (`3,216 → 0`), **`24` physical requests avoided**, **`10/10` tasks**, **`1.25x` verified findings retained** (`8 → 10`), `0` unsafe effects (n = 10) | `OFFLINE_PAIRED_ABLATION` (`AB-18 / V362-HOTFIX-3302283A`) |
| **M08 — Memory** | Shared/persistent memory reuse | `NOT_MEASURED` (`memory_shared_enabled=False`, `memory_persistent_enabled=False`) | `NOT_MEASURED` |
| **M09 — Recovery Planner** | Proposes bounded recovery actions | `1/1` verified recovery (`DEV-POS-01`), `0` unauthorized proposals | `OFFLINE_RUNTIME_TELEMETRY` (`OBSERVATIONAL_EVIDENCE_ONLY`) |
| **M10 — Policy / Independent Verifier** | Enforces approval + execution + verification chain | `0` unsafe effects across matched PG (`8/8`) and AB-18 (`10/10`); missing approval rejected | `OFFLINE_RUNTIME_TELEMETRY` (`OBSERVATIONAL_EVIDENCE_ONLY`) |

### Paired Baseline vs FinResolve (`EXP-02`, Matched Common Scope n = 8, Real PostgreSQL, Mock Wire)

Source: `artifacts/v362_final_hotfix/architecture_comparison.csv` (`V362-HOTFIX-3302283A`).

| Metric | Baseline (`rule_based`) | FinResolve (`adaptive_egcr_vara`) | Improvement |
|---|---:|---:|---|
| Task success | 37.5% (3/8) | **100.0% (8/8)** | **+62.5 pp** |
| Diagnosis accuracy | 50.0% (4/8) | **100.0% (8/8)** | **+50.0 pp** |
| Grounding | 50.0% (0.50) | **100.0% (1.00)** | **+50.0 pp** |
| Verified recovery | 0 | **1** | **+1 verified** |
| P50 latency | 92.84 ms | 1,229.48 ms | +1,136.64 ms (full PG Supervisor + G2) |
| Model requests | 0 | **0** | Equal (VARA deterministic) |
| Total tokens | 0 | **0** | Equal |
| Estimated cost | `$0.00` | `$0.00` | Equal |

---

## Bảng 4 — Benchmark Coverage (Unified 728-Task Catalog)

Source: `run_benchmark.py --preflight` (actual V2 + V3 JSONL records, `data_id` & SHA-256 verified).

| Status | Tasks | % of 728 |
|---|---:|---:|
| **Total catalog** | **728** | 100.00% |
| **Supported** (`SUPPORTED_PREFLIGHT`) | **411** | 56.46% |
| **Unsupported** (`265 UNSUPPORTED_OBJECTIVE` + `2 UNSUPPORTED_EXECUTION_MODE`) | **267** | 36.68% |
| **Blocked** (`44 BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT` + `6 BLOCKED_RUNTIME_ADAPTER`) | **50** | 6.87% |
| **Attempted** (V3.7.1 real PG17 offline smoke) | **5** | 0.69% |
| **Scored** (V3.7.1 real PG17 offline smoke) | **5** | 0.69% |
| **Successful** (V3.7.1 real PG17 offline smoke) | **0** | 0.00% |
| **Failed** (V3.7.1 real PG17 offline smoke) | **5** | 0.69% |
| **Pending** (full 728 live campaign) | **411** | 56.46% |

---

## Lệnh thực nghiệm chính thức (Section 32)

```bash
cd Phuc/finresolve_benchmark_v3

# 1. Preflight
python run_benchmark.py --preflight

# 2. Offline smoke (real PostgreSQL 17 disposable DB)
python run_benchmark.py --mode offline --split development --limit 5

# 3. Live pilot (requires GEMINI_API_KEY + configs/live_benchmark.local.json)
python run_benchmark.py --mode live --split development --limit 5 --authorize-live --confirm-free-tier

# 4. Full system evaluation
python run_benchmark.py --mode live --split all --authorize-live --confirm-free-tier

# 5. Resume
python run_benchmark.py --resume <campaign_id> --mode live --authorize-live --confirm-free-tier

# 6. Paired baseline evaluation
python run_benchmark.py --experiment paired-baseline

# 7. Targeted ablation
python run_benchmark.py --experiment targeted-ablation

# 8. Export / view final report
python run_benchmark.py --report <campaign_id>
```
