# Commerce Correctness Validation (Prompt 15.6.1)

## 1. Pagination Beyond 200 Records
- **MiniStore** (`MiniStore/backend/app/api/service_read.py`): `/api/v1/service/orders`, `/api/v1/service/payments`, and now `/api/v1/service/refunds` all support stable cursor pagination `(created_at ASC, id ASC)` via `after_id` (and `/service/refunds` now includes `order_id`).
- **FinResolve Connector** (`FinResolve/backend/app/connectors/commerce.py`): added `list_all_orders()`, `list_all_payments()`, and `list_all_refunds()` cursor walkers (up to 50 pages × 200 = 10,000 rows, deduplicated by entity ID) returning `(items, observed_at, is_complete)`.
- **Experience Business APIs** (`FinResolve/backend/app/api/v1/experience.py`): report `completeness: "COMPLETE" | "TRUNCATED" | "UNAVAILABLE"` and `total: int | None` (never `total: 0` when `source_available=False`).

## 2. Authoritative Payment Status (`app/incidents/payment_status.py`)
Replaced the "pick first payment" heuristic with `reconcile_order_payment_status(order, payments, refunds)`:
- Failed attempt followed by succeeded attempt -> `PAID` (`has_contradiction=False`).
- Succeeded attempt followed by failed attempt -> `PAID`.
- Multiple succeeded payments exceeding order total -> `DUPLICATE_PAYMENT_CONFLICT` (`has_contradiction=True`).
- Pending -> `PENDING`; Unknown -> `UNKNOWN_OUTCOME` (`has_contradiction=True`).
- Partial / Full refund -> `PARTIALLY_REFUNDED` / `REFUNDED`.
- Succeeded payment on `CANCELLED` order -> `CONFLICT` (`has_contradiction=True`, never hidden).

## 3. Financial KPI Formulas (`/api/v1/experience/business/summary`)
- `confirmed_payments_value_vnd`: sum of `amount_vnd` for `SUCCEEDED` payments only (explicitly labeled as NOT net revenue).
- `completed_refunds_value_vnd` (`refunds_value_vnd`): sum of `SUCCEEDED` refunds ONLY (`PENDING` refunds are strictly separated into `pending_refunds_value_vnd`).
- `payment_attempt_success_rate_pct` (transaction attempts) is separated from `paid_orders_rate_pct` (reconciled paid orders).

## 4. Scoped Order Detail & Partial Response Handling
- `GET /api/v1/experience/business/orders/{order_id}` unwraps `order_env["data"]`, redacts `customer_email`, includes `payment_reconciliation`, `refunds`, and explicit `partial_errors: {payments, timeline, refunds}`.
- Frontend `orders/[orderId]/page.tsx` auto-refreshes when `worldEpoch` or live `overview.updated_at` changes, guards against stale out-of-order responses with `AbortController` + monotonic sequence numbers, never fabricates `qty=1` or `price=0`, and distinguishes `"Chưa thể tải dữ liệu giao dịch."` from `"Đơn này chưa có giao dịch thanh toán."`.
