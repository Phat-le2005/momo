# Test Results — FinResolve Benchmark V3.4.1

**Date:** 2026-12-01  
**Branch:** `research/benchmark-v3-2-agentic-ai-evaluation`  
**Base Main Commit:** `2807aeca8aa0449a6cf4c153bf86fffe432f9932`  
**Version Contract:** `v3.4.1` (`oracle_v3.4.1`, `span_v1.1.0`)

| Suite / Command | Result |
|---|---|
| `ruff check benchmark/ tests/` | **PASS (0 errors)** |
| Benchmark V3.4.1 `pytest tests/ -q` | **38 passed** (23.53s, incl. 5 new Prompt 18.2 integrity tests) |
| Benchmark V2 `pytest tests/ -q` | **36 passed, 20 subtests passed** (0.99s) |
| `python -m benchmark.v3_4_full_offline_smoke` | **PASS** (`40` physical attempts, `136` spans, `artifact_consistency.valid=True`, `0` errors) |
| `python -m benchmark live-pilot ... --dry-run` | **PASS** (`0` provider calls, `9/10` gates PASS, `LIVE_PILOT_BLOCKED` pending operator budget approval) |
