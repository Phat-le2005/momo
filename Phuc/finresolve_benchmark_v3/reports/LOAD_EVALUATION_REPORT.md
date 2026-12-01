# Load Evaluation Report (V3.4.0)

**Module:** `benchmark/load_eval/runner.py`  
**Artifacts:** `artifacts/v34_offline_verification/load_test_results.csv`, `load_test_results.json`, `charts/10_throughput_vs_concurrency.png`, `charts/11_tail_latency_vs_workload.png`, `charts/12_llm_avoidance_rate.png`

## Concurrency Smoke Results (`rule_based`, `mixed` workload, `OFFLINE_DETERMINISTIC`, isolated SQLite)

| Concurrency | Requests | RPS | Completed TPS | Successful TPS | P50 (ms) | P95 (ms) | P99 (ms) | Error Rate | Unnecessary LLM | Correct LLM Avoidance | CPU Delta (s) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 6 | 1.449 | 1.449 | 0.966 | 52.70 | 182.87 | 216.33 | 0.0000 | 0 | 0.6667 | 2.094 |
| 4 | 6 | 2.850 | 2.850 | 1.900 | 161.17 | 183.57 | 187.98 | 0.0000 | 0 | 0.6667 | 2.766 |
| 8 | 6 | 3.077 | 3.077 | 2.051 | 338.27 | 441.58 | 461.63 | 0.0000 | 0 | 0.6667 | 3.219 |

> [!NOTE]
> Live-provider load testing and PostgreSQL high-concurrency sweeps (`16, 32`) are separated from offline deterministic simulator smoke; mocked/deterministic speed is NEVER used to claim live LLM throughput.
