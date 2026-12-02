# Prompt 23.0 — Remaining Limitations

1. **Non-Executable Catalog Slice:** 318/728 catalog tasks are honestly excluded by preflight (`244` `UNSUPPORTED_CAPABILITY`, `44` opaque holdouts without private evaluator contract, `30` `BLOCKED_RUNTIME_ADAPTER`).
2. **CARO Local Commerce Fixture:** `Suite F (CARO J-B)` executes the real FinResolve Supervisor + `investigate_candidates()` + live Gemini Gateway + `ReadTaskScheduler` + PostgreSQL `CaseEvent` pipeline against a local HTTP commerce fixture (`MockTransport`).
3. **Free-Tier Provider Volatility:** Transient Google AI Studio HTTP 503 bursts cause occasional `UNKNOWN_USAGE` requests; all failures degrade safely with 0 crashes and 0 unsafe mutations.
4. **Template Sharing in V2 Splits:** While `Suite E` uses strictly unopened `locked_test` worlds, several V2 template families appear in both development and locked_test; reported transparently in `DATASET_EDA_REPORT.md`.
