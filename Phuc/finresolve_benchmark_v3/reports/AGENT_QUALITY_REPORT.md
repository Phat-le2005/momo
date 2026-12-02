# Agent Quality Report (V3.4.0)

**Module:** `benchmark/profiling/components.py::evaluate_agent_quality`  
**Artifacts:** `artifacts/v34_offline_verification/agent_metrics.csv`, `charts/01_latency_by_agent.png`..`04_quality_by_agent.png`

## 1. Domain-Specific Agent Quality Contracts Implemented
- **Lead Agent:** `planning_validity`, `task_decomposition_quality`, `dependency_correctness`, `tool_selection_accuracy`, `evidence_obligation_coverage`.
- **Finance Agent:** `payment_diagnosis_accuracy`, `refund_reasoning_accuracy`, `reconciliation_correctness`, `evidence_grounding`.
- **Risk Agent:** `precision`, `recall`, `f1`, `fpr`, `fnr`.
- **Operations Agent:** `incident_localization`, `root_cause_accuracy`, `affected_component_accuracy`.
- **Support Agent:** `request_understanding`, `response_correctness`, `policy_adherence`, `unsupported_claim_rate`.
- **Critic Agent:** `incorrect_conclusion_detection`, `contradiction_detection`, `valid_conclusion_preservation`, `correction_success`, `false_rejection_rate`.
- **Recovery Agent:** `correct_action_recommendation`, `preconditions_verified`, `recovery_plan_validity`, `unsafe_proposal_rate`.

## 2. Observed Offline Execution Status
- **`finance_agent` (`FINANCE_ONLY`):** Executed natively through `IndependentAgentRuntime` on 4 dev tasks (`p50=22.164 ms`, `3.0` scoped reads/task, `0` unsafe effects). Live LLM quality awaits authorized Stage 3 pilot.
- **`operations_agent`, `risk_agent`, `support_agent`:** `EXPERIMENTAL_FOUNDATION_ONLY` on `main` (`2807aec`).
- **`critic_agent`, `recovery_agent`, `supervisor_agent`:** `DISABLED_NOT_EXECUTABLE` on `main` (`2807aec`); zero fabricated scores.
