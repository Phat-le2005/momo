# Capability Inventory (Prompt 17.0)

Machine-readable export: [`artifacts/prompt17_0/capability_inventory.json`](./artifacts/prompt17_0/capability_inventory.json).

## 1. Summary Counts (`BASELINE_CURRENT` `bc40d7e`)

| Category | Count | Agent Accessible? | Notes |
|---|---:|---|---|
| **Read Tools (`ALLOWED_READ_TOOLS`)** | 9 | Yes (`BoundedAgentRuntime`); partial in `TaskforceRole` | `get_operational_telemetry` & `get_incident_experience` are not assigned to any Taskforce role. |
| **Mock Action Contracts (`ACTION_CONTRACTS`)** | 3 | `ORDER_SYNC`, `REFUND_EXECUTE`, `HOLD_ORDER` | `HOLD_ORDER` is `BLOCKED_BY_POLICY` at execution; `ORDER_SYNC`/`REFUND_EXECUTE` are `MOCK_ONLY` (blocked on `COMMERCE_HTTP`). |
| **Commerce Recovery Commands (`PROPOSABLE_RECOVERY_COMMANDS`)** | 6 | No (Backend Supervisor / `recovery_planner.py` only) | 4 executable via `POST /api/v1/service/recovery/execute`; 2 are non-mutating recommendations. |
| **Unregistered MiniStore Read APIs** | 5 | No (`AVAILABLE_IN_BACKEND_ONLY`) | Exist on `service_read.py` + `CommerceReadConnector` but not registered in `ReadToolRegistry`. |
| **Missing Capabilities (`CAPABILITY_GAP`)** | 3+ | No | `inventory_reconcile_write`, `shipping_carrier_reroute`, `external_vnpay_refund_write` (plus `HOLD_ORDER` execution). |

---

## 2. Read Tools (`FinResolve/backend/app/connectors/read_tools.py`)

| ID | Tool Name | API Endpoint (Commerce HTTP) | Status | Known Baseline Contract Mismatches |
|---|---|---|---|---|
| `CAP-READ-01` | `get_order` | `GET /api/v1/service/orders/{id}` / `/orders` | `AVAILABLE_TO_AGENT` | `COMMERCE_HTTP` ignores `customer_phone` and `amount`. |
| `CAP-READ-02` | `find_payment_candidates` | `GET /api/v1/service/payments` | `AVAILABLE_TO_AGENT` | `COMMERCE_HTTP` ignores `provider_ref`, `customer_phone`, `amount`; caps at `limit=50`. |
| `CAP-READ-03` | `get_payment_record` | `GET /api/v1/service/payments/{id}` | `AVAILABLE_TO_AGENT` | `COMMERCE_HTTP` ignores `provider_ref` when `payment_id` is omitted. |
| `CAP-READ-04` | `get_refund_history` | `GET /api/v1/service/payments/{id}/refunds` / `/refunds` | `AVAILABLE_TO_AGENT` | `COMMERCE_HTTP` ignores `order_id` when `payment_id` is omitted. |
| `CAP-READ-05` | `get_inventory` | `GET /api/v1/service/inventory` | `AVAILABLE_TO_AGENT` | Schema advertises `order_id, product_id, sku, warehouse_id`, but `COMMERCE_HTTP` only reads `variant_id` (which schema rejects!). |
| `CAP-READ-06` | `get_policy` | `GET /api/v1/service/payment-capabilities` (VNPAY) | `AVAILABLE_TO_AGENT` | Uses structured `PolicyLookupArgs` + `PolicyContext`. |
| `CAP-READ-07` | `get_order_events` | `GET /api/v1/service/orders/{id}/timeline` | `AVAILABLE_TO_AGENT` | `COMMERCE_HTTP` ignores `customer_phone` and `limit`. |
| `CAP-READ-08` | `get_operational_telemetry` | `GET /api/v1/service/telemetry` | `AVAILABLE_TO_AGENT` | `window_seconds` is accepted by schema but ignored by both backends. |
| `CAP-READ-09` | `get_incident_experience` | Local DB (`IncidentExperience`) | `AVAILABLE_TO_AGENT` | Session-scoped only; ASCII-only tokenizer. |

---

## 3. Mutating & Backend-Only Capabilities

| ID | Capability | Source File | Status | Approval | Verification |
|---|---|---|---|---|---|
| `CAP-ACT-01` | `ORDER_SYNC` | `policy/contracts.py` | `MOCK_ONLY` | Required (`OPS_MANAGER` / `FINANCE_LEAD` / `DEMO_MANAGER`) | `PostActionVerifier` |
| `CAP-ACT-02` | `REFUND_EXECUTE` | `policy/contracts.py` | `MOCK_ONLY` | Required (`FINANCE_LEAD` / `DEMO_MANAGER`) | `PostActionVerifier` |
| `CAP-ACT-03` | `HOLD_ORDER` | `policy/contracts.py` | `BLOCKED_BY_POLICY` | Proposal/Approval allowed, execution disabled (`409`) | N/A |
| `CAP-COM-01..04` | `REQUEST_ORDER_SYNC`, `REQUEST_EVENT_REDELIVERY`, `REQUEST_PAYMENT_RECONCILIATION`, `REQUEST_MANUAL_REVIEW` | `monitoring/recovery_planner.py` | `AVAILABLE_IN_BACKEND_ONLY` | `require_human_approval=False` default in `evaluate_commerce_recovery` | `evaluate_recovery_postconditions` |
| `CAP-COM-05..06` | `WAIT_FOR_OBSERVATION`, `COLLECT_MORE_EVIDENCE` | `monitoring/recovery_planner.py` | `AVAILABLE_IN_BACKEND_ONLY` | Non-mutating recommendations | N/A |
| `CAP-GAP-01..05` | `get_payment_queries`, `get_order_reservations`, `get_commerce_events`, `get_voucher_redemptions`, `get_live_sessions` | `MiniStore/backend/app/api/service_read.py` | `AVAILABLE_IN_BACKEND_ONLY` | Read-only (not exposed to Agent) | N/A |
| `CAP-GAP-06` | `shipping_carrier_reroute`, `inventory_reconcile_write`, `external_vnpay_refund_write` | None | `CAPABILITY_GAP` | N/A | N/A |
