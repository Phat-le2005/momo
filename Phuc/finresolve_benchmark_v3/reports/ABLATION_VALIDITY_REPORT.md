# Ablation Validity Report (V3.4.1)

**Artifacts:** `artifacts/v341_offline_verification/ablation_results.csv`, `ablation_AB-01.json`, `ablation_AB-07-DET.json`

## 1. Five-Gate Acceptance Enforcement
Every ablation now enforces Gates A–E (`benchmark/ablation/framework.py::compute_ablation_delta`) AND executes the 23-field fairness validator (`validate_arm_comparison_fairness`) inside `run_ablation_experiment()`:
- Both baseline = 0% and improved = 0% -> **`QUALITY_GATE_FAILED`** (`optimization_accepted = False`).
- Mock Provider -> capped at **`MOCK_MECHANISM_VERIFIED`** (NEVER `LIVE_OPTIMIZATION_ACCEPTED`).

## 2. Verified Offline Ablation Results (`v341_offline_verification`)
- **`AB-01` Controlled Scheduler Benchmark** (`3` parallel tools, `15.0 ms` delay, `3` reps):
  - `serial_mean_ms = 46.431 ms`, `parallel_mean_ms = 19.633 ms`, **`actual_parallel_overlap_ms = 29.225 ms`**, `scheduler_overhead_ms = 4.633 ms`, **`speedup = 2.3649x`**, `status = MOCK_MECHANISM_VERIFIED`.
- **`AB-01` Mock Agent Mechanism Check:** `status = MOCK_MECHANISM_VERIFIED` (`optimization_accepted = False`).
- **`AB-07` (True Adaptive Fast Path):** **`BLOCKED_ABLATION`** (no true adaptive LLM-bypass router on `main` `2807aec`).
- **`AB-07-DET` (Always-LLM vs Deterministic Baseline):** `status = MOCK_MECHANISM_VERIFIED` (`optimization_accepted = False`).
- **`AB-02`, `AB-04`, `AB-05`, `AB-06`, `AB-09`:** `BLOCKED_ABLATION`. **`AB-03`, `AB-10`:** `NOT_RUN` (live auth required).
