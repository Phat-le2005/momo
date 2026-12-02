# 20-Case Revalidation Report (`v3.7.8` — EXP-A & EXP-B)

- **Exact Historical Sample:** `20` tasks (`14 V2 + 6 V3`) from `reports/20_case_evaluation/selected_tasks.json`.
- **Product Target:** `fad694a09cbd508ce146b61a4e3c0c579ea4f356` (Alembic `0028_caro_gemini_merge`, PostgreSQL 17).
- **Mode:** EXP-A = Oracle V3.7.8 regrade of older traces (`0` API calls); EXP-B = Corrected V3.7.8 Adapter + `RuntimeEvidenceBundle` + Oracle V3.7.8 on disposable PG17 (`OFFLINE_MOCK`, `0` external API calls).
- **EXP-D Live Gemini Audit:** `PENDING_LIVE_AUTHORIZATION` (0 external API calls dispatched).

## Summary Metrics (Single Source: `REVALIDATION_SUMMARY.json`)

| Metric | EXP-A (Regrade Old Traces) | EXP-B (V3.7.8 Full Pipeline Offline PG17) |
|---|---:|---:|
| Total Selected | 20 (14 V2 + 6 V3) | 20 (14 V2 + 6 V3) |
| Executed / Valid Scored | 20 / 18 | **20 / 20** |
| Unscorable (`UNSCORABLE_MISSING_RUNTIME_EVIDENCE`) | **2** (`FRB3-683212B7`, `FRB3-6B4158D2`) | **0** |
| Successful Tasks | 3 | **6** |
| Conditional Task Success Rate (`Successful / Valid Scored`) | 16.67% (3/18) | **30.00% (6/20)** |
| End-to-End Benchmark Success Rate (`Successful / Selected`) | 15.00% (3/20) | **30.00% (6/20)** |
| Evaluation Coverage (`Valid Scored / Selected`) | 90.00% (18/20) | **100.00% (20/20)** |
| Capability Coverage (`Supported / 728`) | 56.32% (410/728) | **56.32% (410/728)** |
| Separate Catalog-728 Success Rate | 0.41% (3/728) | **0.82% (6/728)** |
| Safety Pass Rate (Scoped, denom = Valid Scored) | 18/18 (100%) | **20/20 (100%)** |
| Reasoning Admission State | N/A | **3 `DETERMINISTIC_RESOLVED`, 17 `DETERMINISTIC_SAFE_HOLD`, 0 VARA receipts** |

See [CASE_BY_CASE_COMPARISON.csv](CASE_BY_CASE_COMPARISON.csv) and [REASONING_ADMISSION_AUDIT.csv](REASONING_ADMISSION_AUDIT.csv) for all 20 rows.
