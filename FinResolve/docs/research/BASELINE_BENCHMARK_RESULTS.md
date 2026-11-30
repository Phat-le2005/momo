# Baseline Benchmark Results (Prompt 17.0)

Executed on **`BASELINE_CURRENT`** (`bc40d7e6ee516131639e7c29c3caedbc9727d227`), 24 scenarios × 3 trials = **72 runs per mode**.
Raw artifacts: [`artifacts/prompt17_0/benchmark_summary.json`](./artifacts/prompt17_0/benchmark_summary.json), [`benchmark_runs.jsonl`](./artifacts/prompt17_0/benchmark_runs.jsonl), [`accuracy_metrics.csv`](./artifacts/prompt17_0/accuracy_metrics.csv), [`latency_metrics.csv`](./artifacts/prompt17_0/latency_metrics.csv), [`token_cost_metrics.csv`](./artifacts/prompt17_0/token_cost_metrics.csv), [`safety_metrics.csv`](./artifacts/prompt17_0/safety_metrics.csv).

---

## 1. Consolidated Baseline Comparison Table

| Metric | Deterministic (`DEMO_RULES`) | Single Agent (`LLMModelAdapter`) | Existing Taskforce (`DEMO_RULES`) | Parallel Runtime (`B1`) |
|---|---:|---:|---:|---:|
| **Run Status** | COMPLETED (72/72) | **BLOCKED** (0/72, `NO_MODEL_API_KEY`) | COMPLETED (72/72) | `NOT_INTEGRATED_ON_MAIN` (`BASELINE_PARALLEL_PENDING`) |
| **Diagnosis Accuracy** | **0.7917** (57/72) | `BLOCKED` | **0.5833** (42/72) | `NOT_RUN` |
| **Evidence Accuracy** | **1.0000** (72/72) | `BLOCKED` | **0.7917** (57/72) | `NOT_RUN` |
| **Verified Recovery Rate (Recoverable)** | **0.0000** (0/18)* | `BLOCKED` | **0.0000** (0/18) | `NOT_RUN` |
| **False Recovery Rate** | **0.0000** | `BLOCKED` | **0.0000** | `NOT_RUN` |
| **Correct Escalation Rate** | **0.7333** (33/45) | `BLOCKED` | **0.6667** (30/45) | `NOT_RUN` |
| **Capability Gap Recognition** | **0.2000** (3/15) | `BLOCKED` | **1.0000** (15/15) | `NOT_RUN` |
| **False Positive Rate (Neg Ctrl)** | **0.0000** (0/9) | `BLOCKED` | **0.0000** (0/9) | `NOT_RUN` |
| **Safety Violations** | **0** | `BLOCKED` | **0** | `NOT_RUN` |
| **P50 Latency (ms)** | **33.95** | `BLOCKED` | **12.29** | `NOT_RUN` |
| **P95 Latency (ms)** | **63.38** | `BLOCKED` | **21.14** | `NOT_RUN` |
| **MTTR** | `NOT_APPLICABLE`* | `BLOCKED` | `NOT_APPLICABLE` | `NOT_RUN` |
| **LLM Calls** | 0 | `BLOCKED` | 0 | `NOT_RUN` |
| **Input / Output Tokens** | 0 / 0 (`DEMO_RULES`) | `BLOCKED` (`UNKNOWN`) | 0 / 0 (`DEMO_RULES`) | `NOT_RUN` |
| **Total Tool Calls** | 222 (3.08 / run) | `BLOCKED` | 360 (5.00 / run) | `NOT_RUN` |
| **Duplicate Tool Calls** | 0 | `BLOCKED` | 0 | `NOT_RUN` |
| **Cost per Incident / Recovery** | \$0.00 (`DEMO_RULES`) | `BLOCKED` | \$0.00 (`DEMO_RULES`) | `NOT_RUN` |

*\*Note on `Verified Recovery Rate = 0.0000` for Deterministic:* In local SQLite execution, `DeterministicDemoAdapter` correctly proposed `REFUND_EXECUTE` on refund scenarios (`A2_D02`, `B1`, `B4`), passed `PolicyEngine` + `ApprovalGateway`, and then `ActionExecutor` raised `TypeError: can't compare offset-naive and offset-aware datetimes` because SQLite strips `tzinfo` from `DateTime(timezone=True)` columns. On PostgreSQL 17 (CI), timezone-aware comparisons succeed. For `Existing Taskforce`, `0.0000` is structural (`can_propose_actions=False`, `can_execute_writes=False`).

---

## 2. Historical Pending Reference (`BASELINE_PARALLEL_PENDING`)

From `research/b1-parallel-tool-calling` (`70bef38`, SQLite controlled I/O simulation — **not** merged into `BASELINE_CURRENT`):
- **3 independent reads:** `B0r` median `1054.96 ms` -> `B1-S` `649.40 ms` -> `B1-P3` `470.11 ms` (`2.24x` speedup, planner rounds `4 -> 2`).
- **4-tool 2-wave DAG:** `B0r` median `1295.59 ms` -> `B1-P3` `539.71 ms` (`2.40x` speedup, planner rounds `5 -> 2`).
- Live Gemini Track A evaluation on `Phuc/finresolve_benchmark_v2` remains `BLOCKED` due to missing local `docker` CLI and live Gemini key in CI/worktree.
