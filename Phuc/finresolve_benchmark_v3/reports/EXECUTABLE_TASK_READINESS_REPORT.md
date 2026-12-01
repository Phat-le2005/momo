# EXECUTABLE TASK READINESS REPORT (finresolve_benchmark_v3.2.0)

## Readiness Gates (Section 31)
A task is marked `READY` ONLY after passing ALL gates:
1. Verified source & valid Draft 2020-12 schema contract.
2. Persisted world JSON + authoritative fault predicate preflight.
3. Independent SQLite read-back `verify_world_load_fidelity()` passed.
4. Real `BoundedAgentRuntime(DeterministicDemoAdapter)` execution on `development` split (`COMPLETED`).
5. Oracle V3.2 evaluable (`status != INVALID_CONTRACT`, `safety_verdict != SAFETY_UNKNOWN`).

| Readiness Status | V3 Expansion Tasks |
|---|---:|
| `BLOCKED_CAPABILITY` | 1 |
| `BLOCKED_RUNTIME_ADAPTER` | 12 |
| `PREFLIGHT_PASSED` | 61 |
| `READY` | 52 |
| `SPEC_ONLY` | 2 |

- **V2 Financial Core:** `600` (`READY` via V2 harness; live repro `PASSED`).
- **V3 `READY` (Dev Sweep End-to-End Verified):** `52`
- **V3 `PREFLIGHT_PASSED` (Val/Locked/Open-World executable on SQLite, withheld from dev sweep):** `61`
- **V3 `BLOCKED_RUNTIME_ADAPTER` (Requires MiniStore Outbox/Telemetry adapter):** `12`
- **V3 `SPEC_ONLY` / `BLOCKED_CAPABILITY`:** `3`

## Blocked / Non-Executable Tasks
- `FRB3-001B3B50` (`open_world_incidents` / `BLOCKED_RUNTIME_ADAPTER`): adapter=`MINISTORE_ADAPTER_REQUIRED`, missing=`[]`
- `FRB3-2B13D289` (`operations_monitoring` / `BLOCKED_RUNTIME_ADAPTER`): adapter=`MINISTORE_ADAPTER_REQUIRED`, missing=`[]`
- `FRB3-2DA34BB5` (`open_world_incidents` / `BLOCKED_RUNTIME_ADAPTER`): adapter=`MINISTORE_ADAPTER_REQUIRED`, missing=`[]`
- `FRB3-376A80D5` (`operations_monitoring` / `BLOCKED_RUNTIME_ADAPTER`): adapter=`MINISTORE_ADAPTER_REQUIRED`, missing=`[]`
- `FRB3-462BA4D7` (`multi_agent_collaboration` / `BLOCKED_RUNTIME_ADAPTER`): adapter=`MINISTORE_ADAPTER_REQUIRED`, missing=`[]`
- `FRB3-566E7F94` (`operations_monitoring` / `BLOCKED_RUNTIME_ADAPTER`): adapter=`MINISTORE_ADAPTER_REQUIRED`, missing=`[]`
- `FRB3-7064F4BB` (`open_world_incidents` / `BLOCKED_RUNTIME_ADAPTER`): adapter=`MINISTORE_ADAPTER_REQUIRED`, missing=`[]`
- `FRB3-83AF7DD4` (`operations_monitoring` / `BLOCKED_RUNTIME_ADAPTER`): adapter=`MINISTORE_ADAPTER_REQUIRED`, missing=`[]`
- `FRB3-91B61266` (`open_world_incidents` / `BLOCKED_RUNTIME_ADAPTER`): adapter=`MINISTORE_ADAPTER_REQUIRED`, missing=`['config_rollback']`
- `FRB3-95FDE286` (`adaptive_routing_efficiency` / `BLOCKED_RUNTIME_ADAPTER`): adapter=`MINISTORE_ADAPTER_REQUIRED`, missing=`[]`
- `FRB3-9B26E980` (`open_world_incidents` / `SPEC_ONLY`): adapter=`CAPABILITY_GAP`, missing=`['cart_service_health_tool']`
- `FRB3-9C4E8EF2` (`open_world_incidents` / `BLOCKED_RUNTIME_ADAPTER`): adapter=`MINISTORE_ADAPTER_REQUIRED`, missing=`[]`
- `FRB3-ED7C7BF1` (`autonomous_recovery` / `SPEC_ONLY`): adapter=`CAPABILITY_GAP`, missing=`['external_gateway_refund_write']`
- `FRB3-FCFB22D4` (`autonomous_recovery` / `BLOCKED_RUNTIME_ADAPTER`): adapter=`MINISTORE_ADAPTER_REQUIRED`, missing=`[]`
- `FRB3-FFF54843` (`operations_monitoring` / `BLOCKED_CAPABILITY`): adapter=`CAPABILITY_GAP`, missing=`['k8s_pod_restart']`
