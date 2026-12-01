# CAPABILITY COVERAGE & GAP REPORT (finresolve_benchmark_v3.2.0)

## Runtime Capability & Adapter Gaps Identified
1. **MiniStore Outbox & Operational Telemetry Adapter (`BLOCKED_RUNTIME_ADAPTER`: `12` tasks):** FinResolve's SQLite simulator does not natively persist `EventOutbox` or operational telemetry streams; these tasks require a live MiniStore + Continuous Monitoring adapter.
2. **Structured Business Root-Cause Emission:** `BoundedAgentRuntime` currently emits `stop_reason` and `final_state` without a structured `root_cause` / `causal_facts` schema (`diagnosed_root_cause = "NOT_REPORTED"`).
3. **Missing External Tools (`SPEC_ONLY` / `BLOCKED_CAPABILITY`: `3` tasks):**

| Missing Capability | V3 Tasks Waiting |
|---|---:|
| `cart_service_health_tool` | 1 |
| `config_rollback` | 1 |
| `external_gateway_refund_write` | 1 |
| `k8s_pod_restart` | 1 |
| `shipping_carrier_reroute` | 1 |
