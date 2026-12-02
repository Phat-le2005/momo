# FinResolve Benchmark Handoff (`v3.7.4`)

- **Branch:** `research/benchmark-v3-2-agentic-ai-evaluation`
- **Synchronized Product `main` SHA:** `93c52383dc953aee9f8a1d480626a580f6f628b9`
- **Alembic Head:** `0026_gemini_manual_project`
- **Handoff Status:** **`MAIN_SYNC_READY_FOR_TEAM_HANDOFF`**
- **Live Campaign Status:** **`LIVE_PILOT_PARTIAL`** (offline PG17 smoke `V374-PG-OFFLINE-SMOKE` verified on `93c5238`; live pilot `LIVE-PILOT-V373-G31FL-DEV5` verified on `4c4abbe`; full live campaign on `93c5238` ready for teammates)

## What Was Synchronized in V3.7.4

1. Cleanly merged `origin/main` (`93c5238`) with zero conflicts and zero modifications to product code (`FinResolve/`) or V2 benchmark (`Phuc/finresolve_benchmark_v2/`).
2. Updated `EXPECTED_ALEMBIC_HEAD` to `0026_gemini_manual_project` and `PRODUCT_TARGET_COMMIT` to `93c52383dc953aee9f8a1d480626a580f6f628b9`.
3. Unified pricebook cost estimation (`benchmark/live_gateway.py`) with product `app.ai_core.pricebook.standard_text_rates` (`gemini-3.1-flash-lite`, `gemini-3.5-flash-lite`, `gemini-3.6-flash`).
4. Prevented synthetic `gemini-test-fast` account seeding in `LIVE_FREE_ONLY` mode and captured real `SharedReadConsumer.use_kind`, routed models/projects, and Alembic head telemetry in `CurrentProductRuntimeAdapter`.
5. Added `benchmark/native_evidence.py` to load and SHA-256-verify the 8 native experiment JSONs under `FinResolve/docs/research/adaptive-architecture/model-allocation/`, emitting distinct `NATIVE_PRODUCT_*` rows (`M06B`, `M11`..`M16`) in `module_contributions.csv` without merging them into the 728-task Unified Benchmark denominator.

## Teammate Next Steps

1. Start PostgreSQL 17 (Docker or local) and set `FINRESOLVE_BENCHMARK_PG_ADMIN_URL`.
2. Run `python setup_benchmark.py` and `python run_benchmark.py --preflight`.
3. Configure local git-ignored `configs/live_benchmark.local.json` and `GEMINI_API_KEY` (never commit secrets).
4. Run live pilot and campaign:
   ```bash
   python run_benchmark.py --mode live --split development --limit 5 --authorize-live --confirm-free-tier
   python run_benchmark.py --mode live --split all --authorize-live --confirm-free-tier
   ```
5. Do **not** merge benchmark into `main` until the teammate live campaign and PR review are complete.
