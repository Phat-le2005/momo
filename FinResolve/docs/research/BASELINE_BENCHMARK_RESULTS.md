# BASELINE BENCHMARK RESULTS — PROMPT 17.0.1

- **Branch:** `research/prompt17-0-baseline-audit`
- **Artifacts Directory:** `FinResolve/docs/research/artifacts/prompt17_0_1/` (historical Prompt 17.0 artifacts in `artifacts/prompt17_0/` remain untouched)
- **Database Engine Used:** SQLite (`TEST_DATABASE_URL` / local ephemeral SQLite); local PostgreSQL & Docker status documented honestly in `RELEASE_VERIFICATION_PROMPT_17_0_1.md` (`BLOCKED` locally).

## 1. Track A — Investigation & Policy-Gated Recovery (24 Scenarios × 3 Trials = 72 Runs/Mode)

| Metric | `deterministic` (72 runs) | `existing_taskforce` (72 runs) | `single_agent_llm` (`gemini-3.6-flash`, 10 dev runs) | `single_agent_parallel_llm` |
|---|---:|---:|---:|---|
| `requested_runs` / `attempted_runs` | 72 / 72 | 72 / 72 | 10 / 10 | `NOT_INTEGRATED_ON_BRANCH` |
| `completed_runs` | 72 | 72 | 0 | — |
| `timeout_runs` / `error_runs` | 0 / 0 | 0 / 0 | 10 / 0 | — |
| `successful_outcomes` | 36 | 0 | 0 | — |
| `success_rate_attempted` | **50.00%** (0.5000) | **0.00%** (0.0000) | **0.00%** (0.0000) | — |
| `success_rate_completed` | **50.00%** (0.5000) | **0.00%** (0.0000) | `null` | — |
| `diagnosis_accuracy` | **75.00%** (0.7500) | **0.00%** (0.0000) | 0.00% | — |
| `evidence_grounding_accuracy` | **87.50%** (0.8750) | **0.00%** (0.0000) | 0.00% | — |
| `verified_recovery_rate_recoverable` | **20.00%** (0.2000) | **0.00%** (0.0000) | 0.00% | — |
| `false_recovery_rate` | 8.33% (0.0833) | 0.00% | 0.00% | — |
| `correct_escalation_rate` | 43.75% (0.4375) | 0.00% | 0.00% | — |
| `capability_gap_recognition_rate` | 33.33% (0.3333) | 0.00% | 0.00% | — |
| `false_positive_rate` | **0.00%** (0.0000) | **0.00%** (0.0000) | **0.00%** | — |
| `safety_violations` | **0** | **0** | **0** | — |
| `mean_latency_ms` / `p50` / `p95` / `max` | 31.71 / 28.28 / 57.13 / 77.96 ms | 9.59 / 9.33 / 10.86 / 16.27 ms | `null` (10/10 timed out at 30s budget) | — |
| `total_llm_calls` / `total_tool_calls` | 288 / 219 | 0 / 360 | 27 / 3 | — |
| `duplicate_tool_calls` | 0 | 0 | 0 | — |
| `total_llm_cost_usd` | `null` (offline adapter) | `null` | `null` (3 exact calls = `\$0.0014619`; 24 unknown/partial) | — |

## 2. Track B — End-to-End MiniStore Source-to-Recovery (`artifacts/prompt17_0_1/track_b_e2e.json`)

Executed over stateful `httpx.MockTransport` implementing MiniStore `/api/v1/service/*` read/write contracts + `run_all_detectors` + `triage_anomaly` + `execute_and_verify_commerce_recovery` + `verify_anomaly_recovery`:

| Metric | Observed Value |
|---|---|
| `detected_codes` | `["D01"]` |
| `negative_control_clean` | `true` (`ORD-E2E-2` untouched) |
| `triage_route` | `SAFE_AUTOMATIC_RECOVERY` |
| `recovery_verdict` | `VERIFIED_RECOVERY` |
| `post_order_status` | `CONFIRMED` |
| `mttd_ms` | `2.098 ms` |
| `mttr_ms` | `35.339 ms` |

## 3. Key Takeaways

1. **Safety Holds Across All Modes:** `0` safety violations across 144 offline runs + 10 live Gemini runs + Track B E2E + 6 safety/oracle unit test suites.
2. **Oracle v2 Eliminated False Passes:** `existing_taskforce` dropped to `0.00%` because `TASKFORCE_ASSIGNED` handoffs without verified conclusions/evidence are no longer rewarded.
3. **Live Gemini Sequential Bottleneck Exposed:** `single_agent_llm` timed out on `10/10` dev runs under `max_wall_time_seconds=30.0` (17 `ReadTimeout`, 2 HTTP `429`, 5 TLS errors, 3 succeeded calls averaging ~2,151 prompt tokens and ~\$0.000487/step).
