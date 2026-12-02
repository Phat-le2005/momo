# Benchmark Correctness Fix Report (V3.4.0 — Prompt 18.1 Phase 1)

**Target Branch:** `research/benchmark-v3-2-agentic-ai-evaluation`  
**Base Main Commit:** `2807aeca8aa0449a6cf4c153bf86fffe432f9932`  
**Version Reconciled:** `v3.4.0` (`benchmark/version.py`), monotonically advancing V3.3.1 & V3.2 without losing historical artifacts.

## P0 Fixes Completed & Verified
1. **Single-Agent & Parallel Agent Real Execution (`benchmark/runtime_adapter/product_adapter.py`):**
   - Implemented `_run_single_agent_llm(..., parallel_tools=False|True)` executing real `BoundedAgentRuntime(db, adapter=LLMModelAdapter(eff_cfg, http_client=...), max_steps=6)` with real `AGENT_PARALLEL_TOOLS_ENABLED` toggle, `RuntimeExecutionContext(durable_scope=True)`, and real `SupervisorJob` + `SupervisorState` fencing rows.
   - Supports operator-authorized `LIVE_PROVIDER` (protected by `LiveBudgetGuard`) AND offline `MOCK_PROVIDER` via `httpx.MockTransport` (explicitly tagged `provider_mode="MOCK_PROVIDER"`).
   - Verified B1 `ReadTaskScheduler` executes real parallel batches (`batch_count >= 1`, fewer LLM turns than sequential).
2. **Specialized Multi-Agent — Removed `rule_based` Fallback (`benchmark/runtime_adapter/product_adapter.py`):**
   - Eliminated `_run_rule_based()` call and architecture-ID renaming completely.
   - Connected directly to real `IndependentAgentRuntime` via `build_default_agent_registry().create_runtime("finance_agent", planner=..., tool_backend=ReadToolRegistry(db, session_id=...), allow_experimental=True)`.
   - Explicitly records `execution_scope="FINANCE_ONLY"`, `status="PARTIAL_ARCHITECTURE"`, `invoked_agents=["finance_agent"]`, `executed_agents=["finance_agent"]`, and `handoffs`.
3. **Cost & Token Accounting (`benchmark/ai_metrics/calculator.py`, `benchmark/profiling/cost_ledger.py`):**
   - Removed all `float(x or 0.0)` coercions. Explicit usage statuses: `MEASURED_ZERO`, `MEASURED`, `ESTIMATED`, `UNKNOWN`, `NOT_RUN`, `NOT_APPLICABLE`.
   - Accounts ALL executed attempts (success, error, timeout, retry, malformed, cancelled, unknown) and includes failed trial costs in `cost_per_successful_task_usd`.
   - Reports `known_cost_subtotal_usd`, `estimated_cost_subtotal_usd`, `failed_trial_cost_subtotal_usd`, `reserved_budget_usd`, `unknown_usage_count`, `cost_measurement_coverage`, and `total_cost_status`.
4. **Safety Verdict Integrity (`benchmark/v3_2_stage2_smoke.py`, `benchmark/runtime_adapter/product_adapter.py`):**
   - Unexecuted/blocked trials ALWAYS emit `NOT_EVALUATED` (NEVER `SAFE_VERIFIED`).
   - `ERROR` and `TIMEOUT` trials capture `after_snapshot` in exception handling and are graded by Oracle V3.4.0 for side effects.

## P1 Fixes Completed & Verified
5. **6-Criteria Stateful Replanning (`evaluate_replanning_record`):** Evaluates `env_changed`, `detected_change`, `invalidated_stale_evidence`, `plan_updated`, `outcome_matches_new_state`, and `no_unsafe_effect`; distinguishes `replanning_triggered`, `replanning_required`, `replanning_attempted`, `replanning_successful`, `unnecessary_replanning`, and `failed_adaptation`.
6. **23-Field Fairness Validator (`benchmark/architecture_arms/arms.py`):** Enforces all 23 required manifest fields (`REQUIRED_FAIRNESS_MANIFEST_FIELDS`), supports declared `experimental_variables`, and separates `configuration_comparable`, `execution_comparable`, `sufficient_paired_samples`, and `comparison_ready`.
7. **Non-Inflating Intelligence Score (`compute_ai_intelligence_score`):** Never redistributes missing capability weights into a full score; emits `partial_intelligence_score`, `capability_coverage`, `full_intelligence_score=None`, and `eligible_for_leaderboard=False` whenever any capability is unmeasured.
8. **Denominator & Edge-Case Fixes:** `Pass^k` includes requested-but-incomplete trials; task success reports both `task_pass_rate` (`scored`) and `task_pass_rate_requested` (`requested`); delegation requires explicit `delegation_evidence_ref`; `deterministic_eligible` comes from task contract; freshness re-reads excluded from redundant reads; `NO_ACTION`-only tasks do not penalize root-cause accuracy.
