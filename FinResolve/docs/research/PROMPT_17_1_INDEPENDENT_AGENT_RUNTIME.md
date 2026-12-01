# PROMPT 17.1 — INDEPENDENT AGENT RUNTIME ARCHITECTURE

- **Branch:** `research/prompt17-1-independent-agent-runtime`
- **Base Commit:** `119151cd83d7281a03da11b801e9cbc563d35a77` (Prompt 17.0.1 verified baseline)
- **Feature Flag:** `Settings.enable_independent_agent_runtime` (`False` by default — full backward compatibility)
- **Scope:** Shared Independent Agent Runtime foundation only. Specialized domain agents (Finance 17.2, Operations 17.3, Risk 17.4, Support 17.5, Adaptive Supervisor 17.6) remain `EXPERIMENTAL` / `DISABLED` and are **not** activated on production traffic.

---

## 1. Architecture Before vs After

### Before (Prompt 05–17.0.1)
- `TaskforceManager` (`app/incidents/taskforce.py`) orchestrated Finance, Operations, Risk, and Support deterministically in Python, calling fixed read tools and using LLM mainly for role synthesis (`DETERMINISTIC_TASKFORCE_RULES`).
- Roles shared common prompt templates and depended on `TaskforceManager` for context and execution flow.
- Single-agent investigations ran through `BoundedAgentRuntime` (`app/ai_core/runtime.py`) with one global prompt and all 9 read tools exposed simultaneously.

### After (Prompt 17.1 Foundation)
- A single shared `IndependentAgentRuntime` library executes any registered specialized agent with:
  - Immutable, validated `AgentDefinition` (`frozen=True`, `can_execute_writes=False`).
  - Independent versioned system prompt files (`app/ai_core/agents/prompts/*.md`) loaded & cached via `SystemPromptLoader`.
  - Isolated per-run working memory (`AgentRunState`) with fencing/lease checks.
  - Role-specific `RoleContextBuilder` exposing **only** `allowed_read_tools` schemas and isolating `<UNTRUSTED_CUSTOMER_DATA>`.
  - Backend-enforced `ScopedAgentToolExecutor` with canonical argument duplicate suppression and parallel-compatible batch boundary.
  - Hierarchical thread-safe atomic budget (`SessionBudget -> IncidentBudget -> AgentBudget -> Provider Invocation`) and monotonic `DeadlineController`.
  - Structured `AgentInvestigationResult` & minimal `AgentHandoffRequest` (no conversation history leakage).

```mermaid
flowchart TD
    Reg["AgentRegistry (7 foundational defs, experimental/disabled)"] --> Def["AgentDefinition (frozen, read-only)"]
    Reg --> Prompt["SystemPromptLoader (cached, version-checked *.md)"]
    Reg --> State["AgentRunState (isolated working memory + fencing)"]
    Budget["Hierarchical BudgetNode (Session -> Incident -> Agent)"] --> RT["IndependentAgentRuntime"]
    DL["DeadlineController (monotonic perf_counter_ns + cancel)"] --> RT
    Def --> RT
    Prompt --> Ctx["RoleContextBuilder (scoped tool schemas + untrusted boundary)"]
    State --> Ctx
    Ctx --> Planner["AgentPlannerAdapter / ModelAgentPlannerAdapter (clamped timeout + bounded backoff)"]
    Planner --> RT
    RT --> Scoped["ScopedAgentToolExecutor (permission + schema + canonical cache)"]
    Scoped --> ReadReg["Existing ReadToolRegistry (session-scoped)"]
    RT --> Result["AgentInvestigationResult + AgentHandoffRequest"]
```

---

## 2. Reused Existing Modules (Zero Duplication)

- `app/ai_core/schemas.py`: `ALLOWED_READ_TOOLS`, `FORBIDDEN_PRIVILEGE_KEYS`.
- `app/ai_core/model_adapter.py`: `ModelAdapter` protocol & `StructuredJsonInvocationResult`.
- `app/ai_core/telemetry.py`: `BudgetExhaustedError`, `JobCancelledError`, `JobSupersededError`.
- `app/connectors/read_tools.py`: `ReadToolRegistry` and `ToolResult`.
- `app/connectors/tool_contracts.py`: `read_tool_input_schemas()` and `argument_errors()`.
- `app/core/config.py`: `Settings` (added `enable_independent_agent_runtime: bool = False`).

---

## 3. New Modules (`app/ai_core/agents/`)

