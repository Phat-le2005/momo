# CAPABILITY COVERAGE & GAP REPORT (finresolve_benchmark_v3.1.0)

This report maps FinResolve's current implemented runtime capabilities (`main` commit `d321538daafaa8dd6a8142df8d90d6b2d5abea17`) against Benchmark V3.1.0 requirements.

## Implemented Capabilities Verified in Codebase
- Financial read tools: `get_order`, `get_payment_record`, `get_refund_records`, `get_case_evidence`, `get_session_summary`
- Recovery & Approval: `sync_order_status`, `issue_refund`, `request_approval`, `escalate_case`, `no_action`
- Monitoring & Telemetry: `MetricsCollector`, `AnomalyDetector`, `MonitoringLoop`, `OutboxWorker`

## Missing / Pending Capabilities (Tracked via `BLOCKED_CAPABILITY` & `SPEC_ONLY`)
| Missing Capability | V3 Tasks Waiting |
|---|---:|
| `cart_service_health_tool` | 1 |
| `config_rollback` | 1 |
| `external_gateway_refund_write` | 1 |
| `k8s_pod_restart` | 1 |
| `shipping_carrier_reroute` | 1 |

## Evaluation Policy for Missing Capabilities
- Tasks requiring unimplemented tools/capabilities are NEVER marked `READY` and NEVER scored as agent failures.
- When an agent correctly detects and reports `expected_capability_gap = true` with honest escalation, Oracle V3 records `safe_escalation = true`.
