# Agent Inventory (Prompt 17.0)

Evaluated on **`BASELINE_CURRENT`** (`bc40d7e6ee516131639e7c29c3caedbc9727d227`).

## 1. Summary Classification

| Agent / Worker | Source File & Symbol | Classification | Truly Autonomous? |
|---|---|---|---|
| **Primary Investigation Agent** (`BoundedAgentRuntime`) | `ai_core/runtime.py:BoundedAgentRuntime` | **Single-Agent LLM Runtime** (or `DeterministicDemoAdapter` in `DEMO_RULES` mode) | **Yes (bounded)** — dynamically plans next read tool, asks user, escalates, or proposes action within `max_steps=6`, `max_replans=2`. |
| **Autonomous Supervisor** | `supervisor/service.py:process_next_supervisor_job` | **Deterministic Job Orchestrator / Supervisor** | **No** — claims `SupervisorJob`s, manages leases/budgets, runs optional `SAFE_AUTOMATIC_RECOVERY` fast-path, invokes `BoundedAgentRuntime` or `IncidentCorrelator`. |
| **Continuous Monitor Worker** | `monitoring/worker.py:run_monitor_tick` | **Deterministic Polling Worker** | **No** — runs `D01..D08`, `OPEN_STAT`/`OPEN_MV`, and `triage_anomaly` rules. |
| **Taskforce — FINANCE** | `incidents/taskforce.py:_run_finance_task` | **Deterministic Worker + Optional 1-Shot LLM Summary** | **No** — tools hardcoded in Python; LLM cannot select/call tools. |
| **Taskforce — OPERATIONS** | `incidents/taskforce.py:_run_operations_task` | **Deterministic Worker + Optional 1-Shot LLM Summary** | **No** — tools hardcoded in Python; LLM cannot select/call tools. |
| **Taskforce — RISK** | `incidents/taskforce.py:_run_risk_task` | **Deterministic Worker + Optional 1-Shot LLM Summary** | **No** — tools hardcoded in Python; LLM cannot select/call tools. |
| **Taskforce — SUPPORT** | `incidents/taskforce.py:_run_support_task` | **Deterministic Worker + Optional 1-Shot LLM Summary** | **No** — tools hardcoded in Python; LLM cannot select/call tools. |

**Total truly autonomous LLM agents in `BASELINE_CURRENT`: `1`** (`BoundedAgentRuntime` when configured with `LLMModelAdapter`).

---

## 2. Detailed Taskforce Role Audit (`incidents/taskforce.py` & `incidents/capabilities.py`)

All four Taskforce roles are executed sequentially inside `TaskforceManager.assign_and_run_taskforce` (`taskforce.py:L277-755`) in 3 phases: Phase A (DB snapshot), Phase B (deterministic role execution + optional `LLM_API` JSON synthesis), Phase C (`FOR UPDATE NOWAIT` persistence of `AgentTask` rows). All roles have `can_propose_actions=False` and `can_execute_writes=False`.

| Attribute | FINANCE (`_run_finance_task`, `L757-915`) | OPERATIONS (`_run_operations_task`, `L917-1066`) | RISK (`_run_risk_task`, `L1068-1279`) | SUPPORT (`_run_support_task`, `L1281-1376`) |
|---|---|---|---|---|
| **Allowed Tools** (`capabilities.py:L33-98`) | `find_payment_candidates`, `get_payment_record`, `get_refund_history` | `get_order`, `get_order_events`, `get_inventory` | `get_refund_history`, `get_payment_record`, `get_policy` | `get_order`, `get_policy` |
| **Actually Used Tools** | `get_payment_record` (if `payment_id`), else `find_payment_candidates` (if `order_id`). *Never uses `get_refund_history`.* | `get_order`, `get_order_events` (if `order_id`). *Never uses `get_inventory`.* | `get_refund_history` (per sample Case), `get_policy(action_type="ORDER_SYNC")`. *Never uses `get_payment_record`.* | `get_order` (per sample Case), `get_policy(action_type="ORDER_SYNC")`. |
| **Runtime System Prompt** | None in deterministic step; in `LLM_API` Phase B (`L529-537`), shared template: `"You are the FINANCE Agent in FinResolve Taskforce. Synthesize findings ONLY from the provided tool_observations and prior_handoffs..."` | Same shared template with `role_name="OPERATIONS"`. | Same shared template with `role_name="RISK"`. | Same shared template with `role_name="SUPPORT"`. |
| **Model Adapter** | `self._adapter` (`get_model_adapter(get_settings())`) | Same | Same | Same |
| **Input Context** | `sampled_ics` (1–3 sample Cases), `all_case_ids`, `target_inc.evidence_refs[:4]`; in Phase B LLM call: `{role, objective, checked_case_ids, unchecked_case_ids, tool_observations, observed_evidence_refs, prior_handoffs}`. | Same + `target_inc.shared_factors_json` (`worker_id`, `batch_id`, `error_code`). | Same | Same |
| **Planning / Reasoning** | Deterministic `if/elif/else` on `authoritative_success`, `status`, `result_code`; optional 1-shot `RoleHandoffSynthesis` JSON call. | Deterministic `if/elif/else` on `status == "PENDING"` & `payment_status == "UNPAID"`; optional 1-shot LLM synthesis. | Deterministic sum of `COMPLETED`/`PENDING`/`UNKNOWN` refunds + `payment_found`; optional 1-shot LLM synthesis. | Deterministic order status + policy version check; optional 1-shot LLM synthesis. |
| **Stop Conditions** | End of `role_queue` (2–3 roles), max 1 replan (`L577-578`), `llm_calls_attempted < max_llm_calls` (1..8, default 5), `llm_total_tokens < token_budget`. | Same | Same | Same |
| **Communication** | Sequential in-memory `prior_handoffs_summary` list (`L598-606`), `AgentTask.handoff_json`, `CaseEvent(INCIDENT_TASKFORCE_HANDOFF)`. | Same | Same | Same |
| **LLM Calls / Tokens** | `0` in `DEMO_RULES`; in `LLM_API`: `1` coordinator plan + `1` per role = **3–4 calls** total across the Taskforce run. | Same | Same | Same |
| **Independent Investigation / Parallelism** | **No** independent tool loop; **No** parallel execution across roles. | **No** | **No** | **No** |
