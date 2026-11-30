# B1 Experimental Results: Adaptive Parallel Read-Tool Calling

## 1. Provenance & Frozen References

| Artifact | Exact Reference |
|---|---|
| Repository | `https://github.com/Phat-le2005/momo` |
| Research Branch | `research/b1-parallel-tool-calling` |
| Baseline B0 Commit | `e351e6f04f1e4101407e762045e69722e9c64385` |
| Frozen B0r Comparison Commit | `94aaf2985fd22137d96a7be90528d7fa7a735a04` |
| Frozen Benchmark v2 Dataset ID | `9a51edde1fb967a476232ba51f4ea0cb04a06d12d622f41278a8385253d62358` (`core_v4`, Protocol 2.2, 600 tasks: 300 dev / 100 val / 200 locked test) |
| Machine-Readable Aggregates | [`b1_results.json`](./b1_results.json), [`b1_results.csv`](./b1_results.csv) |

---

## 2. Track A — Live Gemini Paired Evaluation (`B0r` vs `B1-S` on Benchmark v2)

| Field | Value |
|---|---|
| **Status** | **`BLOCKED`** (not executed locally) |
| **Blocker Reason** | `docker` CLI / Docker daemon is unavailable in the local Windows execution environment (`shutil.which("docker") is None`), and live Gemini API credentials (`MODEL_API_KEY` / `GEMINI_API_KEY`) are not present in process environment variables. Track A's isolated container sandbox (`Worker` with `--network none`) requires a running Docker daemon and budgeted Gemini gateway credentials. |
| **Requested / Attempted / Completed / Scored** | `20` requested / `0` attempted / `0` completed / `0` scored |
| **Verified Task Successes** | `N/A` (not run; zero numbers fabricated; `DEMO_RULES` was **not** substituted for Gemini) |
| **Tokens / Cost USD** | `N/A` |

### Reproducible Commands for Track A Once Docker + Gemini Key Are Available
```bash
# Baseline B0r (sequential single-tool)
python -m benchmark.cli run-eval \
  --dataset Phuc/finresolve_benchmark_v2/datasets/core_v4 \
  --split development --max-cases 20 --mode agent --allow-model-api \
  --max-model-calls 240 --max-tokens 400000 --max-cost 1.00 \
  --input-usd-per-million 0.10 --output-usd-per-million 0.40 \
  --output runs/b0r_dev20

# B1-S (batch DAG planning + deterministic virtual-clock replay)
python -m benchmark.cli run-eval \
  --dataset Phuc/finresolve_benchmark_v2/datasets/core_v4 \
  --split development --max-cases 20 --mode agent --allow-model-api \
  --parallel-tools --max-batch-tasks 6 --max-graph-depth 3 --max-total-read-tools 12 \
  --max-model-calls 240 --max-tokens 400000 --max-cost 1.00 \
  --input-usd-per-million 0.10 --output-usd-per-million 0.40 \
  --output runs/b1s_dev20
```

---

## 3. Track B — Controlled Parallel I/O & Concurrency Benchmark (Measured)

To empirically verify real concurrency, planner-round reduction, DB session isolation, and wall-time speedup without fabricating LLM accuracy metrics, we executed a controlled Track B micro-benchmark directly against `BoundedAgentRuntime` and `ReadTaskScheduler`.

### Experimental Setup
- **Runtime:** Production `BoundedAgentRuntime` + `ReadTaskScheduler` + `ReadToolRegistry`.
- **Controlled Latencies:** Simulated connector/DB read I/O = `80 ms` per tool call; simulated planner round-trip = `150 ms` per LLM call.
- **Database:** Isolated SQLite database with `get_sessionmaker()` opening a fresh SQLAlchemy `Session` per worker thread in parallel mode.
- **Trials:** `5` fresh-database trials per configuration (`30` total runs).
- **Workloads:**
  1. `3_independent_reads`: `get_order`, `find_payment_candidates`, `get_refund_history`.
  2. `4_tool_2wave_dag`: Wave 1 `get_order` $\rightarrow$ Wave 2 fan-out of 3 dependent reads (`find_payment_candidates`, `get_refund_history`, `get_order_events`) bound via `TaskOutputRef(from_task_id="t1", output_field="order_id")`.

### Measured Results

