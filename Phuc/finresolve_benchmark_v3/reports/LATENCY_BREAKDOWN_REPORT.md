# Latency Breakdown Report (V3.4.0)

**Module:** `benchmark/profiling/spans.py::compute_latency_breakdown`  
**Artifacts:** `artifacts/v34_offline_verification/latency_breakdown.csv`, `execution_spans.jsonl`, `charts/05_latency_breakdown_system.png`

## 1. Measurement Methodology
- Uses in-process monotonic clock (`time.perf_counter_ns()`) for every span.
- Strictly excludes `world_setup` and `case_intake` from AI end-to-end latency (`setup_excluded_ms` reported separately).
- Computes **inclusive**, **exclusive** (subtracting merged direct child intervals), **critical-path**, **parallel overlap**, and **queue overhead** latencies — NEVER summing overlapping parallel spans into end-to-end latency (verified by `test_telemetry_parallel_overlap_exclusion_and_cost_ledger_reconciliation`).
- Cross-process correlation uses `trace_id` / `parent_span_id` with explicit clock-alignment limitation notes.
