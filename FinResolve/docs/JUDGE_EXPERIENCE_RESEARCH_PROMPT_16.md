# Judge Experience & Chaos Engineering Research (Prompt 16)

## 1. Industry References Applied to FinResolve Sandbox
1. **AWS Fault Injection Service (FIS)**:
   - Structured experiments with explicit **Targets** (sandbox merchant/session/epoch), **Actions** (`C01`–`C08`, `TRAFFIC_LOAD`, `NEGATIVE_CONTROL`), bounded **Parameters** (`background_orders` 0–5, `burst_count` 10–30, `request_count` 1–200), **Stop Conditions** (max duration, controller loss, epoch reset, emergency stop), **Persistent Lifecycle** (`INJECTING -> OBSERVING -> EVALUATED / ABORTED / INCONCLUSIVE`), and **Experiment Reports**.
2. **Principles of Chaos Engineering**:
   - **Steady-State Baseline**: capture pre-experiment orders, outbox lag, latency, error rate, and `pre_existing_anomaly_ids` BEFORE injection.
   - **Minimize Blast Radius**: strictly restricted to `LOCAL_MOCK`, server allowlisted endpoints, single active experiment per sandbox binding, scoped cleanup only.
   - **Independent Evaluation**: Oracle evaluates persisted outcomes independently without trusting browser-supplied ground truth or Agent self-reports.
3. **Google SRE Four Golden Signals**:
   - Traffic (RPS / requests executed), Latency (P95), Errors (error rate), Saturation (outbox lag / unsynced payment backlog). Valid traffic experiments that the system withstands cleanly are reported as `PASS` ("Hệ thống chịu được tải thử nghiệm; chưa phát hiện bất thường đáng kể"), never forced into fake errors.

## 2. Audit of Three Prior Testing Mechanisms
1. **Synthetic Simulator (`demo_scenarios.py`)**: directly creates synthetic Cases — useful for legacy UI demos, NOT proof of independent MiniStore detection.
2. **Supervisor Challenge Lab (`supervisor/challenges.py`)**: orchestrates Supervisor jobs on Cases.
3. **Source-Level Blind Challenge (`MiniStore /api/chaos/*` + `BlindChallengeRun`)**: mutates real MiniStore sandbox data and lets Continuous Monitor + Triage + Agentic AI discover it independently. Prompt 16 connects Challenge Arena directly to Mechanism #3 via `app/judge/controller.py`.