| Module | Responsibility |
|---|---|
| `definitions.py` | Immutable `AgentDefinition`, `AgentRole`, `AgentActivationState`, `AgentStopCondition`, and `SystemPromptLoader` (in-memory mtime cache + frontmatter/section validation). |
| `prompts/*.md` | 7 independent versioned foundation prompt files (`finance_agent.md`, `operations_agent.md`, `risk_agent.md`, `support_agent.md`, `supervisor_agent.md`, `critic_agent.md`, `recovery_agent.md`). |
| `schemas.py` | Strict `extra="forbid"` contracts: `AgentStepDecision`, `ToolCallRequest`, `AgentFinding` (`FindingVerificationStatus`), `AgentHypothesis`, `AgentHandoffRequest`, `AgentExecutionMetrics`, `AgentInvestigationResult`. |
| `budget.py` | Thread-safe `BudgetLimits`, `BudgetConsumption`, `BudgetNode` (atomic hierarchical reservation/settlement + conservative reserve for `UNKNOWN`/`PARTIAL` usage), and monotonic `DeadlineController`. |
| `state.py` | Isolated `AgentRunState`, `AuthoritativeObservation`, `ExecutedToolCallRecord`, `UntrustedClaimRecord`, and `assert_fencing()`. |
| `scoped_tools.py` | `ScopedAgentToolExecutor`, `canonicalize_tool_args()`, `InMemoryEvidenceCache` / `EvidenceCacheBackend` protocol, and `execute_batch()` parallel-ready hook. |
| `context.py` | `RoleContextBuilder` injecting only `definition.allowed_read_tools` schemas, preserving critical financial fields, and isolating `<UNTRUSTED_CUSTOMER_DATA>`. |
| `runtime.py` | `IndependentAgentRuntime`, `AgentPlannerAdapter`, `ModelAgentPlannerAdapter` (deadline-clamped timeout, bounded retryable-only backoff, atomic pre-call budget reservation, `in_flight_uncertain_requests` tracking, backend stop-condition verification). |
| `registry.py` | `AgentRegistry` & `build_default_agent_registry()` registering all 7 foundational agents in `EXPERIMENTAL`/`DISABLED` states. |

---

## 4. Permission, Speed, and Cost Controls

1. **Code-Enforced Permissions:** `ScopedAgentToolExecutor` verifies `tool_name in ALLOWED_READ_TOOLS` and `tool_name in definition.allowed_read_tools`, validates schema via `argument_errors()`, and rejects `FORBIDDEN_PRIVILEGE_KEYS` and URLs. Unauthorized calls return structured `DENIED` records without touching the backend so the agent can replan safely.
2. **Backend-Verified Early Stopping:** `IndependentAgentRuntime._verify_completion_contract()` rejects premature `COMPLETE` when `authoritative_observations < min_authoritative_observations`, required tools were not executed, or `SUPPORTED` findings lack valid `evidence_refs`.
3. **Speed & Lightweight Execution:** Schema validation, permission checks, budget checks, duplicate suppression (`canonicalize_tool_args`), and prompt caching execute purely in Python with zero LLM calls.
4. **Hierarchical Atomic Budget & Deadline:** Every provider attempt (including retries and fallbacks) reserves budget atomically across `Agent -> Incident -> Session` before dispatch. `deterministic_planner_rounds` are never counted as `llm_api_requests`. Timeouts increment `in_flight_uncertain_requests` and hold conservative reserves (`estimated_cost_usd = None` instead of `0.0`). TLS verification is never disabled.

---

## 5. Parallel Tool Calling Integration Path (B1 Compatibility)

- `AgentStepActionKind.PARALLEL_READ_TOOLS` and `ScopedAgentToolExecutor.execute_batch()` define the clean batch boundary for independent read tools.
- No duplicate parallel scheduler was built in Prompt 17.1. When `research/b1-parallel-tool-calling` / `research/b1-main-integration` is merged into `main`, `execute_batch()` can delegate directly to B1's dependency-aware parallel read executor while preserving per-call fencing, budget, and deadline checks.

---

## 6. Interfaces Prepared for Prompts 17.2–17.6

- **Finance Agent (17.2), Operations Agent (17.3), Risk Agent (17.4), Support Agent (17.5):** Extend `AgentInvestigationResult` via `AgentRegistry.register_output_schema()`, upgrade domain-specific `prompts/<role>_agent.md` + `prompt_version`, tighten `AgentStopCondition.required_tools_before_complete`, and promote `activation_state` to `ENABLED` once validated.
- **Adaptive Supervisor (17.6):** Uses `AgentRegistry.list_definitions(enabled_only=True)`, `AgentHandoffRequest`, shared `IncidentBudget` (`BudgetNode`), and `DeadlineController` to dynamically dispatch independent specialized agents.
