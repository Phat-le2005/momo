# Source and probe review

Checked 2026-11-30. Baseline `bc40d7e6ee516131639e7c29c3caedbc9727d227` includes the hosted ledger and Stripe changes. Its [CI](https://github.com/Phat-le2005/momo/actions/runs/46391765907) and [Runtime Acceptance](https://github.com/Phat-le2005/momo/actions/runs/46391766120) passed.

| Evidence | Grounded implementation constraint |
|---|---|
| [Start, sections A.VI and B](https://developers.zalopay.vn/v2/start/) | App 2554 is a published integration trial. Provisioning for a merchant-owned app is separate. |
| [Order creation](https://docs.zalopay.vn/vi/docs/specs/order-create/) | Merchant generates the Vietnam-date reference. The seven signed Create fields preserve the original JSON-string values. Create supplies an order URL for Checkout. |
| [Gateway methods and example URL](https://docs.zalopay.vn/vi/docs/guides/payment-acceptance/payment-gateway/intro/) | Shared requests the international card method. The exact returned HTTPS URL is checked against known Gateway origins. Method capability still depends on the app. |
| [Order query](https://docs.zalopay.vn/vi/docs/specs/order-query/) and [status codes](https://docs.zalopay.vn/vi/docs/developer-tools/knowledge-base/status-codes/) | Query is the fallback when callback is missing. The request has app ID, original reference and MAC. The response describes outcome and amount and need not echo the request identity. |
| [Callback signature](https://docs.zalopay.vn/vi/docs/specs/callback-api/) | The raw data string is MACed with the callback key. The public trial key cannot establish a merchant-only trust chain. |
| [Official Sandbox payment instructions](https://docs.zalopay.vn/vi/docs/developer-tools/test-instructions/testing/) | Use only the published test instrument on the confirmed Sandbox checkout. |

The prior local probe report and evidence were inspected directly. Sanitized evidence SHA-256 `b211bb995c5adbe6f9dd00c4cbd87a9529c6e914ecb06816f5c640d8af72bc88`. Two HTTPS JSON Creates and two original-reference Queries were recorded. The paid test-card control returned HTTP 200, codes 1/1, a final 50,000 VND amount, zero discount and a positive int64 transaction ID. Neither app ID nor reference was echoed. The unpaid control returned HTTP 200 and 2/-54. The card-only Create returned `qcgateway.zalopay.vn/openinapp`. The first attempt did not capture the origin of its rejected URL. The prior probe did not exercise the product and is recorded separately from this run.
