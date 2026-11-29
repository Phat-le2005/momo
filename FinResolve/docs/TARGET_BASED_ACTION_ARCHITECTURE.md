# Target-Based Action Architecture (Prompt 16.1.1)

## 1. Separation of Action Kinds (17 Registered Actions)
- **ATOMIC (5 target-based business actions)**:
  - `CREATE_SANDBOX_ORDER` (outputs `order_id`, `variant_id`)
  - `PAY_ORDER_MOCK` (targets existing `order_id`, configurable `SUCCEEDED` / `PENDING` / `FAILED`, `sync_to_order` toggle, `delay_seconds`; outputs `order_id`, `payment_id`)
  - `CANCEL_SANDBOX_ORDER` (valid state transition + reservation release on target `order_id`)
  - `DELAY_ORDER_EVENT_DELIVERY` (delays outbox delivery for exact target `order_id`; outputs `order_id`, `event_id`)
  - `SUBMIT_ORDER_CLAIM` (attaches customer payment claim to exact target `order_id`)
- **SCENARIO_PRESET (9 seeded families)**: `CREATE_NORMAL_ORDERS`, `C01`–`C08`.
- **CONTROL (3 primitives)**: `RESUME_SCOPED_EVENT_DELIVERY`, `RUN_LOCAL_TRAFFIC_LOAD`, `WAIT`.

## 2. Target Ownership & Scope Enforcement
- `GET /api/v1/chaos/controls/targets` and `POST /api/v1/chaos/controls/atomic-action` in `MiniStore/backend/app/api/chaos.py` enforce `merchant_id`, `commerce_session_id`, and `world_epoch` via `SELECT ... FOR UPDATE`.
- Target IDs from other merchants, sessions, or stale world epochs are rejected with HTTP 403/404/409 — never silently substituted.
- `api_scoped_restore` enforces the same ownership checks and restricts restoration strictly to `event_id` when specified.

## 3. Same-Object Multi-Step Workflows & Typed Output Binding
- Workflow steps carry stable `step_id` identifiers and reference prior steps via `from_step_id` (validated strictly earlier and output-type compatible).
- If a source step fails, dependent steps fail explicitly (`OUTPUT_BINDING_FAILED`) with zero silent fallback.
