# Physical Request Accounting & Budget Enforcement Report (V3.4.1)

**Modules:** `benchmark/runtime_adapter/budget_guard.py`, `benchmark/profiling/cost_ledger.py`  
**Artifacts:** `artifacts/v341_offline_verification/physical_model_attempts.jsonl`, `budget_admissions.jsonl`, `budget_settlements.jsonl`, `cost_breakdown.csv`

## 1. Per-Request Budget Admission Lifecycle
Every physical HTTP request inside `ProductRuntimeAdapter._run_single_agent_llm` executes:
1. `before_llm_call` -> `LiveBudgetGuard.admit_and_reserve()` under `threading.Lock`: checks `max_model_calls`, `per_task_max_calls`, `max_concurrent_requests`, `max_rpm`, `max_cost_usd`, `per_task_max_cost_usd`, `max_input_tokens`, `max_total_tokens`, and `retry_cap` BEFORE dispatch.
2. `record_llm_outcome` -> `LiveBudgetGuard.settle()` + emits ONE `PhysicalModelAttempt` (`request_count == 1`).
3. On `TIMEOUT` / `UNKNOWN` / `NETWORK_ERROR`, retains `unresolved_reservation_usd` (never refunded as free).
4. Live provider runs require `approved_by_operator=True` loaded via `LiveBudgetGuard.from_approved_budget_file()`.

## 2. Independent Receipt Reconciliation
`CostLedger.reconcile_against_receipts()` cross-checks physical attempt IDs and costs against independent provider/gateway receipts, reporting `missing_in_ledger`, `missing_in_receipts`, and `cost_delta_usd`.
