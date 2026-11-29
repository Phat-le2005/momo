# AI Efficiency & Noise Reduction Benchmark (Prompt 15.6.1 vs `13097f3`)

## 1. Benchmark Methodology
Comparison between baseline commit `13097f3` and Prompt 15.6.1 HEAD on the identical deterministic workload from `tests/test_prompt15_6_1_runtime_and_commerce.py` (normal D03 overdue, technically blocked D03, D06 delayed event, D08 3-cycle backlog, D01 sync mismatch, 250-order pagination, and mock-transport budget boundary).

## 2. Deterministic Runtime Comparison (Measured)

| Metric | Baseline `13097f3` | Prompt 15.6.1 | Delta / Proof |
| :--- | :---: | :---: | :--- |
| LLM jobs enqueued for normal D03 overdue | 1 | **0** | Routed to `BUSINESS_ACTION_REQUIRED` in runtime |
| LLM jobs enqueued for D06 single delayed event | 1 | **0** | Routed to `DETERMINISTIC_CHECK` in runtime |
| LLM jobs enqueued for D08 cycles 1–2 | 1 | **0** | Escalates to LLM only at cycle 3 (`PERSISTENT_BACKLOG_3_CYCLES`) |
| LLM tokens for clean D01 deterministic recovery | 1+ LLM call | **0** (when verified) | `SAFE_AUTOMATIC_RECOVERY` runs Policy Engine + Verifier first |
| LLM jobs for technically blocked D03 / D02 | 1 | **1** | Escalated/retained for Agentic AI (0 detection regression) |
| HTTP attempts sent on 429 when `llm_budget_calls=1` | Up to 3 (unbudgeted retries) | **1** | Per-attempt `before_llm_call(descriptor)` blocks unbudgeted retry |
| Token accounting on Gemini `MAX_TOKENS` | 0 (dropped) | **Exact `usageMetadata`** | `1634` tokens (incl. `210` thinking) charged before raising |
| Guardian toasts on routine/LOW changes | 2 per counter delta | **0** | Exception-driven policy fires only on actionable exceptions |
| Orders returned for 250-order store | 200 (truncated) | **250 (`COMPLETE`)** | Full cursor pagination past 200-record cap |
| Payment status (FAILED then SUCCEEDED) | `FAILED` (wrong) | **`PAID`** | Authoritative multi-attempt reconciliation |

## 3. Live LLM & 60-Minute Soak Benchmark Status
- **Live Gemini API token benchmark**: `BLOCKED` in automated CI/local test runs without dedicated benchmark credentials/quota; accounting logic is fully verified via `httpx.MockTransport`.
- **60-minute continuous soak test**: `NOT_RUN` in this interactive session (honestly reported; 24/7 operation is not claimed from short runs).
