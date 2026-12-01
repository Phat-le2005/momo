# Known Limitations — FinResolve Benchmark V3.4.0

1. **Live LLM Provider Runs Not Executed:** Live Gemini runs for Arms B/C/D and `AB-03`/`AB-10` remain `NOT_RUN_LIVE_MODEL_AUTHORIZATION_REQUIRED`. Mock-provider smokes (`MOCK_PROVIDER`) verify runtime invocation, B1 scheduling, spans, and cost reconciliation — NEVER live LLM reasoning quality.
2. **G7 Acceptance Rollups (`8/12 BLOCKED`):** `BASE-03`, `BASE-04`, `BASE-06`, `BASE-07`, `BASE-08`, `BASE-10`, `BASE-11` remain blocked on `main` (`2807aec`), blocking `AB-04`, `AB-05`, `AB-06`, `AB-09` and full Arm E execution.
3. **Specialized Multi-Agent Scope (`FINANCE_ONLY`):** Only `finance_agent` runs through `IndependentAgentRuntime` on `main` (`2807aec`); `operations_agent`, `risk_agent`, `support_agent` are `EXPERIMENTAL`, and `critic_agent`, `recovery_agent`, `supervisor_agent` are `DISABLED`.
4. **PostgreSQL / Docker E3 Blocked:** Docker daemon is not installed on this Windows host; SQLite is never used to claim PostgreSQL concurrent-lease verification.
5. **Process-Level CPU/RAM Scope:** `sample_process_resources()` measures CPU/RAM at shared Python process scope (`PROCESS_LEVEL_SHARED`); `rss_mb` may be `null` on restricted Windows ctypes environments without `psutil`.
6. **4/14 Charts `NOT_RUN`:** `06_cost_breakdown_system`, `08_accuracy_cost_pareto`, `09_accuracy_latency_pareto`, and `13_evidence_reuse_reads` remain `NOT_RUN` until live pilot and G7 `BASE-06` are unblocked.
