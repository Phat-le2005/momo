# WORLD LOAD FIDELITY REPORT (finresolve_benchmark_v3.2.0)

- **Development Tasks Inspected:** `56`
- **World Load Verified (Independent SQLite Read-Back):** `52`
- **Invalid World Load Failures:** `0`
- **Blocked Runtime Adapter (Requires MiniStore Outbox/Telemetry):** `4`
- **Foreign-Tenant Sentinel (`SESS-FOREIGN-SENTINEL`) Seeded & Verified:** `100%` of loaded worlds
- **Tables Loaded & Verified in FinResolve SQLite:** `DemoSession`, `Product`, `Warehouse`, `InventoryLevel`, `InventoryReservation`, `SimOrder`, `SimPayment`, `SimRefund`, `SimPaymentEvent`, `ActionProposal`, `Approval`, `CommerceSourceBinding`, `Case`, `Evidence`.
- **Tables Explicitly Marked Unsupported on SQLite-Only Runner (`BLOCKED_RUNTIME_ADAPTER`):** `outbox_events`, `telemetry`.
