# Known Limitations — FinResolve Benchmark V3.4.1

1. **Operator Budget Approval Required for Live Pilot:** All 9 technical readiness gates pass, but `operator_budget_approved` remains `False` until the operator provides an explicit `approved_by_operator: true` budget JSON and `GEMINI_API_KEY`.
2. **G7 Acceptance Rollups (`8/12 BLOCKED`):** `BASE-03`, `04`, `06`, `07`, `08`, `10`, `11` remain blocked on `main` (`2807aec`), keeping `AB-04`, `AB-05`, `AB-06`, `AB-09`, and Arm E partial/blocked.
3. **True Adaptive Fast Path (`AB-07`) Blocked:** No production adaptive LLM-bypass router exists on `main` (`2807aec`); `AB-07-DET` evaluates `Always-LLM vs Deterministic Baseline` only.
4. **Specialized Agents (`FINANCE_ONLY`):** Only `finance_agent` runs via `IndependentAgentRuntime` (`FINANCE_ONLY_OFFLINE`); `operations/risk/support` are `EXPERIMENTAL`, `critic/recovery/supervisor` are `DISABLED`.
5. **PostgreSQL / Docker E3 Unavailable:** Docker daemon is not installed on this Windows host; load smoke (`COMPLETED_SMOKE_ONLY`, 6 req/level) runs on isolated per-trial SQLite and NEVER claims PostgreSQL worker concurrency.


---

## V3.5.0 Additions & Residual Limitations (Prompt 18.3)

1. **Offline Mock Wire vs Live Paid LLM:** All V3.5.0 AC-01 and EGCR runs executed through the real PostgreSQL 17.11 Supervisor lifecycle and real `ManagedGeminiAdapter` with an instrumented offline `httpx.MockTransport` (`FREE_ONLY_MOCK_WIRE`, `accounted_cost_usd = 0.0`, `provider_calls_made = 0`). Real model reasoning variance and live Gemini latency/pricing remain gated behind operator approval (`G-05_OPERATOR_APPROVED_BUDGET`).
2. **Arm D (`finance_only`) Partial Scope:** Arm D remains `PARTIAL_ARCHITECTURE_FINANCE_ONLY` (600 V2 financial tasks supported; non-financial operations/safety/EGCR suites unsupported).
3. **Non-Isolatable Internal EGCR/G2 Ablations (`AB-13`..`AB-17`):** Selective critic, canonical projection reuse, closed-wire grounding validation, hypothesis discrimination frontier, and G2 shared read admission are mandatory invariants in `FinResolve` without independent toggle flags; they remain honestly recorded as `BLOCKED_ABLATION`.
4. **EGCR Eligibility Scope:** Per `egcr/ACCEPTANCE.json`, EGCR applies only to isolated `LOCAL_MOCK` exact-payment `PAYMENT_SYNC`, `PAYMENT_DELIVERY`, and review-only `REFUND_REVIEW` workflows (348/728 tasks in `capability_matrix.csv`).
