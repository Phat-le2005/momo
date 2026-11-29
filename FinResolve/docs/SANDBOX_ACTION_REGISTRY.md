# Sandbox Action Registry (Prompt 16.1)

Source of truth: `FinResolve/backend/app/judge/action_registry.py`

## 1. Registered Atomic Actions (12 Real, Backend-Verified Actions)

| Action Type | Category | Backing MiniStore Endpoint | Key Parameter Bounds |
| --- | --- | --- | --- |
| `CREATE_NORMAL_ORDERS` | Hoạt động bình thường | `/api/v1/chaos/inject` (`NEGATIVE_CONTROL`) | `background_orders`: 1–5 |
| `INJECT_PAYMENT_SYNC_DELAY` | Thanh toán & đối chiếu | `/api/v1/chaos/inject` (`C01`) | `background_orders`: 0–5 |
| `INJECT_UNCONFIRMED_PAYMENT` | Thanh toán & đối chiếu | `/api/v1/chaos/inject` (`C02`) | `background_orders`: 0–5 |
| `INJECT_LATE_PAYMENT_ON_CANCELLED` | Thanh toán & đối chiếu | `/api/v1/chaos/inject` (`C03`) | `background_orders`: 0–5 |
| `INJECT_REFUND_UNCERTAINTY` | Hoàn tiền & rủi ro | `/api/v1/chaos/inject` (`C04`) | `background_orders`: 0–5 |
| `INJECT_INVENTORY_DRIFT` | Kho hàng & đơn hàng | `/api/v1/chaos/inject` (`C05`) | `background_orders`: 0–5 |
| `DELAY_EVENT_DELIVERY` | Đồng bộ & hàng đợi | `/api/v1/chaos/inject` (`C06`) | `background_orders`: 0–5 |
| `RESUME_SCOPED_EVENT_DELIVERY` | Đồng bộ & hàng đợi | `/api/v1/chaos/controls/restore-scoped` | `target_from_step_index` / `order_id` / `event_id` |
| `SUBMIT_UNVERIFIED_CLAIM` | Bằng chứng & khiếu nại | `/api/v1/chaos/inject` (`C07`) | `background_orders`: 0–5 |
| `CREATE_ORDER_BURST` | Lưu lượng & hiệu năng | `/api/v1/chaos/inject` (`C08`) | `burst_count`: 10–30 |
| `RUN_LOCAL_TRAFFIC_LOAD` | Lưu lượng & hiệu năng | `/api/v1/chaos/controls/traffic-load` | `request_count`: 1–200, `concurrency`: 1–10, `max_duration_seconds`: 0.5–30, allowlisted endpoint |
| `WAIT` | Điều phối kịch bản | Server-side bounded pause | `seconds`: 0.5–30 |

## 2. Validation & Workflow Limits (`WORKFLOW_LIMITS`)
- `max_actions_per_run`: 10
- `max_http_requests_per_run`: 200
- `max_orders_per_run`: 40
- `max_total_wait_seconds`: 60.0
- **Typed Output Reference Check**: `target_from_step_index` in `validate_workflow_steps()` must strictly reference an earlier step (`0 <= ref_idx < idx`). Unknown action types, out-of-range parameters, and non-allowlisted traffic endpoints are rejected with HTTP 400.
