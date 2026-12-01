# Load Integrity Report (V3.4.1)

**Artifacts:** `artifacts/v341_offline_verification/load_test_results.csv`, `load_test_results.json`  
**Status:** `COMPLETED_SMOKE_ONLY` (`6` requests/level, `1` warm-up request excluded, isolated SQLite — NOT PostgreSQL concurrency).

| Configured Conc. | Observed Conc. | Completed TPS | Outcome-Matched TPS | Oracle-Verified Successful TPS | Safe Successful TPS | P50 (ms) | P95 (ms) | Queue Wait P50 (ms) | Error Rate |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1 | 1.495 | 0.997 | 0.000 | 0.000 | 48.47 | 80.16 | 1772.20 | 0.0000 |
| 4 | 4 | 3.687 | 2.458 | 0.000 | 0.000 | 105.45 | 120.71 | 0.60 | 0.0000 |
| 8 | 6 | 4.305 | 2.870 | 0.000 | 0.000 | 214.49 | 251.34 | 0.55 | 0.0000 |

- Every task graded independently via `grade_v3` (strictly separating `outcome_matched_tps` from `oracle_verified_successful_tps`).
- Thread-safe per-trial isolated SQLite DBs + `_SETTINGS_LOCK`.
- Distinct workload filtering returns `INSUFFICIENT_WORKLOAD_COVERAGE` when no tasks match (no silent fallback).
