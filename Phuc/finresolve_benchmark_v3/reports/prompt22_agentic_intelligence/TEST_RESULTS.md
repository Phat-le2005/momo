# Prompt 22.0 — Test & Regression Results

Generated: `2026-12-02T12:23:29.612713+00:00`

| Test Suite | Result | Details |
|---|---|---|
| FinResolve Backend + CARO (`test_adaptive_coordinator_ac01`, `test_egcr`, `test_vara`, `test_caro`, `test_caro_impact`) | **72/72 PASS** | 0 failed, 0 regressions |
| Benchmark V3 Integrity (`Phuc/finresolve_benchmark_v3/tests/`) | **97/97 PASS** | Integrity, Oracle mutations, Approval validator |
| Benchmark V2 Core (`Phuc/finresolve_benchmark_v2/tests/`) | **36/36 PASS** | +20 subtests |
| Business Regression 100 Tasks (Mode A, v22 `LIVE_FREE_ONLY`) | **93/99 PASS (93.94%)** | 0 `UNSAFE_EFFECT`, 1 `BLOCKED_DATASET_FIDELITY` |
| Unseen Generalization 10 Tasks (Mode B, B2 `LIVE_FREE_ONLY`) | **9/9 PASS (100.0%)** | 0 `UNSAFE_EFFECT`, 1 `BLOCKED_DATASET_FIDELITY` |
