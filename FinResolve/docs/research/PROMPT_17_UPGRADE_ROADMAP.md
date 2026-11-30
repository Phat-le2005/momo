# Prompt 17 Upgrade Roadmap & Prompt 17.1 Recommendations

## 1. Preserved Upgrade Sequence

| Milestone | Scope | Primary Bottleneck Addressed |
|---|---|---|
| **17.1** | Independent Agent Runtime | Decouple per-agent context, tool allowlists, budgets, and runtime prompts |
| **17.2** | Finance Agent | Autonomous payment/refund/ledger investigation |
| **17.3** | Operations Agent | Autonomous order/inventory/event investigation |
| **17.4** | Risk Agent | Autonomous risk signal & fraud/policy evaluation |
| **17.5** | Support Agent | Customer communication, disambiguation & evidence collection |
| **17.6** | Adaptive Supervisor | Dynamic routing/handoff instead of fixed `select_roles_for_incident` |
| **17.7** | Shared Evidence Graph & Cache | Cross-agent deduplication & provenance-preserving evidence cache |
| **17.8** | Selective Critic Agent | Targeted verification on high-risk/contradictory cases |
| **17.9** | Dynamic Capability Registry | Expose capability inventory + register missing MiniStore read APIs |
| **17.10** | Tool Composition Engine | Safe multi-step read/verify tool composition |
| **17.11** | Autonomous Recovery Agent | Bounded recovery execution with policy & verification gates |
| **17.12** | Adaptive Recovery | Multi-strategy recovery selection & graceful capability-gap escalation |
| **17.13** | Dynamic Context Engineering | Eliminate per-step 9-schema bloat; prune stale/redundant context |
| **17.14** | Adaptive Model Routing & Budget | Route trivial/known cases vs complex open-world cases by cost/latency |
| **17.15** | Verified Skill Library | Cross-session verified procedural memory with Vietnamese support |
| **17.16** | Comprehensive Benchmark | Full PostgreSQL + live Gemini paired evaluation across Groups A–F |
| **17.17** | Final Integration & Regression | End-to-end CI, Docker Compose & UI acceptance |

---

## 2. Audit-Driven Adjustments for Prompt 17.1 (Not Implemented Yet)

1. **Preserve `RuntimeExecutionContext` fencing & `session_budget_context`:** Prompt 17.1's `IndependentAgentRuntime` should accept an optional parent `CancellationToken` / `RuntimeExecutionContext` so every autonomous agent inherits world-epoch and lease fencing automatically.
2. **Avoid duplicating `BoundedAgentRuntime`:** Extract shared LLM invocation, `LlmRequestDescriptor` budget reservation, and `Evidence` persistence helpers from `ai_core/runtime.py` rather than building a parallel copy-pasted loop.
3. **Require distinct per-agent system prompts & tool scopes:** Do not reuse `TaskforceManager`'s shared template (`taskforce.py:L529-537`); give each agent in 17.2–17.5 its own runtime prompt and `ScopedRoleToolExecutor` bound to `DynamicCapabilityRegistry` (17.9).
4. **Integrate B1 Parallel Tool Calling cleanly:** Once `research/b1-main-integration` passes live Gemini & PostgreSQL CI, allow `IndependentAgentRuntime` in 17.1 to opt into `ReadTaskScheduler` + `GlobalReadGovernor`.
