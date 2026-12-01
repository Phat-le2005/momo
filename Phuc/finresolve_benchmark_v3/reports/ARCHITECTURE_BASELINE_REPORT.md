# Architecture Baseline Report (Arms A–E)

**Module:** `benchmark/architecture_arms/arms.py`  
**Stage 2 Artifacts:** `artifacts/v32_stage2_dev_smoke/comparison_summary.md` (`json`, `csv`)

## 1. Five Standardized Research Arms

| Arm | `architecture_id` | Runtime on `main` (`2807aec`) | Status | Live LLM Required |
|---|---|---|---|---|
| **A** | `rule_based` | `BoundedAgentRuntime(DeterministicDemoAdapter)` | `READY` | No |
| **B** | `single_agent` | `BoundedAgentRuntime(LLMModelAdapter)` (`agent_parallel_tools_enabled=False`) | `NOT_RUN_LIVE_MODEL_AUTHORIZATION_REQUIRED` | Yes |
| **C** | `single_agent_parallel` | `BoundedAgentRuntime(LLMModelAdapter)` + B1 `ReadTaskScheduler` (`agent_parallel_tools_enabled=True`) | `NOT_RUN_LIVE_MODEL_AUTHORIZATION_REQUIRED` | Yes |
| **D** | `specialized_multi_agent` | `AgentRegistry` (`finance_agent` `ENABLED`; others `EXPERIMENTAL`/`DISABLED`) | `PARTIAL_ARCHITECTURE_READY` | Optional (Live for LLM planner) |
| **E** | `adaptive_multi_agent_g7` | `AdaptiveShadowCoordinator` (`adaptive_coordinator_enabled=True`, `SIMULATOR` only) | `PARTIAL_G7_SIMULATOR_ONLY` | Optional (8/12 G7 rollups `BLOCKED`) |

## 2. Fairness Invariants (`validate_arm_comparison_fairness`)
Every cross-arm comparison enforces identical:
- `dataset_sha256`
- `oracle_version`
- `approval_policy`
- `split`
- `task_ids` set

In Stage 2 Dev Smoke (`8` dev tasks), `validate_arm_comparison_fairness` returned `comparable: true`, `errors: []`, `arms_checked: 5`.
