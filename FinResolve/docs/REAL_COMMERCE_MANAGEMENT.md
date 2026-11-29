# Real Commerce Management API & UI (Prompt 15.6)

## Scoped Backend Endpoints (`FinResolve/backend/app/api/v1/experience.py`)
All endpoints proxy MiniStore via server-side `CommerceReadConnector` (`service_key` never leaves backend), scoped to the caller's active `(session_id, world_epoch)` binding:

- `GET /api/v1/experience/business/summary` — Real counts of orders, confirmed payments (VND, explicitly distinguished from net revenue), payment success rate, pending orders, refunds, active exception orders, and inventory items.
- `GET /api/v1/experience/business/orders` — Deduplicated 1 row per `order_id`, search, status filter, `only_issues` filter, pagination, enriched with **all** `active_incidents[]` + `historical_incidents_count`.
- `GET /api/v1/experience/business/orders/{order_id}` — Full order detail: items/products, amounts, linked payments, order-only timeline, `active_incidents[]`, and collapsible `historical_incidents[]`.
- `GET /api/v1/experience/business/payments` — Deduplicated 1 row per `payment_id`, search, status filter, pagination, payment-scoped `active_incidents[]`.
- `GET /api/v1/experience/business/refunds` — Real MiniStore refund records (legitimate refunds separated from refund anomalies).
- `GET /api/v1/experience/business/inventory` — Real MiniStore merchant-scoped inventory levels (`on_hand_qty`, `reserved_qty`, backend `available_qty`, `has_discrepancy`).

## Frontend Pages
- `/experience/business?tab=overview|orders|payments|refunds|inventory` — URL-synced tabs, complete Vietnamese status contract (`labelOrderStatusVi`, `labelPaymentStatusVi`, `labelRefundStatusVi`), clean zero-noise healthy rows.
- `/experience/business/orders/[orderId]` — Dedicated Shopify/Stripe-style Order Detail workspace.
