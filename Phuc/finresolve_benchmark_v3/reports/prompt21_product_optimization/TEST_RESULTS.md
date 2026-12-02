# Prompt 21.0 — Automated Test & Regression Results

Generated: `2026-12-02T11:12:55.349969+00:00`
Branch: `fix/finresolve-final-business-resolution`
PostgreSQL: `PostgreSQL 17.11` (Alembic head `0028_caro_gemini_merge`)

| Test Suite | Passed | Failed | Skipped | Status |
|---|---:|---:|---:|---|
| FinResolve Backend + CARO (`test_adaptive_coordinator_ac01`, `test_egcr`, `test_vara`, `test_caro`, `test_caro_impact`) | **72** | 0 | 0 | **PASS** |
| Benchmark V3 Integrity (`Phuc/finresolve_benchmark_v3/tests/`) | **97** | 0 | 0 | **PASS** |
| Benchmark V2 Financial Core (`Phuc/finresolve_benchmark_v2/tests/`) | **36** (+20 subtests) | 0 | 0 | **PASS** |
| CARO Profile B E2E + Live Gemini Regression (`J-A..J-G`) | **6/7** | 1 | 0 | **PARTIAL_TRANSIENT_TIMEOUT** |

- Live Gemini J-B Invoked: `False` | Consumed: `False` | Tokens: `0` | Models: `[]` | Paid Cost: `$0.00` (Free Tier Confirmed).
