# PARALLEL RUNTIME BASELINE REPORT — PROMPT 17.0.1

## 1. Repository Branch Audit

Verified against remote `origin` during Prompt 17.0.1 preflight:

| Branch | Commit SHA | Status |
|---|---|---|
| `origin/main` | `bc40d7e6ee516131639e7c29c3caedbc9727d227` | Current production/integration baseline (sequential `BoundedAgentRuntime`) |
| `research/prompt17-0-baseline-audit` | `b9c256f85605d6a92ee25ffeed25c551b9b44f1c` (+ 17.0.1 commits) | Active benchmark branch (branched from `origin/main`, does **not** include B1 parallel runtime) |
| `origin/research/b1-parallel-tool-calling` | `70bef38aee9ce1ac80927288cca2667917844942` | Separate B1 research branch (untouched per constraints) |
| `origin/research/b1-main-integration` | `78be43c8afbb40274cdcd025bf7faa33dc483750` | Separate B1 main-integration branch (untouched per constraints) |

## 2. Parallel Mode Baseline Status

- **Mode `single_agent_parallel_llm`:** `NOT_INTEGRATED_ON_BRANCH`
- Per Prompt 17.0.1 scope rules, this branch does **not** merge `research/b1-parallel-tool-calling` or `research/b1-main-integration` into `research/prompt17-0-baseline-audit` or `main`, and does not fabricate parallel speedup metrics.
- **Implication for Prompt 17.1+:** Once the B1 parallel read-tool runtime is integrated onto `main` (or evaluated in a dedicated comparative run using this exact Prompt 17.0.1 harness), the same 24-scenario corpus, Oracle v2, `RuntimeExecutionContext` token accounting, and `time.perf_counter_ns()` latency instrumentation will provide an apples-to-apples comparison against the sequential baseline recorded here.
- **Motivating Evidence from Live LLM Baseline:** In `LIVE_LLM_BASELINE_REPORT.md`, sequential `single_agent_llm` on `gemini-3.6-flash` hit `10/10` timeouts under the `30.0s` wall-time budget due to ~15–22.5s per sequential LLM call, quantitatively demonstrating why parallel read-tool execution is a top priority for Prompt 17.1+.
