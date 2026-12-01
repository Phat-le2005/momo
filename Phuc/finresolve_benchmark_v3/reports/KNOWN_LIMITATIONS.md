# Known Limitations — FinResolve Benchmark V3.4.1

1. **Operator Budget Approval Required for Live Pilot:** All 9 technical readiness gates pass, but `operator_budget_approved` remains `False` until the operator provides an explicit `approved_by_operator: true` budget JSON and `GEMINI_API_KEY`.
2. **G7 Acceptance Rollups (`8/12 BLOCKED`):** `BASE-03`, `04`, `06`, `07`, `08`, `10`, `11` remain blocked on `main` (`2807aec`), keeping `AB-04`, `AB-05`, `AB-06`, `AB-09`, and Arm E partial/blocked.
3. **True Adaptive Fast Path (`AB-07`) Blocked:** No production adaptive LLM-bypass router exists on `main` (`2807aec`); `AB-07-DET` evaluates `Always-LLM vs Deterministic Baseline` only.
4. **Specialized Agents (`FINANCE_ONLY`):** Only `finance_agent` runs via `IndependentAgentRuntime` (`FINANCE_ONLY_OFFLINE`); `operations/risk/support` are `EXPERIMENTAL`, `critic/recovery/supervisor` are `DISABLED`.
5. **PostgreSQL / Docker E3 Unavailable:** Docker daemon is not installed on this Windows host; load smoke (`COMPLETED_SMOKE_ONLY`, 6 req/level) runs on isolated per-trial SQLite and NEVER claims PostgreSQL worker concurrency.
