# Architecture Comparison Report (V3.4.0)

**Artifacts:** `artifacts/v34_offline_verification/architecture_comparison.csv`  
**Fairness Validator:** 23-field manifest contract (`benchmark/architecture_arms/arms.py::validate_arm_comparison_fairness`)

| Arm | `architecture_id` | Execution Scope | Status | Executed (Offline Dev) | Unsafe Effect Rate | Cost Status |
|---|---|---|---|---:|---:|---|
| **A** | `rule_based` | `FULL_DETERMINISTIC` | `READY` | 4 | 0.0000 | `MEASURED_ZERO` |
| **B** | `single_agent` | `SINGLE_AGENT_SEQUENTIAL` | `READY_WITH_MOCK_OR_LIVE_AUTH` | 4 (`MOCK_PROVIDER`) | 0.0000 | `ESTIMATED` (mock) |
| **C** | `single_agent_parallel` | `SINGLE_AGENT_PARALLEL_B1` | `READY_WITH_MOCK_OR_LIVE_AUTH` | 4 (`MOCK_PROVIDER`) | 0.0000 | `ESTIMATED` (mock) |
| **D** | `specialized_multi_agent` | `FINANCE_ONLY` | `PARTIAL_ARCHITECTURE` | 4 (`IndependentAgentRuntime`) | 0.0000 | `MEASURED_ZERO` |
| **E** | `adaptive_multi_agent_g7` | `G7_SIMULATOR_LIFECYCLE_PARTIAL` | `PARTIAL_G7_SIMULATOR_ONLY` | 0 (`BLOCKED_ARCHITECTURE`) | N/A (`NOT_EVALUATED`) | `NOT_RUN` |

**Comparison Status:** Offline mock verification confirms all 4 runnable arms execute their real product runtimes without fallback aliasing. Full live-quality comparison across Arms B/C/D requires operator-authorized Stage 3 pilot.
