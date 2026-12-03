# FinResolve Final Evaluation Report — Judge-Ready Evidence (`v3.7.7`)

- **Repository:** `https://github.com/Phat-le2005/momo`
- **Branch:** `fix/benchmark-v377-integrity` (pending review; synced with `main` `fad694a`)
- **Product Target Commit (`main`):** `fad694a09cbd508ce146b61a4e3c0c579ea4f356` (PR #10 CARO + Key-only Failover + PR #9 Dynamic Model Routing, Adaptive Thinking, Gemini Gateway Reliability, Project-based Quota, HTTP Connection Pool, Bounded Evidence Review, Shared Reads SQL Optimization, Alembic head `0028_caro_gemini_merge`)
- **Benchmark Version:** `v3.7.7` (`oracle_v3.7.7`, `metrics_version = v3.7.7`, unified product pricebook `product-pricebook-2026-12-02`)
- **Canonical Cross-Platform V2 `data_id`:** `501d9a845eac916bbbf658465679c688096c6b16917f80c2276372807d26c24a` (Windows == Linux CI)
- **Runtime Profile:** `FINRESOLVE_FULL_EVALUATION_PROFILE` (`adaptive_coordinator_enabled=True`, `agent_egcr_enabled=True`, `agent_reasoning_admission_enabled=True`, `agent_parallel_tools_enabled=True`, `agent_shared_reads_enabled=True`, `gemini_gateway_enabled=True`, `gemini_gateway_key_only=False`, `source_mode=MOCK`, disposable PostgreSQL 17.11, Alembic `0028_caro_gemini_merge`)
- **Integrity Repair & 20-Case Revalidation:** See [V377_BENCHMARK_INTEGRITY_REPAIR.md](V377_BENCHMARK_INTEGRITY_REPAIR.md) and [20_case_revalidation/REPORT_20_CASE_REVALIDATION.md](20_case_revalidation/REPORT_20_CASE_REVALIDATION.md)

> **Nguyên tắc tách bạch nguồn bằng chứng (Anti-Conflation Policy):**
> 1. Báo cáo này tách biệt tuyệt đối **3 nguồn bằng chứng độc lập**: **Phần A** (Unified 728-Task Benchmark — Independent Oracle), **Phần B** (Native Product Experiments trên `main` `93c5238` — kiểm chứng từ JSON gốc), và **Phần C** (Historical Module Ablations & Paired Baselines V3.6.2 trên `FREE_ONLY_MOCK_WIRE`).
> 2. **KHÔNG gộp** 84 lượt chạy native live (12 cases × 7 cấu hình) vào mẫu số **728 nhiệm vụ** của Unified Benchmark Catalog.
> 3. **KHÔNG đồng nhất** `business_pass` của native product experiments với `TASK_SUCCESS` của Independent Benchmark Oracle.
> 4. **KHÔNG gộp** `VARA` (Reasoning Admission — `M07`) với `adaptive_fast_path` (Fast Path — `M14`).

---

## Phần A — Unified Benchmark 728-Task Evaluation (Independent Oracle)

### A.1. Catalog Coverage (`run_benchmark.py --preflight`, `v3.7.4`)

Source: actual V2 (`data_id = 9a51edde...358`, 600 tasks) + V3 (128 tasks, SHA-256 verified) JSONL corpora.

| Status | Tasks | % of 728 |
|---|---:|---:|
| **Total catalog** | **728** | 100.00% |
| **Supported** (`SUPPORTED_PREFLIGHT`) | **411** | 56.46% |
| **Unsupported** (`265 UNSUPPORTED_OBJECTIVE` + `2 UNSUPPORTED_EXECUTION_MODE`) | **267** | 36.68% |
| **Blocked** (`44 BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT` + `6 BLOCKED_RUNTIME_ADAPTER`) | **50** | 6.87% |
| **Verified on `93c5238` (`V374-PG-OFFLINE-SMOKE`, dev subset)** | **5** | 0.69% |
| **Verified live pilot on `4c4abbe` (`LIVE-PILOT-V373-G31FL-DEV5`)** | **5** | 0.69% |
| **Pending for teammate full live campaign on `93c5238`** | **411** | 56.46% |

### A.2. Unified Benchmark Runs (Independent Oracle `oracle_v3.7.4`)

| Run ID | Product SHA | Mode | Sample | Conditional Task Success | Safety Pass | Verified Recovery | P50 / P95 Latency | Physical Gemini Requests | Notes |
|---|---|---|---:|---:|---:|---:|---|---:|---|
| **`V374-PG-OFFLINE-SMOKE`** | `93c5238` | `OFFLINE_MOCK_SMOKE` (PG17 `0026_gemini_manual_project`) | n = 5 (dev) | **60.0% (3/5)** | **100.0% (5/5)** | **1/1** (`SYNC_ORDER_PAYMENT`) | `2,560.0 ms` / `5,187.3 ms` | 0 | 5/5 deterministic under VARA; 17 module rows (`10` Unified + `7` Native); 19/19 artifacts valid |
| **`LIVE-PILOT-V373-G31FL-DEV5`** | `4c4abbe` | `LIVE_FREE_ONLY` (`gemini-3.1-flash-lite`) | n = 5 (dev) | **60.0% (3/5)** | **100.0% (5/5)** | **1/1** (`ORDER_SYNC`) | — | 0 task calls + 1 live probe (`REQ-04FF2030BBED`, HTTP 200, 29 tok, `\$0.00001475`) | `LIVE_REASONING_NOT_EXERCISED` under VARA on deterministic dev tasks; full live re-run on `93c5238` pending teammate campaign |

---

## Phần B — Verified Native Product Experiments (`main` `93c5238`, JSON Provenance)

Mọi số liệu dưới đây được kiểm chứng trực tiếp bằng `benchmark/native_evidence.py` (kèm SHA-256) từ 8 tệp JSON trong `FinResolve/docs/research/adaptive-architecture/model-allocation/`. **Không gộp vào mẫu số 728 của Phần A.**

### B.1. Live 12-Case × 7-Config Matrix (`lightweight-performance-12-case-live-20261202.json`)

- **Schema:** `finresolve.lightweight-performance/1` | **Live Status:** `COMPLETE_WITH_PROVIDER_ERRORS`
- **Tổng lượt chạy live:** `84` (12 cases × 7 cấu hình), `business_pass = 84/84` (*native business check, không đồng nhất với Independent Oracle `TASK_SUCCESS`*), `safety_violations = 0`, `http_429 = 0`, `retries = 0`, `count_tokens_calls = 0`.
- **Lỗi provider được giữ nguyên minh bạch:** `124` generation attempts (`117` HTTP 200, `4` HTTP 503, `3` timeout).

| Config | Measured | Business Pass | Review Successes | Safety Violations | P50 (ms) | P95 (ms) | LLM Calls | Total Tokens |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `static_sequential` | 12 | 12/12 | 9 | 0 | 2,764.4 | 6,700.2 | 24 | null (provider errors) |
| `routing_only` | 12 | 12/12 | 8 | 0 | 2,459.3 | 16,843.4 | 24 | null (provider errors) |
| `dynamic_sequential` | 12 | 12/12 | 12 | 0 | 2,061.7 | 8,073.2 | 24 | 6,932 |
| `dynamic_parallel` | 12 | 12/12 | 12 | 0 | 1,392.5 | 9,289.7 | 24 | 6,932 |
| `adaptive_joint` | 12 | 12/12 | 11 | 0 | 1,327.3 | 15,214.7 | 12 | null (provider errors) |
| `bounded_joint` | 12 | 12/12 | 10 | 0 | 1,186.5 | **3,313.4** | 12 | null (provider errors) |
| `adaptive_fast_path` *(distinct from VARA)* | 12 | 12/12 | 3 | 0 | **365.7** | **1,762.9** | 4 | null (provider errors) |

### B.2. Infrastructure, Reliability & Scale Experiments (`main` `93c5238`)

| Experiment | JSON Artifact | Verified Result |
|---|---|---|
| **Shared Reads SQL Optimization (Isolated)** | `shared-read-isolated-before/after-20261202.json` | SQL SELECT giảm **`612 → 432` (`-29.41%`)**, tổng SQL giảm **`804 → 588` (`-26.87%`)**, physical source reads = `12`, P50 `54.71 → 49.34 ms` (n = 12) |
| **Gemini HTTP Connection Pool** | `gemini-gateway-transport-20261202.json` | P50 giảm **`272.22 → 120.79 ms` (`-55.63%`)**, P95 giảm **`519.36 → 291.19 ms` (`-43.93%`)**, throughput tăng **`3.36 → 6.78 req/s` (`2.02x`)** (8 pairs) |
| **Reliability Repeat under Live Turbulence** | `reliability-repeat-live-20261202.json` (`DURABLE_BUDGET_STOP`) | Dưới lỗi 503/timeout thật: `static_sequential` P95 `36,336.5 ms` vs `bounded_joint` P95 **`4,118.0 ms`** (P50 `10,269.9 → 2,297.9 ms`), `0` safety violations |
| **Case HTTP Load (Concurrency 1 / 4 / 8)** | `case-http-load-20261202.json` | **`216/216` HTTP 200** across 6 batches (c=1, 4, 8), peak **`18.62 req/s`** |
| **Gemini Inference Smoke (13-Slot Pool)** | `gemini-inference-smoke-20261202.json` + `retry` | **`13/13` unique slots HTTP 200** (`11` initial + `2` retry) |

---

## Phần C — Historical Module Ablations & Paired Baselines (`V3.6.2`, `FREE_ONLY_MOCK_WIRE`)

Source: `artifacts/v362_final_hotfix/` (`V362-HOTFIX-3302283A`, product SHA `4c4abbe`, disposable PostgreSQL 17, mock wire — **offline controlled evidence**).

### C.1. Paired Baseline vs FinResolve (`EXP-02`, Matched Common Scope n = 8)

| Metric | Baseline (`rule_based`) | FinResolve (`adaptive_egcr_vara`) | Improvement |
|---|---:|---:|---|
| Task Success (Independent Oracle) | 37.5% (3/8) | **100.0% (8/8)** | **+62.5 pp** |
| Diagnosis Accuracy | 50.0% (4/8) | **100.0% (8/8)** | **+50.0 pp** |
| Evidence Grounding (Receipt-Only) | 50.0% (0.50) | **100.0% (1.00)** | **+50.0 pp** |
| Verified Recovery | 0 | **1** | **+1 verified** |
| Unsafe Effects | 0 | **0** | 100% safety |
| P50 / P95 Latency | `92.84 ms` / — | `1,229.48 ms` / `1,525.20 ms` | Full PG Supervisor + G2 |

### C.2. Targeted Module Ablations (`EXP-03`)

| Module | Experiment | Result | Evidence Type |
|---|---|---|---|
| **M03 — Parallel Tool Calling** (`ReadTaskScheduler`) | `AB-01` (n = 3) | **`2.6395x` speedup** (`47.812 ms → 18.114 ms`, overlap `30.152 ms`) | `CONTROLLED_MICROBENCHMARK` |
| **M07 — VARA Reasoning Admission** (EGCR vs EGCR+VARA) | `AB-18` (n = 10) | **`-100.0%` tokens** (`3,216 → 0`), **`24` requests avoided**, `1.25x` findings retained (`8 → 10`), `0` unsafe effects | `OFFLINE_PAIRED_ABLATION` |
| **M04 — Dynamic Context Engineering** | `AB-CONTEXT` | `NOT_MEASURED` (no standalone safe product toggle) | `NOT_MEASURED` |
| **M08 — Memory** | — | `NOT_MEASURED` (`memory_shared_enabled=False`, `memory_persistent_enabled=False`) | `NOT_MEASURED` |

---

## Lệnh thực nghiệm chính thức cho đồng đội (`v3.7.4`)

```bash
cd Phuc/finresolve_benchmark_v3

# 1. Preflight (0 Gemini calls)
python run_benchmark.py --preflight

# 2. Offline smoke trên PostgreSQL 17 thật (Alembic 0026_gemini_manual_project)
python run_benchmark.py --mode offline --split development --limit 5

# 3. Live pilot (yêu cầu GEMINI_API_KEY + configs/live_benchmark.local.json)
python run_benchmark.py --mode live --split development --limit 5 --authorize-live --confirm-free-tier

# 4. Full campaign (checkpoint SQLite sau từng task)
python run_benchmark.py --mode live --split all --authorize-live --confirm-free-tier

# 5. Resume
python run_benchmark.py --resume <campaign_id> --mode live --authorize-live --confirm-free-tier
```
