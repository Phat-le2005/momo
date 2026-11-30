# PERFORMANCE BOTTLENECK ANALYSIS — PROMPT 17.0.1

## 1. Measured Latency Distribution (`time.perf_counter_ns()`)

| Mode | Scope | Mean (ms) | P50 (ms) | P95 (ms) | Max (ms) | Tool Calls | LLM Calls |
|---|---|---:|---:|---:|---:|---:|---:|
| `deterministic` | 72 runs (24×3) | 31.71 | 28.28 | 57.13 | 77.96 | 219 | 288 |
| `existing_taskforce` | 72 runs (24×3) | 9.59 | 9.33 | 10.86 | 16.27 | 360 | 0 |
| `single_agent_llm` (`gemini-3.6-flash`) | 10 dev runs | `null` (10/10 timeout @ 30s) | `null` | `null` | `null` | 3 | 27 |
| Track B E2E (MiniStore HTTP mock) | 1 E2E loop | MTTD: 2.098 / MTTR: 35.339 | — | — | — | — | 0 |

## 2. Primary Bottlenecks Identified

1. **Sequential LLM Round-Trips Dominate Wall Time (Critical):**
   - Local DB + read tools + PolicyEngine + ActionExecutor execute in **< 60 ms P95** total.
   - In contrast, a single live `gemini-3.6-flash` call consumes **~15,000–22,500 ms** (measured in preflight and confirmed by 17/27 `ReadTimeout` failures during the 10-run live dev benchmark).
   - Because `BoundedAgentRuntime` calls the LLM sequentially between every read tool (`get_order` -> LLM -> `get_payment_record` -> LLM -> `get_refund_history` -> LLM -> `propose_action`), 3–5 sequential calls cannot fit inside `max_wall_time_seconds=30.0`.
2. **Repeated Prompt Token Overhead (~2,151 prompt tokens/step):**
   - Each sequential planning step re-sends the full system prompt, tool schemas, and accumulated observations (~2,143–2,165 prompt tokens on step 1 alone, growing with every step).
3. **Provider Rate-Limit & Transport Fragility:**
   - Unthrottled retries triggered `HTTP 429 Too Many Requests` (2/27 calls) and transient TLS `ConnectError` (5/27 calls) without adaptive backoff.
4. **Empty Taskforce Handoff (`existing_taskforce`):**
   - Although fast (`9.59 ms` mean), `existing_taskforce` executed 360 tool calls across 72 runs yet achieved `0.00%` Oracle v2 success because it stops at `TASKFORCE_ASSIGNED` without synthesizing verified conclusions or executing policy-gated recovery.

## 3. Priority Engineering Recommendations for Prompt 17.1+

1. **Integrate Dependency-Aware Parallel Read-Tool Execution (B1):** Collapse independent read steps into a single planning turn to cut LLM round-trips and repeated prompt tokens by 50–70%.
2. **Adaptive Per-Call Timeout & Backoff:** Align per-call HTTP timeout + jittered exponential backoff for `429`/transient transport errors with realistic wall-time budgets for reasoning models.
3. **Prompt Compaction & Caching:** Deduplicate static tool schemas and policy text across steps.
4. **Upgrade Taskforce Synthesis:** Require grounded evidence synthesis and verified recovery/escalation conclusions before closing a taskforce handoff.
