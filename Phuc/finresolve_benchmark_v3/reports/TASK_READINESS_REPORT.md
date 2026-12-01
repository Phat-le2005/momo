# EXECUTABLE TASK READINESS REPORT — BENCHMARK V3 (finresolve_benchmark_v3.1.0)

## Honest 11-State Readiness Classification
A task is **ONLY** promoted to `READY` after:
1. Persisting an actual executable JSON world (`datasets/worlds/<task_id>.json`),
2. Passing deterministic `preflight_validate_scenario()` (world integrity, fault injection, postconditions, canary isolation), AND
3. Completing an actual offline execution against FinResolve `BoundedAgentRuntime(DeterministicDemoAdapter)` in `benchmark/runtime_smoke.py`.

Tasks that pass world generation + preflight but have not yet been executed in the smoke batch remain honestly classified as `PREFLIGHT_PASSED` (never inflated to `READY`).

| Readiness Status | V3 Expansion Tasks |
|---|---:|
| `BLOCKED_CAPABILITY` | 2 |
| `PREFLIGHT_PASSED` | 106 |
| `READY` | 16 |
| `SPEC_ONLY` | 4 |

- **V2 Financial Core:** `600` (`READY` via V2 harness; 15,116/15,116 assertions passed).
- **V3 `READY` (Runtime Smoke Verified):** `16` tasks.
- **V3 `PREFLIGHT_PASSED` (Executable World + Preflight OK, awaiting full batch run):** `106` tasks.
- **V3 `SPEC_ONLY` / `BLOCKED_CAPABILITY` (Never scored as agent failures):** `6` tasks.

## Non-Executable / Spec-Only / Blocked Capability Tasks
- `FRB3-0015` (`operations_monitoring` / `BLOCKED_CAPABILITY`): missing `['k8s_pod_restart']`
- `FRB3-0016` (`operations_monitoring` / `BLOCKED_CAPABILITY`): missing `[]`
- `FRB3-0079` (`autonomous_recovery` / `SPEC_ONLY`): missing `['external_gateway_refund_write']`
- `FRB3-0080` (`autonomous_recovery` / `SPEC_ONLY`): missing `[]`
- `FRB3-0095` (`open_world_incidents` / `SPEC_ONLY`): missing `['cart_service_health_tool']`
- `FRB3-0096` (`open_world_incidents` / `SPEC_ONLY`): missing `[]`
