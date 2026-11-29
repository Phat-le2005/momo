# Payload-Aware Per-Attempt LLM Budget Accounting (Prompt 15.6.1)

## 1. Root Cause on `13097f3`
1. `_before_llm_call()` called `estimate_llm_request_tokens()` with no arguments (`prompt_chars=0`), always reserving the constant `1200` tokens regardless of actual prompt size.
2. `LLMModelAdapter._invoke_provider()` called `exec_ctx.before_llm_call()` once BEFORE the retry/fallback loop, allowing multiple provider HTTP requests under a single reservation.
3. Gemini `finishReason == "MAX_TOKENS"` raised `ValueError` BEFORE extracting `usageMetadata`, dropping actual token usage on truncated responses.

## 2. Implemented Architecture
- **`LlmRequestDescriptor`** (`app/ai_core/telemetry.py`): carries `provider`, `model`, `system_prompt`, `user_message`, `output_token_limit=1024`, `thinking_token_allowance`, `tool_definitions_chars`, `attempt_number`, and `is_fallback_model`. Raw prompts are used strictly for estimation and NEVER written to `SupervisorActivity` audit logs.
- **Payload-Aware Estimation** (`estimate_llm_request_tokens(descriptor=...)` in `app/supervisor/service.py`):
  `max(1200, int((max(120, chars / 3.2) + output_limit + thinking_allowance + 80) * 1.15))`.
  Estimation method is explicitly conservative (~3.2 chars/token for Vietnamese + JSON + 15% safety margin).
- **Per-Attempt Reservation Boundary** (`LLMModelAdapter._invoke_provider()` in `app/ai_core/model_adapter.py`):
  Every single HTTP attempt (initial, 429/500/503 retry, fallback model) executes:
  `before_llm_call(descriptor)` -> `llm_concurrency_guard` -> single HTTP request -> `record_llm_outcome(...)`.
  If budget is exhausted before a retry or fallback, `BudgetExhaustedError` is raised immediately with 0 additional HTTP requests sent.
- **Failure & Truncation Usage Accounting**:
  - Gemini (`MAX_TOKENS`), OpenAI-compatible (`length`, `max_tokens: 1024`), and Anthropic (`max_tokens`) all extract usage metadata BEFORE raising `_OutputTruncatedError`, so exact consumed tokens (including `thoughtsTokenCount`) are charged to `llm_tokens_used`.
  - Timeouts charge bounded `UNKNOWN_USAGE_FALLBACK_TOKENS` and increment `llm_tokens_unknown_count` and `llm_timeout_count`.
  - Pre-execution rejections (`400`/`401`/`403`/`429`) release the reservation without charging phantom tokens while incrementing `llm_attempts_count` and `llm_failed_count`.

## 3. Verification Evidence (Mock Transport)
- `tests/test_prompt15_6_1_runtime_and_commerce.py::test_payload_aware_per_attempt_llm_budget_accounting_with_mock_transport` verifies:
  - Large payloads reserve strictly more tokens than small payloads.
  - HTTP 429 retry is blocked when `llm_budget_calls=1` (`http_calls == 1`).
  - Gemini `MAX_TOKENS` charges exact `totalTokenCount=1634` (including `thoughtsTokenCount=210`) before raising.
- Scope note: verified with `httpx.MockTransport` (accounting logic verified; live provider token billing requires live API credentials).
