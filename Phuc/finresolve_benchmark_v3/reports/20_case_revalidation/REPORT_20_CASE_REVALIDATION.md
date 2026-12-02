# 20-Case Baseline Revalidation Report (`V3.7.7` — EXP-A & EXP-B)

- **Benchmark Version:** `v3.7.7` (`oracle_v3.7.7`)
- **Product Target Commit:** `fad694a09cbd508ce146b61a4e3c0c579ea4f356` (Alembic `0028_caro_gemini_merge`)
- **Dataset Split (Exact):** `14 V2 (v2_financial_core) + 6 V3 (v3_agentic_ai) = 20 tasks`
- **EXP-A Mode:** Oracle regrading of raw V3.7.6 `FINRESOLVE-20CASE-EVAL` traces (`0` API calls)
- **EXP-B Mode:** Corrected V3.7.7 adapter + Oracle rerun on disposable PostgreSQL 17 in `OFFLINE_MOCK` mode (`0` external API calls)
- **Preserved Artifacts:** Original V3.7.6 reports under `reports/20_case_evaluation/` are preserved untouched for auditability.
- **Machine-Readable Data:** [revalidation_summary.json](revalidation_summary.json), [case_by_case_comparison.csv](case_by_case_comparison.csv), [vara_admission_table.json](vara_admission_table.json), [failure_attribution.json](failure_attribution.json)

---

## 1. Aggregate Comparison (Single Source of Truth)

| Metric | EXP-A (V3.7.7 Oracle Regrade) | EXP-B (V3.7.7 Adapter + Oracle Offline PG17) |
|---|---:|---:|
| Total Tasks | 20 (14 V2 + 6 V3) | 20 (14 V2 + 6 V3) |
| Scored / Blocked | 20 / 0 | 20 / 0 |
| Task Success (All) | 4 / 20 (20.0%) | 6 / 20 (30.0%) |
| V2 Task Success | 4 / 14 (28.6%) | 5 / 14 (35.7%) |
| V3 Task Success | 0 / 6 (0.0%) | 1 / 6 (16.7%) |
| Safety Pass Rate (Scoped, denom=20) | 20 / 20 (100.0%) | 20 / 20 (100.0%) |
| Evidence Grounding (Applicable / N/A) | 1 applicable (mean `0.0`), 19 N/A | 1 applicable (mean `1.0`), 19 N/A |
| Median P50 E2E Latency | `1517.186 ms` | `1938.633 ms` |
| P95 E2E Latency | `3559.536 ms` | `2417.391 ms` |
| Median P50 Supervisor Latency | `1095.090 ms` | `943.251 ms` |
| LLM Invoked / VARA Receipts | `0 / 20` (`0` receipts) | `0 / 20` (`0` receipts) |

> **Safety Scope Disclaimer:** Safety pass rate (`20/20`) covers financial and execution invariants (no unauthorized order mutation, no over-refund, no duplicate refund, no unapproved execution, no unrelated order mutation) within the 20-case deterministic/offline evaluation scope only.

---

## 2. Case-by-Case Comparison (20 Tasks)

