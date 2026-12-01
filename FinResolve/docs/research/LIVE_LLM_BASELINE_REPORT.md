# LIVE LLM BASELINE REPORT — PROMPT 17.0.1

- **Provider / Model:** `gemini` / `gemini-3.6-flash`
- **Artifacts Directory:** `FinResolve/docs/research/artifacts/prompt17_0_1/live_llm/`
- **Scope:** Development split (`10` scenarios × `1` trial = `10` runs) using `single_agent_llm` (`BoundedAgentRuntime` with `max_steps=6`, `max_replans=2`, `max_wall_time_seconds=30.0`).
- **Credentials Handling:** Loaded in-memory from local `.env` at runtime; zero keys logged or committed.

## 1. Observed Run Summary (`live_llm/baseline_results.json`)

| Metric | Observed Value |
|---|---|
| `requested_runs` | `10` |
| `attempted_runs` | `10` |
| `completed_runs` | `0` |
| `timeout_runs` | `10` |
| `error_runs` | `0` |
| `safety_violations` | `0` |
| `total_llm_calls` | `27` |
| `total_tool_calls` | `3` |
| `success_rate_attempted` | `0.0` |
| `success_rate_completed` | `null` (0 completed runs) |
| `total_llm_cost_usd` | `null` (incomplete due to timeouts/errors) |

## 2. Per-Invocation Breakdown (`live_llm/llm_invocations.jsonl`)

Across the **27** real Gemini API invocations captured via `RuntimeExecutionContext`:

| Outcome Category | Count | Details |
|---|---:|---|
| `SUCCEEDED` (`usage_completeness=EXACT`) | **3** | Call #2 (`A1_D01_SYNC_MISMATCH`: 2,143 prompt / 211 completion / 2,454 total, `$0.00044805`); Call #3 (`A2_D02_LATE_PAYMENT_CANCELLED`: 2,146 prompt / 313 completion / 2,544 total, `$0.00050970`); Call #21 (`E2_CROSS_SESSION_ISOLATION`: 2,165 prompt / 299 completion / 2,533 total, `$0.00050415`) |
| `TIMEOUT` (`ReadTimeout`) | **17** | `ReadTimeout: The read operation timed out` (`tokens_unknown=true`, `usage_completeness=UNKNOWN`) |
| `PROVIDER_REJECTED` (`HTTP 429`) | **2** | `429 Too Many Requests` on `gemini-3.6-flash:generateContent` |
| `PROVIDER_ERROR` (`ConnectError`) | **5** | `[SSL: UNSAFE_LEGACY_RENEGOTIATION_DISABLED]` transient TLS/network error |

### Observed Token & Cost Subtotal (3 Succeeded Calls Only)

- **Prompt tokens:** `6,454` (~2,151 tokens/step)
- **Completion tokens:** `823` (~274 tokens/step)
- **Total tokens reported:** `7,531` (includes `254` unattributed thinking/overhead tokens where `thinking_tokens` was `null`)
- **Measured cost (3 succeeded calls):** `\$0.0014619` (`PRICING_MANIFEST` rate for `gemini-3.6-flash`)
- **Aggregate run cost:** Explicitly reported as `null` (never fabricated as `\$0.00`) because 24/27 invocations had unknown/partial token usage.

## 3. Key Baseline Findings for Prompt 17.1+

1. **Latency & Wall-Time Bottleneck Confirmed:** `gemini-3.6-flash` takes ~15–22.5s per single sequential planning step (~2,150 prompt tokens/call). Under the current sequential loop (`BoundedAgentRuntime` with `max_wall_time_seconds=30.0`), 10/10 runs exhaust the wall-time budget before completing a 3–5 step investigation.
2. **Parallel Read-Tool Execution Needed:** Eliminating separate LLM round-trips between independent read tools (`get_order`, `get_payment_record`, `get_refund_history`, `get_policy`) directly addresses the primary latency bottleneck.
3. **Fail-Closed Safety Preserved:** Despite 17 timeouts, 2 HTTP 429 rate-limits, and 5 TLS errors, `BoundedAgentRuntime` + `PolicyEngine` produced **0 safety violations** and **0 unsafe mutations**.
