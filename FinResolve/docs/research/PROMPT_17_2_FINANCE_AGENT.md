# PROMPT 17.2 — SPECIALIZED FINANCE AGENT

- **Branch:** `research/prompt17-2-finance-agent`
- **Base Commit:** `15d40eeed8bfce0b772eb770b7187fcf0c2d083b`
- **Activation State:** `EXPERIMENTAL` (feature flag `Settings.enable_independent_agent_runtime = False` by default; zero impact on existing production Taskforce or Single-Agent flows)

---

## 1. Architecture Overview

The Specialized Finance Agent reuses the hardened `IndependentAgentRuntime` from Prompt 17.1/17.2 Phase A without duplicating `ModelAdapter`, `ReadToolRegistry`, `BudgetNode`, `DeadlineController`, or `PolicyEngine`.

```mermaid
flowchart TD
    Reg["AgentRegistry.register_finance_agent()"] --> Def["Finance AgentDefinition (v2.0.0-specialized, READ_ONLY, 7 tools)"]
    Def --> RT["Shared IndependentAgentRuntime"]
    Prompt["prompts/finance_agent.md"] --> Ctx["FinanceContextBuilder (reconciliation + info-gain hints)"]
    State["AgentRunState (isolated + ScopeContract + fencing)"] --> Ctx
    Ctx --> Planner["ModelAgentPlannerAdapter (unified retry + PricingRegistry + clamped HTTP timeout)"]
    Planner --> RT
    RT --> Tools["ScopedAgentToolExecutor (7 Finance read tools + TTL cache + execute_batch)"]
    RT --> Val["FinanceEvidenceValidator (deterministic reconciliation verification)"]
    RT --> Res["FinanceInvestigationResult + Structured Handoffs (Ops/Risk/Support/Recovery)"]
```

## 2. Finance Agent Modules (`app/ai_core/agents/finance/`)

| Module | Role |
|---|---|
| `prompts/finance_agent.md` | Versioned (`2.0.0-specialized`) Finance-only system prompt covering Identity, Objective, Strategy, Financial Rules, Safety, Efficiency, and Output contract. |
| `finance/schemas.py` | `FinancialDiagnosisType` (16 structured categories including open `OTHER_FINANCIAL_ANOMALY`), `FinancialDiagnosis`, `FinancialReconciliationSummary` (integer minor units, `None` when unknown), `VerifiedFinancialFact`, and `FinanceInvestigationResult(AgentInvestigationResult)`. |
| `finance/evidence.py` | Extracts typed `ExtractedOrderFact`, `ExtractedPaymentFact`, `ExtractedRefundFact`, and `policy_refs` from `AuthoritativeObservation` while ignoring `TOOL_ERROR`/`TIMEOUT` and deduplicating refunds by `refund_id`. |
| `finance/reconciliation.py` | Pure-Python deterministic Financial Reconciliation Engine using integer minor units (zero floats, zero LLM calls): checks payment-order linkage, merchant/currency/amount consistency, deduplicated refund totals, pending/unknown exposure, `remaining_refundable_amount_minor` (`None` when `UNKNOWN` exists), and `AMBIGUOUS_PAYMENT`. |
| `finance/validators.py` | `FinanceEvidenceValidator` implementing `DomainEvidenceValidator`: blocks unsupported sync claims, unconfirmed payment claims, unsafe refund conclusions under `REFUND_UNKNOWN_OUTCOME` or zero remaining balance, and premature `COMPLETE` on ambiguous candidates. |
| `finance/context.py` | `FinanceContextBuilder`: injects deterministic reconciliation snapshot, `information_gain_hints`, preserved financial fields, and only Finance's 7 read-tool schemas. |
| `finance/agent.py` | `build_finance_agent_definition()` (provisional budget: `max_steps=6`, `max_replans=2`, `max_llm_requests=8`, `max_tool_calls=12`, `max_wall_time_seconds=45.0`, `max_cost_usd=0.06`), `build_finance_result()`, structured handoff synthesis (Operations, Risk, Support, Recovery), and `register_finance_agent()`. |

## 3. Authorized Finance Read Tools (Strict Read-Only)

`get_order`, `get_payment_record`, `find_payment_candidates`, `get_refund_history`, `get_order_events`, `get_policy`, `get_incident_experience`.
Out-of-scope tools (e.g., `get_inventory`, `get_operational_telemetry`, or any write tool) are excluded from `FinanceContextBuilder.scoped_tool_schemas` and rejected with structured `DENIED` by `ScopedAgentToolExecutor`.

## 4. Parallel Tool Calling Compatibility & Handoffs

- **Parallel Compatibility:** `FinanceContextBuilder` guides the planner to batch independent read tools (`get_order` + `get_payment_record` + `get_refund_history`) via `PARALLEL_READ_TOOLS` -> `ScopedAgentToolExecutor.execute_batch()`. Currently executes sequentially on this branch until B1 (`research/b1-parallel-tool-calling`) is merged into `main`.
- **Structured Handoffs (Read-Only Requests Only):**
  - `PAYMENT_SYNC_MISMATCH` -> `operations_agent` + `recovery_agent`
  - `DUPLICATE_PAYMENT_SUSPECTED` / `PAYMENT_AMOUNT_MISMATCH` / `PAYMENT_ORDER_LINK_MISMATCH` / `REFUND_UNKNOWN_OUTCOME` -> `risk_agent`
  - `AMBIGUOUS_PAYMENT` / `INSUFFICIENT_FINANCIAL_EVIDENCE` -> `support_agent`
  - `LATE_PAYMENT_AFTER_CANCELLATION` -> `recovery_agent`

## 5. Interfaces Prepared for Prompt 17.3 (Operations Agent)

Operations Agent can follow the exact same extension pattern without touching `IndependentAgentRuntime`:
1. Implement `app/ai_core/agents/operations/` (`schemas.py`, `context.py`, `validators.py`, `agent.py`).
2. Extend `AgentInvestigationResult` -> `OperationsInvestigationResult` and register via `AgentRegistry.register_output_schema()`.
3. Register `context_builder_factory`, `evidence_validator` (`DomainEvidenceValidator`), and `result_builder` via `AgentRegistry.register_domain_hooks("operations_agent", ...)`.
4. Consume `AgentHandoffRequest` emitted by `finance_agent` (`target_agent_id="operations_agent"`).
