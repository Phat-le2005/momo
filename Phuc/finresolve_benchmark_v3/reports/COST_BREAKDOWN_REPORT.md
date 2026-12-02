# Cost Breakdown Report (V3.4.0)

**Module:** `benchmark/profiling/cost_ledger.py::CostLedger`  
**Artifacts:** `artifacts/v34_offline_verification/cost_breakdown.csv`, `model_attempts.jsonl`, `run_manifest.json`

## 1. Accounting Invariants Enforced
- Deduplicates by physical `attempt_id` (zero double-counting).
- Accounts ALL attempts (OK, ERROR, TIMEOUT, RETRY, MALFORMED, CANCELLED, UNKNOWN) and includes failed trial cost in `cost_per_successful_task_usd`.
- Separates `shared_cost_usd` (`SEPARATED_NOT_DOUBLE_BILLED`) so shared calls are NEVER billed 100% to every consuming agent.
- Preserves `UNKNOWN` usage without coercing missing values to `0.0`.
- Distinguishes pricebook estimates (`ESTIMATED`, `pricebook_version="gemini-ref-2026-12-01"`) from actual provider billing invoices.

## 2. Offline Verification Ledger Reconciliation (`MOCK_PROVIDER` Wire)
- `reconciled`: **`True`** (`delta_usd = 0.0`)
- `total_physical_usd`: `0.00456` (estimated from mock-wire token counts across `single_agent` & `single_agent_parallel`; **\$0.00 actual paid API spend**)
- `exclusive_agents_plus_shared_usd`: `0.00456`
- Live Gemini provider cost breakdown: **`NOT_RUN_LIVE_MODEL_AUTHORIZATION_REQUIRED`**.
