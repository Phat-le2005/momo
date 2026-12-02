# Prompt 22.0 — Phase 1 Agentic Root Cause Audit

| # | Finding | Root Cause Class | Exact File / Line Evidence |
|---|---|---|---|
| 1 | `DEFAULT_OBJECTIVES` registered 0 `residual_question` | Architecture | `adaptive_objectives.py:410-458` — none of `PAYMENT_SYNC`, `PAYMENT_DELIVERY`, `REFUND_REVIEW` declared `residual_question` |
| 2 | `ObjectiveRegistry` forbade combining `recovery_skill` + `residual_question` | Architecture | `adaptive_objectives.py:97-100` raised `RESIDUAL_OBJECTIVE_REQUIRES_READ_ONLY_EVALUATOR` |
| 3 | VARA admission depended strictly on pre-registered `residual_question` | Architecture | `reasoning_admission.py:285-341` skipped `ResolutionMode.REASON` whenever `objective.residual_question is None` |
| 4 | `REVIEW_REQUIRED` terminated investigation before exploring remaining read tools | Architecture | `reasoning_admission.py:342-345` returned `REVIEW` even when `get_refund_history` / `get_order_events` were unexplored |
| 5 | Benchmark Mode A pre-supplied `objective` & `error_code` hints | Benchmark | `current_product_adapter.py:988-1008` seeded `Case.type` from `record.objective` and `error_code` |
| 6 | CARO Complaint Reasoning only chose between 2 fixed facets (`FULFILLMENT` vs `PAYMENT`) | Capability | `caro_complaint_reasoning.py` closed 2-facet choice |
| 7 | Adaptive Refund uses deterministic ledger/policy rules | Architecture (Intentional Safety) | `adaptive_obligations.py` + `PolicyEngine` + `RiskEngine` — kept deterministic for financial correctness |
| 8 | Other LLM paths (`BoundedAgentRuntime`, `ModelAgentPlannerAdapter`, `reason_once`) ARE real LLM paths | Verification | `runtime.py:309`, `agents/runtime.py:134-326` — system is hybrid deterministic-first + LLM, NOT purely rule-based |
