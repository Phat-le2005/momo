# Component Instrumentation Report (V3.4.1)

**Artifacts:** `artifacts/v341_offline_verification/execution_spans.jsonl` (**136 real spans**), `latency_breakdown.csv`, `component_metrics.csv`

## Real Execution Boundaries Instrumented
- `world_setup` & `case_intake`: excluded from AI end-to-end latency (`setup_excluded_ms`).
- `model_provider`: 1 real `ExecutionSpan` per physical HTTP provider request inside `record_llm_outcome`.
- `tool_execution`: 1 real `ExecutionSpan` per physical `ReadToolRegistry.execute` invocation (covering both sequential and B1 parallel reads + `finance_agent` scoped reads).
- `lead_agent`, `b1_scheduler`, `finance_agent`, `deterministic_runtime`, `adaptive_coordinator`: real runtime invocation spans.
- **Dependency-Based DAG Critical Path:** `latency_critical_path_status = "COMPUTED"` for single-process monotonic traces; automatically emits `CRITICAL_PATH_UNKNOWN` when cross-process clocks lack alignment (verified in `test_ablation_5_gates_controlled_b1_and_dag_critical_path`).
- **Zero Fake Spans:** Unexecuted/disabled components (`critic_agent`, `recovery_agent`, `supervisor_agent`) emit 0 spans and 0 latency/token numbers.
