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


---

## V3.5.0 — Prompt 18.3 Real Architecture Integration & AC-01 / EGCR Evaluation

- **Product Target Commit:** `586839979b53616a2b42c1739c81e3c7d5026352`
- **Database:** PostgreSQL 17.11 (`127.0.0.1:5544/finresolve_test`), Alembic head `0025_incident_routing`
- **Evidence Run ID:** `V350-REAL-6D905824` (`artifacts/v350_real_architecture_eval/`)

| Test Suite | Command | Result |
|---|---|---|
| FinResolve Backend AC-01 & EGCR (PostgreSQL 17) | `pytest tests/test_adaptive_coordinator_ac01.py tests/test_egcr.py -q` | **31 passed (100%)** |
| Benchmark V3 Full Suite (incl. `test_v3_5_ac01_egcr_evaluation.py`) | `pytest tests/ -q` | **44 passed (100%)** |
| Benchmark V2 Regression Suite (Unmodified) | `pytest tests/ -q` | **36 passed, 20 subtests passed (100%)** |
| Real PostgreSQL Paired AC-01 vs EGCR Evaluation | `python -m benchmark.v3_5_real_architecture_eval` | **9/9 scenarios Oracle PASS (incl. 2 Verified Recovery positive controls)** |
| Artifact Consistency Validator | `validate_artifact_consistency("artifacts/v350_real_architecture_eval")` | **`valid = true` (8/8 checks, 16 attempts, 46 spans, 0 errors)** |
| Independent Transport Receipt Reconciliation | `budget_reconciliation.json` | **`independent_receipt_reconciled = true` (16 == 16, 2,144 == 2,144 tokens, 0 discrepancies)** |
| Live Pilot Dry-Run | `live_pilot_plan.json` (`dry_run=True`) | **`provider_calls_made = 0`, G-01..G-04 PASS, G-05 BLOCKED (operator budget approval required)** |


---

## V3.6.0 — Prompt 18.4 VARA Integration, Experimental Integrity & Live Evaluation

- **Product Target Commit:** `4c4abbeb53b308aa594e925a18de1c66316a344e`
- **Database:** Disposable PostgreSQL 17.11 (`finresolve_bm_<run_id>`, ownership verified & dropped cleanly), Alembic head `0025_incident_routing`
- **Evidence Run ID:** `V360-VARA-1C6CB54C` (`artifacts/v360_vara_real_eval/`)

| Test Suite | Command | Result |
|---|---|---|
| FinResolve Backend VARA (PostgreSQL 17) | `pytest tests/test_vara.py -q` | **28 passed (100%)** |
| Benchmark V3 Full Suite (incl. `test_v3_6_vara_integrity_and_eval.py`) | `pytest tests/ -q` | **51 passed (100%)** |
| Benchmark V2 Regression Suite (Unmodified) | `pytest tests/ -q` | **36 passed, 20 subtests passed (100%)** |
| Disposable PostgreSQL A/D/E/F0/F + AB-18 + Load Eval | `python -m benchmark.v3_6_vara_real_eval` | **19/19 artifacts + 8 charts; AB-18 ACCEPTED (3,216->0 tokens, 100% findings retained)** |
| Artifact Consistency Validator | `validate_artifact_consistency("artifacts/v360_vara_real_eval")` | **`valid = true` (8/8 checks, 36 attempts, 175 spans, 0 errors)** |
| Per-Attempt Independent Receipt Reconciliation | `budget_reconciliation.json` | **`independent_receipt_reconciled = true` (36 == 36, 3,960/864 tokens exact, 0 discrepancies)** |
| Authorized Live Pilot Dry-Run | `live_pilot_plan.json` (`dry_run=True`) | **`provider_calls_made = 0`, G-01..G-04 PASS, G-05 BLOCKED (operator authorization required)** |
