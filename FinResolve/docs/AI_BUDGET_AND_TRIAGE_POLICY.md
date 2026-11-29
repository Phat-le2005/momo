# AI Budget & Triage Policy (Prompt 15.6)

## 1. Root Cause of 40,448 / 40,000 Token Overshoot Fixed
Previously, `supervisor/service.py` used:
```python
CONSERVATIVE_LLM_TOKEN_RESERVATION = 1000
reserve_tok = min(CONSERVATIVE_LLM_TOKEN_RESERVATION, max(1, remaining_tokens))
```
When only ~500 tokens remained, the supervisor clamped the reservation down to 500 and still dispatched a multi-thousand-token Gemini call with no `maxOutputTokens` cap.

## 2. Hardened Pre-Call Reservation & Output Limits
- `estimate_llm_request_tokens(prompt_chars, output_allowance=1024, safety_margin=256)` enforces a minimum reservation of `1500` tokens.
- If `remaining_tokens < required_tokens`, reservation **fails closed** (`BudgetExhaustedError`), marks `llm_execution_state = BUDGET_EXHAUSTED`, and never dispatches the provider request.
- `LLMModelAdapter._call_gemini()` sets `generationConfig.maxOutputTokens = 1024`, rejects `finishReason == "MAX_TOKENS"` truncated JSON, and includes `thoughtsTokenCount` in total token accounting.

## 3. Triage Matrix (`app/incidents/triage.py`)
| Detector / Anomaly | Triage Route | Uses LLM? | Escalation Condition |
|---|---|---|---|
| `D03` (Order Stalled) | `BUSINESS_ACTION_REQUIRED` | No (default) | Technical block or payment/inventory conflict |
| `D06` (Missing Event) | `DETERMINISTIC_CHECK` | No | Repeated unrecoverable delivery loss |
| `D08` (Operational Backlog) | `DETERMINISTIC_CHECK` | No | Sustained multi-tick escalation |
| `D01` (Payment Sync Mismatch) | `SAFE_AUTOMATIC_RECOVERY` | No (default) | Recovery denied, failed, or `UNKNOWN_OUTCOME` |
| `D02`, `D04`, `D05`, `D07`, `CLAIM_VERIF`, `OPEN_STAT`, `OPEN_MV`, `UNKNOWN` | `LLM_INVESTIGATION_REQUIRED` | **Yes** | Policy escalation to human manager |
