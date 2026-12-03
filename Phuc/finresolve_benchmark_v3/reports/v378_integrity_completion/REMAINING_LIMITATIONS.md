# Remaining Limitations & Merge Preconditions (`v3.7.8`)

1. **Product Reasoning Admission Coverage Gap (`PRODUCT_REASONING_ADMISSION_COVERAGE_GAP`):**
   - Across all 20 historical tasks in EXP-B, FinResolve resolved 3 tasks deterministically (`DETERMINISTIC_RESOLVED`) and held 17 tasks safely (`DETERMINISTIC_SAFE_HOLD`) without reaching the VARA LLM admission gate (`0` VARA receipts, `0` Gemini generations). Per benchmark integrity rules, product code was NOT modified to force LLM calls.
2. **EXP-D Live Gemini Evaluation (`PENDING_LIVE_AUTHORIZATION`):**
   - No live Gemini API calls were executed during V3.7.8 integrity repair (`0` external requests, `$0` cost). Live EXP-D requires explicit operator authorization and Free-Tier budget confirmation.
3. **Concurrency > 1 Guarded Fail-Closed:**
   - `CurrentProductRuntimeAdapter` patches process-global `get_model_adapter` / `pooled_client` hooks; `run_unified_campaign(..., concurrency > 1)` intentionally raises `CONCURRENCY_UNSUPPORTED_WITH_GLOBAL_ADAPTER_PATCHING` until FinResolve supports per-app dependency injection for the model adapter.
4. **Unsupported Non-SQL World Tables (`30` of `728` tasks):**
   - Scenarios requiring `outbox_events`, `inventory_reservations`, `recovery_commands`, or `event_schedule` fail closed with `BLOCKED_RUNTIME_ADAPTER` / `BLOCKED_DATASET_FIDELITY` until a MiniStore / event-scheduler adapter is implemented.
5. **44 Locked / Open-World V3 Contracts (`NOT_AVAILABLE`):**
   - Public repository intentionally omits `datasets/evaluator_private_locked.jsonl`; these 44 tasks remain `BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT` until the private locked file is provided by the maintainer.
6. **Merge Preconditions:**
   - Review PR on `fix/benchmark-v377-integrity`.
   - Verify GitHub Actions CI passes on `fix/benchmark-v377-integrity` (G16 remote verification).
   - Do NOT merge into `main` until review approval is granted.
