# Test Results — Benchmark V3.7.8 Integrity Completion (EXP-E)

- **Database:** PostgreSQL 17.11 (`127.0.0.1:5544/finresolve_test`), Alembic head `0028_caro_gemini_merge`
- **Product Code Modified:** `0` files under `FinResolve/`

| Suite | Scope / Pipeline Path Verified | Result |
|---|---|---|
| `tests/test_v3_7_8_integrity_completion.py` | G01–G15 full pipeline: 84 real V3 contracts, 2-order postconditions, `RuntimeEvidenceBundle` mutations, lossless multi-order/multi-payment loader, 11-check approval integrity, mixed-campaign denominators, 728 capability matrix, SQLite atomic checkpoint, concurrency guard, provenance manifest | **6 passed, 0 failed** |
| `tests/test_v3_7_7_integrity_and_oracle_mutations.py` | Cross-platform LF `V2_DATA_ID`, 15 Oracle mutations + positive controls, grounding N/A, QuotaGuard `listModels` & concurrent exposure, ambiguous correlation | **9 passed, 0 failed** |
| Benchmark V3 Full Suite (`pytest tests/ -q` on PG17) | End-to-end PG17 runtime adapter, Supervisor jobs, model consumption, native gateway accounting, checkpoint/resume, Oracle | **97 passed, 0 failed** |
| Benchmark V2 Regression (`pytest tests/ -q` & `bench.py validate`) | Frozen V2 dataset & validator (15,116 assertions) | **36 passed, 20 subtests passed** |
| FinResolve Backend Regression (`test_adaptive_coordinator_ac01`, `test_egcr`, `test_vara`, `test_gemini_routing`, `test_gemini_gateway`, `test_g2_shared_reads`) | Unmodified FinResolve product backend on PG17 `0028_caro_gemini_merge` | **164 passed, 0 failed** |
| Unified EDA (`unified_eda/run_unified_eda.py`) | 728-task reproducible EDA (0 API calls, 0 private gold exported) | **PASS** (`4` charts + CSV/JSON/MD) |
