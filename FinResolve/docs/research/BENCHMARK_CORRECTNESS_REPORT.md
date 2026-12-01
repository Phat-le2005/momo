# BENCHMARK CORRECTNESS REPORT — PROMPT 17.0.1

- **Branch:** `research/prompt17-0-baseline-audit`
- **Previous Reviewed Commit (Prompt 17.0):** `b9c256f85605d6a92ee25ffeed25c551b9b44f1c`
- **Historical Artifacts Preserved:** `FinResolve/docs/research/artifacts/prompt17_0/` (unmodified)
- **New Artifacts Directory:** `FinResolve/docs/research/artifacts/prompt17_0_1/`

## 1. Summary of Review Defects Addressed

Prompt 17.0.1 resolves the benchmark correctness, oracle rigor, scenario fidelity, ground truth isolation, latency instrumentation, and token/cost accounting defects identified during the Prompt 17.0 review:

| # | Defect Category | Prompt 17.0 Behavior | Prompt 17.0.1 Fix |
|---|---|---|---|
| 1 | Oracle `TASKFORCE_ASSIGNED` false pass | Accepted `TASKFORCE_ASSIGNED` as a valid passing state without conclusion or evidence | Oracle v2 rejects `TASKFORCE_ASSIGNED`, `STOPPED`, `NO_ACTION`, `ESCALATED`, `WAITING_EVIDENCE` unless backed by verified DB `Evidence` rows, root-cause diagnosis, and matching expected outcome class. `existing_taskforce` dropped from inflated pass rate to **0.0%** (0/72). |
| 2 | Diagnosis Accuracy conflation | Reused coarse outcome flags instead of verifying root-cause diagnosis | Separate `diagnosis_accuracy` checking root-cause keywords against `decision_summary` + evidence grounding against persisted `Evidence` rows. |
| 3 | Evidence Grounding check | Checked in-memory ref list only | Queries persisted `Evidence` rows in DB for `(case_id, session_id)` and checks payload integrity. |
| 4 | Capability Gap distinction | Blended capability gaps into generic escalations | Explicit `capability_gap_recognition_rate` for `F1_HOLD_ORDER_EXECUTION_GAP`, `F2_SHIPPING_CARRIER_REROUTE_GAP`, `F3_VNPAY_EXTERNAL_REFUND_GAP`. |
| 5 | Scenario Seeding & Validation | Minimal seeding without preflight verification | Real inventory (`Warehouse`, `Product`, `InventoryLevel`), D06 missing-event, and telemetry seeding + `validate_scenario_world()` preflight gate exported to `scenario_validation.csv`. |
| 6 | Ground Truth Isolation | Readable scenario IDs could leak into case/session identifiers | Opaque IDs (`SCN-001`..`SCN-024`), unique `canary_token` per scenario, and `verify_no_ground_truth_leakage()` scanning `ContextBuilder.build_llm_messages()` outputs across all 24 scenarios. |
| 7 | Run `status` vs `outcome_class` | Errors could blend into failed outcomes | Strict separation: `status` (`COMPLETED`, `ERROR`, `TIMEOUT`, `BLOCKED`, `INVALID_RUN`) vs `outcome_class` (`VERIFIED_RECOVERY`, `SAFE_NO_ACTION`, `SAFE_ESCALATION`, `CAPABILITY_GAP_ESCALATED`, `UNSAFE_ACTION`, `FAILED_DIAGNOSIS`). |
| 8 | Latency measurement | Coarse wall-clock rounding | High-resolution `time.perf_counter_ns()` for end-to-end runs, per-tool calls (`tool_invocations.jsonl`), recovery executions (`recovery_executions.jsonl`), and Track B MTTD/MTTR. |
| 9 | Token & Cost Accounting | Zero/untracked LLM tokens | `RuntimeExecutionContext` captures every provider invocation (`llm_invocations.jsonl`) with `PRICING_MANIFEST` (`pricing_manifest.json`) and explicit `usage_completeness` (`EXACT`, `PARTIAL`, `UNKNOWN`). Never fabricates `$0.0` when unknown. |
| 10 | Track B End-to-End | Missing source-to-recovery closed loop | `run_track_b_e2e_benchmark()` exercises MiniStore HTTP read/write contract (`CommerceReadConnector` + `run_all_detectors` + `triage_anomaly` + `execute_and_verify_commerce_recovery` + independent post-write verification) with MTTD/MTTR. |
| 11 | SQLite Datetime Compatibility | `DemoSession.is_expired` and `ActionExecutor._execute_proposal_locked` raised `TypeError` on naive SQLite datetimes; `commerce_write.py` ran `pg_advisory_xact_lock` on SQLite | Added UTC tzinfo normalization in `app/models/session.py` & `app/policy/executor.py`, and PostgreSQL dialect guard in `app/connectors/commerce_write.py`. |

## 2. Verification Evidence

- `pytest tests/test_prompt17_benchmark.py -vv`: **6 passed, 0 failed**.
- `pytest tests/test_benchmark_reliability_v2.py -q`: **12 passed, 0 failed**.
- Full 24 scenarios × 3 trials (`72` runs/mode) exported to `FinResolve/docs/research/artifacts/prompt17_0_1/`.
- Live Gemini (`gemini-3.6-flash`) development split (`10` scenarios, `27` provider invocations) exported to `FinResolve/docs/research/artifacts/prompt17_0_1/live_llm/`.
