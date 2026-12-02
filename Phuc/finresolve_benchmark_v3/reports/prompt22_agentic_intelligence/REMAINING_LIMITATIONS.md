# Prompt 22.0 — Remaining Limitations

1. **Upstream Free-Tier Provider Volatility:** During live B2/B3 runs on Google AI Studio Free Tier, some `gemini-3.1-flash-lite` requests encountered transient HTTP 503 / rate-limit responses; FinResolve handled every failure safely (`PROVIDER_FAILED` fallback, 0 crashes, 0 unsafe mutations).
2. **4 Safe `REVIEW_REQUIRED` Holds vs V2 `WAITING_EVIDENCE`:** `wrong_amount` (x2) and `cancelled_success` (x2) intentionally conclude in `REVIEW_REQUIRED` after Gemini's dynamic investigation (`exposure_check` / `history_check`) to preserve existing backend unit test contracts (`test_adaptive_coordinator_ac01`, `test_egcr`, `test_vara`).
3. **`SimPayment.customer_id` Schema Boundary:** Unseen `wrong_customer` tasks (`V2-9121320D0C39D7C4`, `V2-EEDD5E48098B3AFA`) fail closed as `BLOCKED_DATASET_FIDELITY` until `customer_id` is added via Alembic migration.
4. **CARO Live `J-B`:** CARO unit/integration tests (`test_caro.py`, `test_caro_impact.py`) pass 100%; live upstream Gemini `J-B` was previously recorded as `ReadTimeout` in Prompt 21.0 and is not re-claimed as live PASS here.
