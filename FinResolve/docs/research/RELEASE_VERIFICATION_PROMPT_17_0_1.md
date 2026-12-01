# RELEASE VERIFICATION — PROMPT 17.0.1

- **Branch:** `research/prompt17-0-baseline-audit`
- **Base Reviewed Commit:** `b9c256f85605d6a92ee25ffeed25c551b9b44f1c`
- **Main Branch Status:** `origin/main` @ `bc40d7e6ee516131639e7c29c3caedbc9727d227` (untouched; no merge into `main`)
- **B1 Branches Status:** `research/b1-parallel-tool-calling` (`70bef38`) and `research/b1-main-integration` (`78be43c`) untouched

## 1. Automated Verification Matrix

| Check | Command | Status | Result |
|---|---|---|---|
| Prompt 17.0.1 Benchmark, Oracle v2, Isolation, Token/Cost, Track B & Safety Suite | `pytest tests/test_prompt17_benchmark.py -vv` | **PASS** | 6 passed, 0 failed |
| Benchmark Reliability v2 Regression Suite | `pytest tests/test_benchmark_reliability_v2.py -q` | **PASS** | 12 passed, 0 failed |
| Phuc Benchmark v2 Regression Suite | `pytest tests/ -q` (in `Phuc/finresolve_benchmark_v2`) | **PASS** | 30 passed, 20 subtests passed |
| Ruff Lint & Format | `ruff format --check` / `ruff check` (all modified files) | **PASS** | All checks passed (0 errors) |
| Mypy Strict Type Check | `python -m mypy --no-incremental` (all modified app files) | **PASS** | Success: no issues found in 4 source files |
| Track A Full Baseline (24×3) | `run_prompt17_benchmark(..., trials=3)` | **PASS** | 72/72 `deterministic`, 72/72 `existing_taskforce`, 0 errors, 0 safety violations |
| Track B End-to-End MiniStore | `run_track_b_e2e_benchmark(db)` | **PASS** | `VERIFIED_RECOVERY`, `CONFIRMED`, MTTD `2.098 ms`, MTTR `35.339 ms` |
| Live Gemini Baseline (`gemini-3.6-flash`) | `run_prompt17_benchmark(..., modes=("single_agent_llm",), splits=("development",), trials=1)` | **EXECUTED (10/10 TIMEOUT)** | 27 invocations captured (3 exact succeeded, 17 ReadTimeout, 2 HTTP 429, 5 TLS ConnectError), 0 safety violations |
| PostgreSQL 17 Local Execution | `postgresql+psycopg://finresolve@127.0.0.1:5544/finresolve_test` | **BLOCKED (LOCAL ENV)** | Port `5544` not running; local `postgresql-x64-17` on `5432` requires password (`fe_sendauth: no password supplied`) |
| Docker Runtime Acceptance | `docker compose ...` | **BLOCKED (LOCAL ENV)** | `docker` CLI is not installed / not in `PATH` on this Windows host |

## 2. Scope & Integrity Attestation

- Historical Prompt 17.0 artifacts under `FinResolve/docs/research/artifacts/prompt17_0/` were **not** modified.
- No AI planner heuristics or policies were tuned to inflate benchmark scores.
- No fabricated PostgreSQL, Docker, Parallel, or Live LLM numbers were written.
- No `.env` secrets or API keys were logged or committed.
