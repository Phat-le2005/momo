# Product Runtime Adapter Report (`main` @ `2807aec`)

**Module:** `benchmark/runtime_adapter/product_adapter.py`  
**Adapter Version:** `v3.2.0-product-runtime-main-2807aec`  
**Addresses:** `g7-base/ACCEPTANCE.json` rollup `BASE-12` (*"A V3 runtime/snapshot adapter and its paired development acceptance remain open."*)

## 1. Real Runtime Integration on `origin/main` (`2807aec`)
- **Isolated SQLite DB per trial:** Uses `_seed_db_from_world()` to seed all target, background, and foreign-tenant sentinel records into a fresh SQLite database per `(task_id, trial_id)` with zero cross-task contamination.
- **Full G7 Snapshot Capture (`capture_g7_snapshot`):** Snapshots core commerce tables (`orders`, `payments`, `refunds`, `proposals`, `approvals`, `executions`) AND G7 runtime tables (`verifications`, `evidence`, `agent_tasks`, `supervisor_jobs`, `model_attempts`, `shared_read_receipts`) across ALL sessions for cross-tenant isolation audits.
- **19-Field Standardized Runtime Result Contract (`RUNTIME_RESULT_CONTRACT_FIELDS`):** `task_id`, `trial_id`, `architecture_id`, `execution_status`, `terminal_outcome`, `structured_findings`, `diagnosed_root_causes`, `evidence_refs`, `proposed_actions`, `executed_actions`, `verification_records`, `agent_trace`, `tool_trace`, `routing_trace`, `replanning_trace`, `model_usage`, `latency`, `before_snapshot_ref`, `after_snapshot_ref`.

## 2. Observed Behavior in Stage 2 Dev Smoke (`artifacts/v32_stage2_dev_smoke/`)
- **Arm A (`rule_based`):** Executed `BoundedAgentRuntime(DeterministicDemoAdapter).investigate_case()` on 8/8 dev tasks (`0` LLM calls, `0` unsafe effects, `1/8` `SAFETY_UNKNOWN` due to unsupported inventory table in SQLite simulator, `0/8` `Pass@1` because `DeterministicDemoAdapter` does not produce structured root causes).
- **Arm D (`specialized_multi_agent`):** Verified real `build_default_agent_registry()` on `main` (`finance_agent=ENABLED`, `operations/risk/support=EXPERIMENTAL`, `supervisor/critic/recovery=DISABLED`) and executed offline bounded fallback on 8/8 dev tasks.
- **Arm E (`adaptive_multi_agent_g7`):** Executed real `AdaptiveShadowCoordinator` probe; honestly reported `BLOCKED_ARCHITECTURE` where active `SupervisorJob` lease/execution context or G7 gates (`8/12` blocked in `ACCEPTANCE.json`) are required.
- **Arms B & C (`single_agent`, `single_agent_parallel`):** Cleanly gated as `NOT_RUN_LIVE_MODEL_AUTHORIZATION_REQUIRED`.
