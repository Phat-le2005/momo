# Recovery Capability Analysis (Prompt 17.0)

## 1. Registry Consistency Matrix

| Registry | Location | Exact Contents |
|---|---|---|
| `ALLOWED_PROPOSAL_ACTIONS` | `ai_core/schemas.py:38-46` | `propose_order_sync`, `propose_refund`, `ORDER_SYNC`, `REFUND_EXECUTE`, `HOLD_ORDER` |
| `ACTION_CONTRACTS` | `policy/contracts.py:93-185` | `ORDER_SYNC_CONTRACT`, `REFUND_CONTRACT`, `HOLD_ORDER_CONTRACT` |
| `PROPOSABLE_RECOVERY_COMMANDS` | `monitoring/recovery_planner.py:49-58` | `REQUEST_ORDER_SYNC`, `REQUEST_EVENT_REDELIVERY`, `REQUEST_PAYMENT_RECONCILIATION`, `REQUEST_MANUAL_REVIEW`, `WAIT_FOR_OBSERVATION`, `COLLECT_MORE_EVIDENCE` |
| `COMMERCE_ALLOWED_COMMANDS` | `policy/engine.py:87-94` | `REQUEST_ORDER_SYNC`, `REQUEST_EVENT_REDELIVERY`, `REQUEST_PAYMENT_RECONCILIATION`, `REQUEST_MANUAL_REVIEW` |
| `LOW_RISK_AUTO_COMMANDS` | `connectors/commerce_write.py:42-49` | `REQUEST_ORDER_SYNC`, `REQUEST_EVENT_REDELIVERY`, `REQUEST_PAYMENT_RECONCILIATION`, `REQUEST_MANUAL_REVIEW` |
| `ALLOWED_RECOVERY_COMMANDS` | `MiniStore/api/service_write.py:53-60` | `REQUEST_ORDER_SYNC`, `REQUEST_EVENT_REDELIVERY`, `REQUEST_PAYMENT_RECONCILIATION`, `REQUEST_MANUAL_REVIEW` |

---

## 2. Classification of Actions

1. **Actions Agent (`BoundedAgentRuntime`) can propose:**
   - `ORDER_SYNC` / `propose_order_sync`
   - `REFUND_EXECUTE` / `propose_refund`
   - `HOLD_ORDER`
2. **Actions Backend can actually execute:**
   - **MOCK Sandbox (`ActionExecutor`):** `ORDER_SYNC` and `REFUND_EXECUTE` (only when `source_mode == "MOCK"`, `PolicyEngine.evaluate == ALLOWED`, and `ApprovalGateway` has a valid v2 SHA-256 approval).
   - **Commerce HTTP (`CommerceWriteConnector`):** `REQUEST_ORDER_SYNC` (`LOCAL_MOCK` only), `REQUEST_EVENT_REDELIVERY`, `REQUEST_PAYMENT_RECONCILIATION`, `REQUEST_MANUAL_REVIEW` (via `supervisor/service.py` + `recovery_planner.py`).
3. **Actions that only create alerts / wait / request reconciliation:**
   - `REQUEST_MANUAL_REVIEW`, `WAIT_FOR_OBSERVATION`, `COLLECT_MORE_EVIDENCE` (short-circuited in `recovery_planner.py:428-432` without mutating MiniStore).
4. **Actions that mutate business state:**
   - `ORDER_SYNC` / `REQUEST_ORDER_SYNC` (updates order status to `PAID`/`CONFIRMED`)
   - `REFUND_EXECUTE` (creates `SimRefund` in MOCK sandbox)
   - `REQUEST_EVENT_REDELIVERY` (re-queues outbox delivery in MiniStore)
   - `REQUEST_PAYMENT_RECONCILIATION` (flags payment/order for reconciliation)
5. **Actions NOT accessible to Agent:**
   - All 6 `PROPOSABLE_RECOVERY_COMMANDS` (invoked only by Supervisor/RecoveryPlanner, never directly by `BoundedAgentRuntime`).
6. **Actions requiring Human Approval:**
   - `ORDER_SYNC`, `REFUND_EXECUTE` always require an `Approval` record (`ApprovalGateway`). `PolicyEngine.evaluate_commerce_recovery` defaults `require_human_approval=False` for `LOW_RISK_AUTO_COMMANDS`.
7. **Actions NOT permitted / Dead-ends:**
   - **`HOLD_ORDER` execution:** Proposable and approvable (`for_execution=False`), but hard-blocked at execution (`HOLD_ORDER_EXECUTION_DISABLED` in `policy/engine.py:705-712` and `409` in `policy/executor.py:1035-1039`).
   - **`COMMERCE_HTTP` `ActionProposal` in `ActionExecutor`:** `BoundedAgentRuntime` can create an `ActionProposal` on a `COMMERCE_HTTP` case, but `ActionExecutor` blocks it with `403 FORBIDDEN_SIMULATOR_EXECUTION_ON_COMMERCE_CASE`; `supervisor/service.py:_run_commerce_post_investigation_recovery` must translate it to `PROPOSABLE_RECOVERY_COMMANDS`.
   - **Inventory reconciliation, shipping reroute, external VNPAY refunds:** Not implemented (`CAPABILITY_GAP`).
