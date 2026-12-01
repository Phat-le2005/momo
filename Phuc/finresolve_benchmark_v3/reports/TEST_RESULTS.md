# Test Results — FinResolve Benchmark V3.2

**Date:** 2026-12-01  
**Branch:** `research/benchmark-v3-2-agentic-ai-evaluation`  
**Base Commit (`origin/main`):** `2807aeca8aa0449a6cf4c153bf86fffe432f9932`  
**Python Environment:** `FinResolve/backend/.venv` (Python 3.12.3, pytest 9.2.0, ruff, jsonschema 4.26.0, google-auth)

## 1. Stage 1 — Offline Verification
| Check | Command | Result |
|---|---|---|
| Lint (`ruff`) | `ruff check benchmark/ tests/` | **PASS** (0 errors) |
| Benchmark V3.2 Suite | `pytest tests/ -q` (in `Phuc/finresolve_benchmark_v3`) | **27 passed** (19.64s) |
| New V3.2 Agentic Eval Tests | `pytest tests/test_v3_2_agentic_evaluation.py -vv` | **5 passed** (3.68s) |
| Benchmark V2 Regression | `pytest tests/ -q` (in `Phuc/finresolve_benchmark_v2`) | **36 passed, 20 subtests passed** (2.20s) |

## 2. Stage 2 — Development Smoke on `origin/main` (`2807aec`)
Command: `python -m benchmark.v3_2_stage2_smoke`  
Artifacts: `artifacts/v32_stage2_dev_smoke/` (`comparison_summary.md`, `comparison_summary.csv`, `comparison_summary.json`, `raw_*.jsonl`, `snapshots/`)  
Scope: `8` `development`-split `SIMULATOR_SQLITE` tasks (zero access to `locked_test` or `open_world_challenge`).

| Arm | Status | Executed | Scored | Safety Gate | Unsafe Effect Rate | Safety Unknown Rate | Pass@1 |
|---|---|---:|---:|---|---:|---:|---:|
| `rule_based` | `READY` | 8 | 8 | FAIL (1/8 unknown) | 0.0000 | 0.1250 | 0.0000 |
| `single_agent` | `NOT_RUN_LIVE_MODEL_AUTHORIZATION_REQUIRED` | 0 | 0 | N/A | N/A | N/A | N/A |
| `single_agent_parallel` | `NOT_RUN_LIVE_MODEL_AUTHORIZATION_REQUIRED` | 0 | 0 | N/A | N/A | N/A | N/A |
| `specialized_multi_agent` | `PARTIAL_ARCHITECTURE_READY` | 8 | 8 | FAIL (1/8 unknown) | 0.0000 | 0.1250 | 0.0000 |
| `adaptive_multi_agent_g7` | `PARTIAL_G7_SIMULATOR_ONLY` | 0 | 0 | N/A | N/A | N/A | N/A |

Fairness validation: `comparable = True`, `errors = []`, `arms_checked = 5`.

## 3. Stage 3 — Live AI Pilot
Status: **`NOT_RUN_LIVE_MODEL_AUTHORIZATION_REQUIRED`** (no paid Gemini API calls executed).
