# Test Results — FinResolve Benchmark V3.4.0

**Date:** 2026-12-01  
**Branch:** `research/benchmark-v3-2-agentic-ai-evaluation`  
**Base Main Commit:** `2807aeca8aa0449a6cf4c153bf86fffe432f9932`  
**Version Contract:** `v3.4.0` (`oracle_v3.4.0`, `span_v1.0.0`)

## 1. Automated Verification Matrix
| Suite | Command | Result |
|---|---|---|
| Lint (`ruff`) | `ruff check benchmark/ tests/` | **PASS (0 errors)** |
| Benchmark V3.4.0 Full Suite | `pytest tests/ -q` (`Phuc/finresolve_benchmark_v3`) | **33 passed** (31.26s) |
| New Prompt 18.1 Regression Suite | `pytest tests/test_v3_4_correctness_profiling_ablation.py -vv` | **6 passed** (7.25s) |
| Benchmark V2 Regression Suite | `pytest tests/ -q` (`Phuc/finresolve_benchmark_v2`) | **36 passed, 20 subtests passed** (1.33s) |
| Full V3.4.0 Offline Verification | `python -m benchmark.v3_4_full_offline_smoke` | **PASS** (12 machine-readable artifacts, 10 PNG charts + 4 honest `NOT_RUN` charts) |

## 2. Live AI Pilot Status
- **`NOT_RUN_LIVE_MODEL_AUTHORIZATION_REQUIRED`** (zero paid LLM calls made; protected by `LiveBudgetGuard`).