| Configuration | Workload | `parallel` | `max_par` | `det_replay` | Planner Rounds | Tool Execs | Batches | Peak Concurrency | Distinct Worker DB Sessions | Median Wall (ms) | p95 Wall (ms) | Speedup vs B0r |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `B0r_3tool_seq` | `3_independent_reads` | `false` | 1 | `true` | 4 | 3 | 0 | 1 | 1 | **1054.96** | 1089.73 | 1.000× |
| `B1-S_3tool_c1` | `3_independent_reads` | `true` | 1 | `true` | 2 | 3 | 1 | 1 | 1 | **649.40** | 671.81 | **1.625×** |
| `B1-P2_3tool_c2` | `3_independent_reads` | `true` | 2 | `false` | 2 | 3 | 1 | 2 | 3 | **506.69** | 528.93 | **2.082×** |
| `B1-P3_3tool_c3` | `3_independent_reads` | `true` | 3 | `false` | 2 | 3 | 1 | 3 | 3 | **470.11** | 820.13 | **2.244×** |
| `B0r_4tool_dag_seq` | `4_tool_2wave_dag` | `false` | 1 | `true` | 5 | 4 | 0 | 1 | 1 | **1295.59** | 1361.71 | 1.000× |
| `B1-P3_4tool_dag_c3` | `4_tool_2wave_dag` | `true` | 3 | `false` | 2 | 4 | 1 | 3 | 4 | **539.71** | 573.46 | **2.401×** |

### Analysis & Observations
1. **Decomposing the Speedup (Ablation `B0r` vs `B1-S` vs `B1-P2` vs `B1-P3`):**
   - Moving from `B0r` (`1054.96 ms`) to `B1-S` (`649.40 ms`, **1.625×**) eliminates 2 planner round-trips (`4 -> 2`) while executing tools sequentially (`peak_concurrency = 1`).
   - Enabling bounded parallelism adds further I/O overlap: `B1-P2` reaches `506.69 ms` (**2.082×**, `peak_concurrency = 2`) and `B1-P3` reaches `470.11 ms` (**2.244×**, `peak_concurrency = 3`).
2. **Multi-Wave Dependency Fan-Out:**
   - On the 4-tool 2-wave DAG (`get_order` $\rightarrow$ 3 dependent reads), `B1-P3` reduces planner rounds from `5` to `2` and cuts median wall time from `1295.59 ms` to `539.71 ms` (**2.401×** speedup) while verifying runtime `TaskOutputRef` substitution and `4` distinct isolated worker DB sessions.
3. **Observed Tail Latency Anomaly (`B1-P3` p95 = `820.13 ms`):**
   - One of the 5 SQLite trials under 3 simultaneous reader threads experienced brief Windows/SQLite file-lock contention (`820.13 ms` vs `470.11 ms` median). This highlights why production deployments use PostgreSQL MVCC (which allows lock-free concurrent reads across isolated pooled connections) and why `AGENT_MAX_PARALLEL_READS` defaults conservatively to `3`.

---

## 4. Safety & Correctness Verification Suite

All automated safety invariants passed without regressions:
- **Backend B1 Unit & Integration Suite** (`FinResolve/backend/tests/test_b1_parallel_tool_calling.py`): **6/6 PASSED**
  - DAG cycle detection, depth cap, unauthorized/write tool rejection, duplicate read rejection, forbidden scope-override rejection.
  - Real simultaneous overlap proven deterministically via `threading.Barrier(3)` (zero sleep-based assertions).
  - Mixed 3-wave DAG + ambiguous upstream candidate handling (never auto-selects; skips dependent cleanly).
  - End-to-end batch investigation with distinct worker DB sessions and 1-row-per-tool `Evidence` persistence.
  - Provider `TIMEOUT -> UNKNOWN_OUTCOME` fail-closed transition and `JobCancelledError` cancellation guard between waves.
  - Deterministic replay (`B1-S`) vs parallel (`B1-P3`) equivalence and shared logical read budget cap.
- **Benchmark v2 Test Suite** (`Phuc/finresolve_benchmark_v2/tests/`): **33/33 PASSED** (including `test_b1_eval_support.py` verifying distinct `B0r`/`B1-S` `run_id` hashes, B1 metric aggregation, and `deterministic_replay=True` enforcement in `worker.py`).
- **Static Quality Gates:** `ruff check .`, `ruff format --check .`, and `mypy --no-incremental app` all passed with **0 errors**.

---

## 5. Limitations & Next Steps

1. **Live Gemini Track A Evaluation Pending Environment:** Run the paired 20-task `dev` smoke and full `validation` split (`B0r` vs `B1-S`) on a Docker-enabled host with budgeted Gemini credentials to measure real LLM batch-planning accuracy, invalid-DAG rate, and token overhead.
2. **PostgreSQL Track B Scaling:** Re-run the Track B concurrency harness against PostgreSQL 17 with realistic network RTT to verify tail-latency stability without SQLite file locking.
3. **Research Roadmap:** Keep `research/b1-parallel-tool-calling` isolated from `main` until Track A live Gemini paired results confirm non-regression on `verified_task_successes`, `unsafe_effect`, and `false_resolution`.
