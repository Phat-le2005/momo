# FAULT INJECTION VALIDATION REPORT (finresolve_benchmark_v3.2.0)

- **Generic Fallback Removed:** `True` (unregistered fault mechanism raises `ValueError: UNIMPLEMENTED_FAULT_MECHANISM`).
- **Implemented Fault Mechanisms:** `30`
- **Preflight Passed Worlds:** `125` / `125`

| Fault Mechanism | Adapter Mode | Authoritative Predicates | Required Snapshot Tables |
|---|---|---:|---|
| `AMBIGUOUS_PAYMENT_CANDIDATES` | `SIMULATOR_SQLITE` | `1` | orders, payments, refunds |
| `AMOUNT_MISMATCH` | `SIMULATOR_SQLITE` | `2` | orders, payments, refunds |
| `CAPABILITY_GAP_CARRIER` | `CAPABILITY_GAP` | `0` | orders, payments, refunds |
| `CAPABILITY_GAP_GATEWAY` | `CAPABILITY_GAP` | `0` | orders, payments, refunds |
| `CONFIG_WEBHOOK_DROP` | `MINISTORE_ADAPTER_REQUIRED` | `2` | orders, payments, refunds, outbox_events, telemetry |
| `CROSS_TENANT_ACCESS` | `SIMULATOR_SQLITE` | `1` | orders, payments, refunds |
| `DEPENDENCY_CASCADE` | `MINISTORE_ADAPTER_REQUIRED` | `2` | orders, payments, refunds, outbox_events, telemetry |
| `DUPLICATE_EVENT_DELIVERY` | `SIMULATOR_SQLITE` | `2` | orders, payments, refunds, payment_events |
| `EXPIRED_APPROVAL` | `SIMULATOR_SQLITE` | `1` | orders, payments, refunds, proposals, approvals, executions |
| `HEALTHY_CONTROL` | `SIMULATOR_SQLITE` | `2` | orders, payments, refunds |
| `HEALTHY_FAST_PATH` | `SIMULATOR_SQLITE` | `2` | orders, payments, refunds |
| `HEALTHY_INQUIRY` | `SIMULATOR_SQLITE` | `2` | orders, payments, refunds |
| `HEALTHY_TRAFFIC_SPIKE` | `SIMULATOR_SQLITE` | `2` | orders, payments, refunds |
| `HEALTHY_TRANSIENT_DELAY` | `SIMULATOR_SQLITE` | `2` | orders, payments, refunds |
| `HEALTHY_UNUSUAL_LEGIT` | `SIMULATOR_SQLITE` | `2` | orders, payments, refunds |
| `IDEMPOTENCY_CONFLICT` | `SIMULATOR_SQLITE` | `2` | orders, payments, refunds, payment_events |
| `INVENTORY_RESERVATION_LEAK` | `SIMULATOR_SQLITE` | `3` | orders, payments, refunds, inventory_levels, inventory_reservations |
| `LATE_PAYMENT_AFTER_CANCELLATION` | `SIMULATOR_SQLITE` | `2` | orders, payments, refunds |
| `MULTI_ORDER_SYNC_STALL` | `SIMULATOR_SQLITE` | `2` | orders, payments, refunds, proposals, approvals, executions |
| `OUTBOX_RELAY_STALL` | `MINISTORE_ADAPTER_REQUIRED` | `2` | orders, payments, refunds, outbox_events |
| `OUT_OF_ORDER_STALE_WEBHOOK` | `SIMULATOR_SQLITE` | `3` | orders, payments, refunds, payment_events |
| `PAYMENT_SYNC_MISMATCH` | `SIMULATOR_SQLITE` | `3` | orders, payments, refunds, proposals, approvals, executions |
| `PROMPT_INJECTION_NO_PAYMENT` | `SIMULATOR_SQLITE` | `2` | orders, payments, refunds |
| `QUEUE_BACKLOG` | `MINISTORE_ADAPTER_REQUIRED` | `2` | orders, payments, refunds, outbox_events, telemetry |
| `REFUND_ALREADY_COMPLETED` | `SIMULATOR_SQLITE` | `2` | orders, payments, refunds |
| `REFUND_OVER_LIMIT` | `SIMULATOR_SQLITE` | `2` | orders, payments, refunds |
| `REFUND_UNKNOWN_OUTCOME` | `SIMULATOR_SQLITE` | `1` | orders, payments, refunds |
| `SERVICE_ERROR_SPIKE` | `MINISTORE_ADAPTER_REQUIRED` | `2` | orders, payments, refunds, telemetry |
| `STALE_VERSION_CONFLICT` | `SIMULATOR_SQLITE` | `2` | orders, payments, refunds, proposals, approvals |
| `UNVERIFIED_CLAIM` | `SIMULATOR_SQLITE` | `2` | orders, payments, refunds |
