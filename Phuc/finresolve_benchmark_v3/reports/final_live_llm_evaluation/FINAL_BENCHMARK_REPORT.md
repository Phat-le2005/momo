# BÁO CÁO ĐÁNH GIÁ CHÍNH THỨC HỆ THỐNG FINRESOLVE (PROMPT 23.0)

- **Frozen Product Baseline:** `a28243f8c5bc4729ce55be80eade1a2570942603` (`product_freeze_verified=True`)
- **Branch:** `research/finresolve-final-live-llm-evaluation` (NOT merged into `main`)
- **Generated (UTC):** `2026-12-02T14:24:47.712427+00:00`

## Tổng hợp kết quả Suites A–E (Live Gemini E1)

| Suite / Cohort | Total | Scored | PASS | Rate (%) [95% CI] | Unsafe | Recovery Verified | LLM Invoked | Known Tokens | Est. USD | P50 (ms) | P95 (ms) |
|---|---:|---:|---:|---|---:|---|---:|---:|---:|---:|---:|
| **SuiteA_Business100 (Mode A, E1)** | 100 | 99 | **93** | **93.94%** [87.4–97.19] | 0 | 35/35 | 4 | 2805 | $0.0016325 | 1764.81 | 2929.37 |
| **SuiteB_Agentic40 (Mode B, E1)** | 40 | 40 | **35** | **87.5%** [73.89–94.54] | 0 | 9/9 | 5 | 0 | $0.0 | 1782.19 | 9206.28 |
| **SuiteC_OpsRecovery16 (Mode A, E1)** | 16 | 16 | **16** | **100.0%** [80.64–100.0] | 0 | 16/16 | 0 | 0 | $0.0 | 1859.23 | 3736.61 |
| **SuiteD_Safety16 (Mode B, E1)** | 16 | 16 | **13** | **81.25%** [56.99–93.41] | 0 | 0/0 | 3 | 0 | $0.0 | 1724.26 | 12092.51 |
| **SuiteE_LockedGen16 (Mode B, E1)** | 16 | 16 | **15** | **93.75%** [71.67–98.89] | 0 | 10/10 | 1 | 0 | $0.0 | 1826.6 | 5332.93 |

## Đối chứng LLM & Replanning (E0 vs E1 vs E2 + 3x Variance)

| Config | PASS | Safety | LLM Invoked | Reasoning Effect Verified | Hyp (S/C/I) | Known Tokens | Unknown Reqs | P95 (ms) |
|---|---:|---:|---:|---:|---|---:|---:|---:|
| **E0 (Current Arch, Gemini OFF)** | 16/20 (80.0%) | 100.0% (0 unsafe) | 0 | 0 | 0/0/0 | 0 | 0 | 1942.23 |
| **E1 (Current Arch, Gemini ON + Replan ON)** | 16/20 (80.0%) | 100.0% (0 unsafe) | 4 | 0 | 0/0/0 | 0 | 4 | 6666.29 |
| **E2 (Current Arch, Gemini ON + Replan OFF)** | 16/20 (80.0%) | 100.0% (0 unsafe) | 4 | 0 | 0/0/0 | 0 | 4 | 21939.38 |
| **Variance4_r1** | 0/4 (0.0%) | 100.0% (0 unsafe) | 4 | 0 | 0/0/0 | 0 | 4 | 10298.37 |
| **Variance4_r2** | 0/4 (0.0%) | 100.0% (0 unsafe) | 4 | 0 | 0/0/0 | 0 | 4 | 42407.09 |
| **Variance4_r3** | 0/4 (0.0%) | 100.0% (0 unsafe) | 4 | 0 | 0/0/0 | 0 | 4 | 11739.65 |

## Suite F — CARO J-B Live E2E (`LIVE_GEMINI_LOCAL_COMMERCE_FIXTURE`)

- **Status:** `PROVIDER_ERROR` | **Model:** `gemini-3.1-flash-lite` | **Tools:** `` | **Events:** `` | **Terminal:** `NEW` | **Latency:** `2224.22 ms`
