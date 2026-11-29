# Product Research — Exception-Driven Operations, Real Commerce & AI Efficiency (Prompt 15.6)

- **Branch**: `feat/prompt-15-1-signature-experience`
- **Baseline Commit**: `7a218436477880a44d6d6d1242fe7a69ac28a6c1`

## Reference Products & Methods Applied

1. **Shopify Orders & Fulfillment** (https://help.shopify.com/en/manual/orders):
   - Applied: 1 unique row per `order_id`, explicit Payment vs Fulfillment status separation, dedicated Order Detail page (`/experience/business/orders/[orderId]`) with items, amounts, order-only timeline, and clean zero-noise healthy rows (no "Normal" badge on every order).
2. **Stripe Payments, Refunds & Disputes** (https://docs.stripe.com/):
   - Applied: 1 unique row per `payment_id`, real refund records separated from refund anomalies (legitimate refunds are normal business activity, not fraud), strict Vietnamese VND formatting.
3. **PagerDuty & Grafana Alerting** (https://support.pagerduty.com/, https://grafana.com/docs/):
   - Applied: Exception-based notifications (never toast on normal scans or normal business events), default Active-only Incident Management view keeping resolved incidents in History, truthful mixed execution state summaries on grouped alerts.
4. **Google SRE — Actionable Alerting** (https://sre.google/sre-book/monitoring-distributed-systems/):
   - Applied: 4-tier operational pipeline (Continuous Monitoring → Deterministic Verification → Controlled Automatic Recovery → Agentic AI Investigation) so deterministic issues never burn LLM budget.
5. **Gemini API Documentation** (https://ai.google.dev/gemini-api/docs):
   - Applied: Explicit `maxOutputTokens: 1024` in `generationConfig`, truncation check on `finishReason == "MAX_TOKENS"`, `thoughtsTokenCount` accounting in `usageMetadata`, and request-aware pre-call token reservation (`estimate_llm_request_tokens`) that refuses calls when `remaining_tokens < required_tokens`.
