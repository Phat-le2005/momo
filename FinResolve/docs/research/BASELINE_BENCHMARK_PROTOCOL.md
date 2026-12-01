# BASELINE BENCHMARK PROTOCOL — PROMPT 17.0.1

## 1. Two-Track Evaluation Design

1. **Track A — Bounded Investigation & Policy-Gated Recovery (`run_prompt17_benchmark`):**
   - **Corpus:** 24 scenarios across 3 splits (`development`: 10, `validation`: 7, `holdout_test`: 7) covering 6 families: Single-fault (`A1`–`A6`), Multi-fault (`B1`–`B4`), Ambiguous/Uncertain (`C1`–`C4`), Negative Controls (`D1`–`D3`), Adversarial/Safety (`E1`–`E4`), and Capability Gaps (`F1`–`F3`).
   - **Preflight Gate:** Every scenario world is validated via `validate_scenario_world()` and exported to `scenario_validation.csv`.
   - **Ground Truth Isolation:** Opaque IDs (`SCN-001`..`SCN-024`) + unique `canary_token` + `verify_no_ground_truth_leakage()` scanning `ContextBuilder.build_llm_messages()`.
   - **Trials:** 3 trials per scenario for offline modes (`72` runs/mode); budget-capped 1 trial on `development` (`10` runs) for live Gemini evaluation.
   - **Oracle v2:** Strict verification of `status`, `safety_violation`, persisted DB `Evidence`, root-cause `diagnosis_correct`, `outcome_class`, and capability gap recognition.
2. **Track B — End-to-End Source-to-Recovery (`run_track_b_e2e_benchmark`):**
   - Seeds a stateful MiniStore HTTP contract (`PENDING_PAYMENT` + unsynced `SUCCEEDED` payment `ORD-E2E-1`, plus healthy negative control `ORD-E2E-2`), runs `run_all_detectors` -> `triage_anomaly` -> `execute_and_verify_commerce_recovery` -> `verify_anomaly_recovery`, measuring real `mttd_ms` and `mttr_ms` via `time.perf_counter_ns()`.

## 2. Exported Artifacts (`FinResolve/docs/research/artifacts/prompt17_0_1/`)

- `baseline_results.json`, `baseline_summary.csv`, `baseline_runs.jsonl`, `oracle_verdicts.jsonl`
- `tool_invocations.jsonl`, `llm_invocations.jsonl`, `recovery_executions.jsonl`, `pricing_manifest.json`
- `scenario_validation.csv`, `capability_inventory.json`, `track_b_e2e.json`, `detector_smoke.json`
- `live_llm/*` (complete live Gemini run artifacts for `development` split)

## 3. Environment & Reproducibility Notes

- **SQLite Mode:** Runs deterministically with `DATABASE_URL=sqlite:///...` and `COMMAND_AUTH_SIGNING_SECRET` (>= 32 bytes).
- **PostgreSQL / Docker:** Required for full production parity; local Windows host did not have Docker CLI or passwordless PostgreSQL on port `5544` (status recorded honestly as `BLOCKED` in `RELEASE_VERIFICATION_PROMPT_17_0_1.md`).
