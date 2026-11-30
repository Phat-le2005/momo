# Product live evidence

**SHARED_SANDBOX_PRODUCT_PARTIAL**. Three Create dispatches and 6 Query dispatches from the application. No callback acceptance.

Query runtime built from `92a1c3a89df534f2435a74da6c8222f2c3c6c61f`. The first Creates used the same protocol and persisted intent before the later refund/expiry presentation and metric fences were rebuilt. The previous standalone probe is separate.

## Provider observations

| Scenario | Amount VND | Actor | Query dispatch UTC | HTTP | Return/subcode | Processing | Payment result |
|---|---:|---|---|---:|---|---|---|
| MERCHANT_PAID | 274000 | MERCHANT | 2026-11-30T13:35:15.461488+00:00 | 200 | 3/0 | True | UNKNOWN |
| MERCHANT_PAID | 274000 | MERCHANT | 2026-11-30T13:36:18.996174+00:00 | 200 | 3/0 | True | UNKNOWN |
| MERCHANT_PAID | 274000 | MERCHANT | 2026-11-30T13:40:13.641478+00:00 | 200 | 2/-217 | True | UNKNOWN |
| WORKER_PAID | 194000 | COMMERCE_WORKER | 2026-11-30T13:37:33.542521+00:00 | 200 | 1/1 | False | SUCCEEDED |
| UNPAID_CONTROL | 490000 | COMMERCE_WORKER | 2026-11-30T13:38:24.725115+00:00 | 200 | 2/-54 | True | UNKNOWN |
| UNPAID_CONTROL | 490000 | COMMERCE_WORKER | 2026-11-30T13:39:24.950116+00:00 | 200 | 2/-54 | True | UNKNOWN |

## Independent order and stock read-back

| Scenario | Order before/after | Order version | Reservation | Stock on hand | Reserved |
|---|---|---|---|---|---|
| MERCHANT_PAID | PENDING_PAYMENT -> CANCELLED | 1 -> 2 | ACTIVE -> EXPIRED | 12 -> 12 | 1 -> 0 |
| WORKER_PAID | PENDING_PAYMENT -> CONFIRMED | 1 -> 2 | ACTIVE -> CONFIRMED | 35 -> 34 | 1 -> 0 |
| UNPAID_CONTROL | PENDING_PAYMENT -> CANCELLED | 1 -> 2 | ACTIVE -> EXPIRED | 4 -> 4 | 1 -> 0 |

Scoped FinResolve browser read-back passed. Merchant actor history passed. The unpaid control exercised a spoofed browser return and remained pending.

The operator reported using the official card test flow for the two paid scenarios. Provider confirmation is assessed independently from that report. The Merchant sequence was 3/0, 3/0 and 2/-217. The final subcode maps to BANK_ERROR in the [ZaloPay Query status table](https://docs.zalopay.vn/vi/docs/developer-tools/knowledge-base/status-codes/#query-orders-status). The public test credentials confer no owned authority. Generated reports retain provider reference and transaction identifiers only as digests.

The shared stack used no FinResolve recovery credential and no trusted outbox destination. Baseline FinResolve web, FinShop and Commerce readiness returned HTTP 200. No baseline container or volume was changed by the test commands.

See [evidence.json](./evidence.json) for exact phase timestamps, request and transaction digests, strict fields, actor and snapshots.