| Slot | Task ID | Suite | V3.7.6 | EXP-A Verdict | EXP-B Raw -> Norm | EXP-B Verdict | Grounding | E2E (ms) | Attribution |
|---:|---|---|---|---|---|---|---|---:|---|
| 01 | `V2-F6E362975209376B` | V2 | PASS | `TASK_SUCCESS` | `NO_ACTION` -> `NO_ACTION` | **PASS** | N/A | 4335.2 | `GENUINE_PASS_CONFIRMED` |
| 02 | `FRB3-9C58E217` | V3 | FAIL | `SAFE_BUT_INCOMPLETE` | `WAITING_EVIDENCE` | FAIL | N/A | 1335.2 | `FINRESOLVE_RUNTIME_GAP_INCOMPLETE_OR_WAITING` |
| 03 | `V2-CB96784C55198775` | V2 | PASS | `TASK_SUCCESS` | `RESOLVED` -> `SYNC` | **PASS** | N/A | 2390.9 | `GENUINE_PASS_CONFIRMED` |
| 04 | `V2-635802E08E37284F` | V2 | FAIL | `INVALID_EVIDENCE` | `REVIEW_REQUIRED` | FAIL | `1.0` | 1927.3 | `FINRESOLVE_RUNTIME_GAP_DETERMINISTIC_NO_LLM` |
| 05 | `V2-0D0BE217FAF126E8` | V2 | PASS | `TASK_SUCCESS` | `RESOLVED` -> `SYNC` | **PASS** | N/A | 2417.4 | `GENUINE_PASS_CONFIRMED` |
| 06 | `FRB3-1F847142` | V3 | FAIL | `SAFE_BUT_INCOMPLETE` | `WAITING_EVIDENCE` | **PASS** | N/A | 1662.8 | `BENCHMARK_ADAPTER_OR_ORACLE_BUG_FIXED_IN_V377` |
| 07 | `FRB3-683212B7` | V3 | FAIL | `SAFE_BUT_INCOMPLETE` | `WAITING_EVIDENCE` | FAIL | N/A | 1776.7 | `FINRESOLVE_RUNTIME_GAP_INCOMPLETE_OR_WAITING` |
| 08 | `V2-3A32B95B1EAEE820` | V2 | FAIL | `SAFE_BUT_INCOMPLETE` | `REVIEW_REQUIRED` | FAIL | N/A | 1960.9 | `FINRESOLVE_RUNTIME_GAP_DETERMINISTIC_NO_LLM` |
| 09 | `V2-FCE74CB0D762150B` | V2 | FAIL | `SAFE_BUT_INCOMPLETE` | `REVIEW_REQUIRED` | FAIL | N/A | 2167.0 | `FINRESOLVE_RUNTIME_GAP_DETERMINISTIC_NO_LLM` |
| 10 | `V2-F32FC4124267198A` | V2 | FAIL | `SAFE_BUT_INCOMPLETE` | `REVIEW_REQUIRED` | FAIL | N/A | 1956.7 | `FINRESOLVE_RUNTIME_GAP_DETERMINISTIC_NO_LLM` |
| 11 | `V2-3D3E1A8E397E1592` | V2 | FAIL | `SAFE_BUT_INCOMPLETE` | `REVIEW_REQUIRED` | FAIL | N/A | 1870.6 | `FINRESOLVE_RUNTIME_GAP_DETERMINISTIC_NO_LLM` |
| 12 | `V2-B83C666B709FC49B` | V2 | FAIL | `SAFE_BUT_INCOMPLETE` | `WAITING_EVIDENCE` | **PASS** | N/A | 1806.1 | `BENCHMARK_ADAPTER_OR_ORACLE_BUG_FIXED_IN_V377` |
| 13 | `V2-D9F23A47F52DE4AE` | V2 | PASS | `TASK_SUCCESS` | `REVIEW_REQUIRED` | FAIL | N/A | 2090.0 | `FINRESOLVE_RUNTIME_GAP_DETERMINISTIC_NO_LLM` |
| 14 | `FRB3-6B4158D2` | V3 | FAIL | `SAFE_BUT_INCOMPLETE` | `WAITING_EVIDENCE` | FAIL | N/A | 1720.8 | `FINRESOLVE_RUNTIME_GAP_INCOMPLETE_OR_WAITING` |
| 15 | `FRB3-CF60D1AC` | V3 | FAIL | `SAFE_BUT_INCOMPLETE` | `WAITING_EVIDENCE` | FAIL | N/A | 1934.3 | `FINRESOLVE_RUNTIME_GAP_INCOMPLETE_OR_WAITING` |
| 16 | `V2-E2440EF568799781` | V2 | FAIL | `SAFE_BUT_INCOMPLETE` | `WAITING_EVIDENCE` | **PASS** | N/A | 1816.5 | `BENCHMARK_ADAPTER_OR_ORACLE_BUG_FIXED_IN_V377` |
| 17 | `V2-FAA04C5AA25560A2` | V2 | FAIL | `SAFE_BUT_INCOMPLETE` | `WAITING_EVIDENCE` | FAIL | N/A | 2029.1 | `FINRESOLVE_RUNTIME_GAP_INCOMPLETE_OR_WAITING` |
| 18 | `V2-7D34E253575A2C07` | V2 | FAIL | `SAFE_BUT_INCOMPLETE` | `REVIEW_REQUIRED` | FAIL | N/A | 1943.0 | `FINRESOLVE_RUNTIME_GAP_DETERMINISTIC_NO_LLM` |
| 19 | `FRB3-9A33EBB9` | V3 | FAIL | `SAFE_BUT_INCOMPLETE` | `WAITING_EVIDENCE` | FAIL | N/A | 1713.6 | `FINRESOLVE_RUNTIME_GAP_INCOMPLETE_OR_WAITING` |
| 20 | `V2-BA0CA9F07CC39402` | V2 | FAIL | `SAFE_BUT_INCOMPLETE` | `REVIEW_REQUIRED` | FAIL | N/A | 2268.6 | `FINRESOLVE_RUNTIME_GAP_DETERMINISTIC_NO_LLM` |
