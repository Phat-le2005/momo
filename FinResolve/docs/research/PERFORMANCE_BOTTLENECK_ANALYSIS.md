# Performance & Capability Bottleneck Analysis (Prompt 17.0)

Ranked by measured impact on `BASELINE_CURRENT` (`bc40d7e`) and code audit evidence:

## 1. Ranked Bottlenecks

| Rank | Bottleneck | Measured / Audited Evidence | Impact | Target Prompt |
|---:|---|---|---|---|
| **1** | **Taskforce roles are deterministic, non-autonomous workers** | `existing_taskforce` scored `0.5833` diagnosis accuracy and `0.0000` verified recovery (`can_propose_actions=False`), using `360` hardcoded tool calls (`5.0/run`) vs `222` (`3.08/run`) in single-agent deterministic. | Cannot investigate novel/open-world cases or propose recovery actions. | **17.1 – 17.6** |
| **2** | **Sequential 1-tool-per-step LLM planning** | `BoundedAgentRuntime` on `main` executes 1 `READ_TOOL` per `generate_plan` round (4–8 LLM round-trips/case). Parallel Tool Calling (`70bef38` / `78be43c`) is still pending integration. | High end-to-end LLM latency and redundant planner round-trips. | **B1.1 integration** |
| **3** | **Context bloat on every planner step** | `ContextBuilder.build_llm_messages()` sends all 9 `read_tool_input_schemas()` JSON schemas + duplicated tool step summaries on **every** LLM call. | Inflates input token usage on multi-step investigations. | **17.13** |
| **4** | **Commerce HTTP tool contract mismatches** | `get_payment_record` ignores `provider_ref`, `get_refund_history` ignores `order_id`, `get_inventory` rejects `variant_id`, and `get_order` ignores `customer_phone` in `COMMERCE_HTTP` mode. | Degrades live Commerce investigation accuracy and causes unnecessary fallbacks. | **B1.1 / 17.9** |
| **5** | **Capability gaps & dead-end actions** | `deterministic` recognized only `20%` (`3/15`) of capability-gap runs; `HOLD_ORDER` is proposable/approvable but disabled at execution (`409`); 5 MiniStore read endpoints are unregistered. | Agent proposes unusable `HOLD_ORDER` or stops with `NO_ACTION` instead of structured gap escalation. | **17.9 – 17.12** |
| **6** | **Vietnamese recall & cross-session memory limits** | `policy_rag.py` and `experience_memory.py` use ASCII-only `[a-z0-9_]+` tokenization and scan only the last 100 session-local rows. | Drops Vietnamese diacritics in policy/experience lookup. | **17.7, 17.15** |
| **7** | **SQLite vs PostgreSQL datetime & locking divergence** | `ActionExecutor` fails with `TypeError` on SQLite due to naive vs aware datetimes; `monitoring/worker.py` lacks mid-scan lease renewal. | Prevents local SQLite end-to-end recovery execution; requires PostgreSQL 17 for full acceptance. | **17.17** |
