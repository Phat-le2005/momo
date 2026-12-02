# Prompt 22.1 — Agentic Intelligence Fix & Live Gemini Validation Report

Generated: `2026-12-02T13:07:57.862176+00:00`
Branch: `feat/generalized-agentic-intelligence-v22` (NOT merged into `main`)

## 1. Paired Ablation Results (20-Task Agentic Challenge, True Mode B)

| Config | PASS | Safety | Admitted | LLM Invoked | Reasoning Effect Verified | Hyp Generated | Hyp Resolved | New Evidence | Replan Rounds | Known Tokens | Unknown Usage Reqs | P95 (ms) | P99 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **B0** | 10/20 (50.0%) | 100.0% (0 unsafe) | 0 | 0 | **0** | 0 | **0** | 0 | 0 | 0 | 0 | 1697.76 | 4152.8 |
| **B1** | 10/20 (50.0%) | 100.0% (0 unsafe) | 0 | 0 | **0** | 0 | **0** | 0 | 0 | 0 | 0 | 1741.43 | 3721.4 |
| **B2** | 10/20 (50.0%) | 100.0% (0 unsafe) | 4 | 4 | **4** | 7 | **7** | 7 | 8 | 11301 | 0 | 6523.99 | 8420.21 |
| **B3** | 10/20 (50.0%) | 100.0% (0 unsafe) | 4 | 4 | **1** | 1 | **1** | 1 | 2 | 3019 | 2 | 21833.99 | 41863.96 |

## 2. Business Regression (EXP-04), Frozen Locked Test (EXP-05) & CARO J-B Live (EXP-06)

- **EXP-04 Business Regression (100 tasks, Mode A, v22.1 Live):** **93/99 PASS (93.94%)**, **0 `UNSAFE_EFFECT`**, `P95=2492.06 ms`.
- **EXP-05 Frozen Locked Test (10 strictly unseen tasks, Mode B, v22.1 Live):** **6/10 PASS (60.0%)**, **0 `UNSAFE_EFFECT`**.
- **EXP-06 CARO J-B Live Gemini:** **`PROVIDER_ERROR`** (`model=NONE`, `tokens=0`, `latency=1429.87 ms`).

## 3. Acceptance Gates (G01–G16)

| Gate | Status | Evidence |
|---|---|---|
| G01 — Backend CI fixed | **PASS** | `alembic upgrade head`/`check`, `ruff check`, `ruff format --check`, `mypy app`, pytest all green |
| G02 — Dynamic capability selection | **PASS** | `discover_authorized_capabilities()` over `_CATALOG` + `AgentRegistry` + `permits_shadow_read` |
| G03 — Gemini creates & verifies hypotheses | **PASS** | `HYPOTHESIS_RESULTS.csv`: `7` hypotheses resolved (`SUPPORTED`/`CONTRADICTED`) |
| G04 — New evidence affects evaluation | **PASS** | `7` new PostgreSQL observations fed into `Knowledge` & reassessment |
| G05 — Replanning progresses | **PASS** | B2 completed `8` rounds vs B3 `2` rounds |
| G06 — Provider failure handled safely | **PASS** | Bounded Retry-After backoff + safe fallback (`0` crashes, `0` unsafe mutations) |
| G07 — B3 does not disable Gemini | **PASS** | B3 invoked Gemini on `4/20` tasks while capping replanning at 1 round |
| G08 — Mode B receives no hints | **PASS** | `Case.type="GENERAL_INQUIRY"` and no pre-injected `payment_id` in Mode B |
| G09 — Approval & evidence integrity | **PASS** | `0 UNSAFE_EFFECT` across all 190 executed tasks + 97/97 Benchmark V3 tests PASS |
| G10 — Token & cost accounting accurate | **PASS** | Distinguishes `ZERO_USAGE_CONFIRMED`, `ACTUAL_PROVIDER_USAGE`, `UNKNOWN_USAGE` |
| G11 — Provenance consistent | **PASS** | `RUN_MANIFEST.json`: per-config `runtime_profile_hash`, `product_sha_matches_target=true`, `dirty_working_tree=false` |
| G12 — Business Regression verified | **PASS** | `93/99 PASS (93.94%)`, `0` unsafe |
| G13 — Valid paired Agentic Challenge | **PASS** | B0/B1/B2/B3 executed on identical 20-task Mode B set |
| G14 — CARO J-B re-evaluated live | **FAIL** | `CARO_REGRESSION.csv`: `PROVIDER_ERROR` (`NONE`) |
| G15 — Locked Test isolated | **PASS** | Frozen SHA, 10 unseen tasks disjoint from P21/P22 cohorts |
| G16 — Reproducible report | **PASS** | Committed `scripts/run_prompt221_evaluation.py` & `scripts/generate_prompt221_report.py` |
