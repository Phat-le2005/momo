# Next Phase Handoff — Benchmark V3.4.0 -> Live Pilot & G7 Completion

**Branch:** `research/benchmark-v3-2-agentic-ai-evaluation`  
**Base Main Commit:** `2807aeca8aa0449a6cf4c153bf86fffe432f9932`

## Recommended Next Phase Priorities
1. **Operator-Authorized Stage 3 Live Pilot (`development` split, `k=3`):**
   - Run `python -m benchmark ablation --experiment AB-01 --split development --allow-live-llm` and `AB-03`/`AB-07`/`AB-08`/`AB-10` under `LiveBudgetGuard` caps to populate live Accuracy–Cost & Accuracy–Latency Pareto frontiers (`charts/08_*`, `09_*`).
2. **Unblock G7 Rollups & Remaining Specialized Agents in Product Code:**
   - Enable `operations_agent`, `risk_agent`, `support_agent`, `critic_agent`, and `supervisor_agent` on `FinResolve/backend` and close `BASE-03..BASE-11`, which will automatically unlock `AB-04`, `AB-05`, `AB-06`, `AB-09`, and full Arm E benchmarking.
3. **PostgreSQL / Docker Concurrency Benchmarking (`E3`):**
   - Run `python -m benchmark load-test --concurrency 1,4,8,16,32` against a Dockerized PostgreSQL backend to validate durable job claims, shared read admission, and worker lease contention under high load.
