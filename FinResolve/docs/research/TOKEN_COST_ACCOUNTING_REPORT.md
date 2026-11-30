# TOKEN & COST ACCOUNTING REPORT — PROMPT 17.0.1

## 1. Accounting Architecture

Prompt 17.0.1 replaces coarse/zero token reporting with per-provider-invocation accounting wired directly into `RuntimeExecutionContext.record_llm_outcome`:

1. **Versioned Pricing Manifest (`PRICING_MANIFEST` -> `artifacts/prompt17_0_1/pricing_manifest.json`):** Maps `(provider, model_name)` to USD per 1M input, output, and thinking tokens.
2. **Invocation Capture (`llm_invocations.jsonl`):** Every provider call emits `provider`, `model_name`, `succeeded`, `timed_out`, `is_fallback`, `prompt_tokens`, `completion_tokens`, `thinking_tokens`, `total_tokens`, `tokens_unknown`, `output_truncated`, `failure_category`, `error_summary`, `estimated_cost_usd`, and `usage_completeness`.
3. **Usage Completeness Classification:**
   - `EXACT`: Provider returned prompt + completion tokens and pricing manifest entry exists.
   - `PARTIAL`: Provider returned partial metadata or rejected call without usage.
   - `UNKNOWN`: Timeout or missing token metadata (`tokens_unknown=true`).
4. **No Silent Zero Fabrication:** If a mode uses `DeterministicDemoAdapter` (zero live LLM calls) or has incomplete/unknown invocations, `total_llm_cost_usd` and `cost_per_incident_usd` are reported as `null` (`NOT_APPLICABLE` for `cost_per_verified_recovery_usd` when `verified_recoveries == 0`), never fabricated as `\$0.00`.

## 2. Observed Live Gemini Accounting (`live_llm/llm_invocations.jsonl`)

Across 27 `gemini-3.6-flash` invocations on the development split:

| Completeness | Invocations | Prompt Tokens | Completion Tokens | Total Tokens | Estimated Cost (USD) |
|---|---:|---:|---:|---:|---:|
| `EXACT` | 3 | 6,454 | 823 | 7,531 | `\$0.0014619` |
| `PARTIAL` | 7 | `null` | `null` | `null` | `null` |
| `UNKNOWN` | 17 | `null` | `null` | `null` | `null` |

- **Observed per-step average (succeeded calls):** `2,151` prompt tokens + `274` completion tokens (`~2,510` total tokens), costing `~\$0.000487` per single LLM planning step.
- **Unattributed token delta:** `7,531 - (6,454 + 823) = 254` tokens (~85 tokens/call) where `gemini-3.6-flash` returned `totalTokenCount` > `prompt + candidates` while `thinking_tokens` was `null`. Prompt 17.1+ should track `total - (prompt + completion)` explicitly as `unattributed_thinking_tokens`.
- **Unit Test Coverage:** Verified in `tests/test_prompt17_benchmark.py::test_token_cost_accounting_and_run_status_separation`.
