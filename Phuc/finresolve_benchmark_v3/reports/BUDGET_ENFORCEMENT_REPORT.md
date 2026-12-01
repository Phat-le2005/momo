# Budget Enforcement Report (V3.4.1)

See [PHYSICAL_REQUEST_ACCOUNTING_REPORT.md](PHYSICAL_REQUEST_ACCOUNTING_REPORT.md) and `tests/test_v3_4_1_measurement_integrity.py::test_p0_per_request_budget_admission_concurrency_and_timeout_retention`.

## Verified Hard Caps
- Global `max_model_calls`, `max_input_tokens`, `max_output_tokens`, `max_total_tokens`, `max_cost_usd`.
- Concurrency `max_concurrent_requests` (thread-safe `threading.Lock`, verified under 5-thread concurrent race).
- Rate limit `max_rpm` (60s sliding window).
- Per-task `per_task_max_calls`, `per_task_max_cost_usd`.
- Retry `retry_cap` (blocks excess retries BEFORE dispatch).
- Unknown/timeout `unresolved_reservation_usd` retention (never refunded as free).
- Operator sign-off gate: `approved_by_operator=True` required for live execution.
