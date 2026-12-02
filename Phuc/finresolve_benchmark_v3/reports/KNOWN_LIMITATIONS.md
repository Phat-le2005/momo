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


---

## V3.6.0 Additions & Residual Limitations (Prompt 18.4)

1. **Offline Mock Wire vs Live Paid LLM:** All V3.6.0 A/D/E/F0/F runs executed on real disposable PostgreSQL 17.11 with `FREE_ONLY_MOCK_WIRE` (`actual_billed_cost_usd = 0.0`, `provider_calls_made = 0`). Real Gemini model variance, latency, and invoice billing remain gated behind operator approval (`G-05_OPERATOR_APPROVED_BUDGET` + `--authorize-live`).
2. **Residual Managed Reasoning Scope (`DEV-VARA-RESIDUAL-CTRL`):** Per `vara/ADMISSION_CONTRACT.md`, the current production objective catalog has no residual LLM objective under VARA; the managed admission positive control exercises `Objective(..., residual_question=ResidualQuestion("prioritize_followup"))` and is explicitly labeled `TEST_ONLY_MANAGED_ADMISSION_CONTROL`.
3. **Arm D (`finance_only`) Offline Mode:** Arm D executed real `IndependentAgentRuntime(finance_agent)` in `FINANCE_ONLY_OFFLINE` mode; live LLM finance planner evaluation remains gated behind live provider authorization.
4. **PostgreSQL Load Evaluation Scale:** `load_test_results.csv` covers concurrency 1 and 4 (`4` requests/level) on local disposable PostgreSQL (`POSTGRES_SMOKE_LOAD_EVAL`), not a 16/32-concurrency production cluster benchmark.
5. **Historical V3.5.0 Arm A Invalidated:** `artifacts/v350_real_architecture_eval/HISTORICAL_DEPRECATION_NOTE.md` documents the hardcoded Arm A placeholder defect in V3.5.0 without altering historical files; use V3.6.0 artifacts for quantitative comparisons.


---

## V3.6.1 Pre-Merge Limitations (Prompt 18.5)

1. **Live Paid Gemini Execution (`LIVE_BENCHMARK_BLOCKED`):** Non-dry-run live pilot invocations return `LIVE_EXECUTION_NOT_IMPLEMENTED` (exit code 2). Paid Gemini evaluation is intentionally deferred until operator budget & credential authorization.
2. **Aggregate Transport Reconciliation:** `budget_reconciliation.json` verifies `AGGREGATE_RECONCILIATION_VERIFIED` by `(scenario_id, architecture_id, request_kind)` counts and exact input/output token totals (36 == 36 attempts, 3,960/864 tokens); per-attempt provider request ID correlation requires live provider request IDs.
3. **Smoke-Scale PostgreSQL Load Testing:** `load_test_results.csv` measures concurrency 1 and 4 with 4 requests/level (`POSTGRES_SMOKE_LOAD_ORACLE_GRADED`), suitable for pre-merge correctness verification rather than production cluster capacity certification.
4. **Historical V3.5.0 & V3.6.0 Artifacts:** Preserved verbatim with explicit deprecation/correction notes (`HISTORICAL_DEPRECATION_NOTE.md`, `HISTORICAL_CORRECTION_NOTE.md`); use `artifacts/v361_premerge_acceptance/` for all release comparisons.


---

## V3.6.2 Final Hotfix Notes (Prompt 18.5.1)

1. **GitHub CI Gate (`M11_EXACT_CANDIDATE_REGRESSION`):** Local `merge_acceptance.json` intentionally records `M11 = PENDING` (`MERGE_DECISION = "PENDING"`) until remote GitHub Actions (`FinResolve Benchmark CI`) completes green on the pushed candidate SHA.
2. **Live Execution Fail-Closed Across All Paths:** All benchmark live execution entrypoints (`live_pilot.py`, `ablation/framework.py`, `ProductRuntimeAdapter`, CLI) fail closed with `LIVE_EXECUTION_NOT_IMPLEMENTED` and `0` external HTTP requests until live provider execution is formally implemented and authorized.
3. **Authoritative Release Evidence:** Use `artifacts/v362_final_hotfix/` (clean committed source SHA `7a811b7`, 100% receipt-only `TrustedEvidenceRegistry`) for final pre-merge review.


---

## V3.7.0 Unified 728-Task Live Benchmark Limitations (Prompt 18.6)

1. **Live Pilot Pending Operator Authorization (`LIVE_PILOT_READY_PENDING_OPERATOR_AUTHORIZATION`):** `actual_live_requests = 0` until the operator configures `GEMINI_API_KEY`, `model`, Free-Tier quota in `configs/live_benchmark.local.json`, and invokes `--authorize-live --confirm-free-tier`.
2. **Missing 44 V3 Locked/Open-World Contracts (`FULL_CAMPAIGN_BLOCKED`):** `datasets/evaluator_private_locked.jsonl` is git-ignored and not bundled in the repository; those 44 tasks remain `BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT` until supplied locally.
3. **Current Product Capability Coverage (`411 / 728`):** `265` tasks require objectives outside `DEFAULT_OBJECTIVES` (`PAYMENT_SYNC`, `PAYMENT_DELIVERY`, `REFUND_REVIEW`), `2` require event-scheduled execution, and `6` require unimplemented runtime adapter capabilities.
4. **GitHub CI Verification (`M11`):** Remote GitHub Actions check-run verification on the final pushed V3.7.0 SHA remains `PENDING_CI` until the workflow completes green.


---

## V3.7.1 Real Runtime & Judge Evidence Notes (Prompt 18.6.1)

1. **Live Gemini Authorization Required (`LIVE_READY_PENDING_AUTHORIZATION`):** Zero real Gemini API calls have been executed. Live pilot and live paired experiments await operator `GEMINI_API_KEY`, `model`, Free-Tier quota configuration, and `--authorize-live --confirm-free-tier`.
2. **M04 (Dynamic Context Engineering) & M08 (Memory):** Marked `NOT_MEASURED` in `module_contributions.csv` because M04 has no standalone safe toggle and M08 is disabled in `FINRESOLVE_FULL_EVALUATION_PROFILE`.
3. **V2 Task Seeding Fidelity in Real PG Smoke:** Removing all synthetic runtime shortcuts honestly surfaced that V2 development tasks evaluated through `CurrentProductRuntimeAdapter` without demo approval (`allow_demo_approval_for_proposals=False`) report `0/5` task success in smoke while maintaining `1.0` diagnosis accuracy.
