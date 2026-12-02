# Prompt 22.1 — Remaining Limitations

1. **Upstream Free-Tier HTTP 503 Volatility:** Even with bounded Retry-After jittered backoff, sustained Google AI Studio Free-Tier 503 bursts can exhaust the 2-retry budget; FinResolve safely degrades without crashing or mutating state, and now honestly records `UNKNOWN_USAGE` instead of `0`.
2. **Task Success Parity on Safe-Hold Conflicts:** On `wrong_amount` and `cancelled_success`, Gemini now resolves hypotheses (`SUPPORTED`/`CONTRADICTED`) with new PostgreSQL evidence, while FinResolve intentionally keeps `REVIEW_REQUIRED` (human review) rather than overriding financial safety rules to chase benchmark PASS rate.
3. **`SimPayment.customer_id` Schema Boundary:** `wrong_customer` tasks fail closed as `BLOCKED_DATASET_FIDELITY` until an Alembic migration adds `customer_id` to `SimPayment`.
