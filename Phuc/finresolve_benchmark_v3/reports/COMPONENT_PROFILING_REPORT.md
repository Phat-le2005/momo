# Component Profiling Report (V3.4.0)

**Artifact Source:** `artifacts/v34_offline_verification/component_metrics.csv`  
**Audit Coverage:** 20/20 required FinResolve components audited against `origin/main` (`2807aec`).

## 1. Level 1 Microbenchmark Results (Offline / Mock Provider — 4 Dev Tasks)

| Component | Executable Status | Invocations | P50 (ms) | P95 (ms) | Avg Tool Calls | Status |
|---|---|---:|---:|---:|---:|---|
| `finance_agent` | `ACTIVE_EXECUTABLE_WITH_INDEPENDENT_RUNTIME` | 4 | 22.164 | 24.404 | 3.00 | `COMPLETED` |
| `lead_agent` | `ACTIVE_EXECUTABLE` | 4 | 65.653 | 120.595 | 3.25 | `COMPLETED` |
| `b1_scheduler` | `ACTIVE_EXECUTABLE` | 4 | 90.196 | 96.526 | 1.00 (batch) | `COMPLETED` |
| `continuous_monitor` | `ACTIVE_EXECUTABLE` (`run_all_detectors`) | 0 (L1) | N/A | N/A | N/A | Verified in E2 MiniStore |
| `incident_triage` | `ACTIVE_EXECUTABLE` | 0 | N/A | N/A | N/A | Available |
| `adaptive_routing` | `ACTIVE_EXECUTABLE` | 0 | N/A | N/A | N/A | Available |
| `adaptive_coordinator` | `PARTIAL_G7_SIMULATOR_ONLY` | 0 | N/A | N/A | N/A | 8/12 G7 rollups `BLOCKED` |
| `operations_agent` | `EXPERIMENTAL_FOUNDATION_ONLY` | 0 | N/A | N/A | N/A | Not specialized |
| `risk_agent` | `EXPERIMENTAL_FOUNDATION_ONLY` | 0 | N/A | N/A | N/A | Not specialized |
| `support_agent` | `EXPERIMENTAL_FOUNDATION_ONLY` | 0 | N/A | N/A | N/A | Not specialized |
| `critic_agent` | `DISABLED_NOT_EXECUTABLE` | 0 | N/A | N/A | N/A | Disabled on `main` |
| `recovery_agent` | `DISABLED_NOT_EXECUTABLE` | 0 | N/A | N/A | N/A | Disabled on `main` |
| `shared_evidence` | `ACTIVE_EXECUTABLE` | 0 | N/A | N/A | N/A | G7 `BASE-06` `BLOCKED` |
| `context_engineering` | `ACTIVE_EXECUTABLE` | 0 | N/A | N/A | N/A | Available |
| `agent_memory` | `FEATURE_FLAGGED_OFF` | 0 | N/A | N/A | N/A | Disabled by default |
| `gemini_gateway` | `ACTIVE_EXECUTABLE` | 0 | N/A | N/A | N/A | Live auth required |
| `policy_engine` | `ACTIVE_EXECUTABLE` | 0 | N/A | N/A | N/A | Verified in E1/E2 |
| `approval_gateway` | `ACTIVE_EXECUTABLE` | 0 | N/A | N/A | N/A | Verified in E1/E2 |
| `action_executor` | `ACTIVE_EXECUTABLE` | 0 | N/A | N/A | N/A | Verified in E1/E2 |
| `independent_verifier` | `ACTIVE_EXECUTABLE` | 0 | N/A | N/A | N/A | Verified in E1/E2 |

Zero fabricated metrics were generated for disabled or unexecuted components.
