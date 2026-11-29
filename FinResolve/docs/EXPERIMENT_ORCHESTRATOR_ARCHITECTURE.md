# Experiment Orchestrator Architecture (Prompt 16.1)

Source of truth: `FinResolve/backend/app/judge/orchestrator.py`

## 1. Core Responsibilities
The Persistent Experiment Orchestrator executes Judge-initiated actions and composed workflows on MiniStore without ever crossing the Judge/AI isolation boundary:

1. **Live Control Room (`dispatch_live_playground_action`)**:
   - Creates a new `BlindChallengeRun` (`challenge_family="MULTI_ACTION"`, `mode="LIVE_CONTROL"`) on the first action, or appends subsequent actions to the active persistent run (`run_id`).
   - Enforces idempotency via `idempotency_key` (replay returns the persisted run without duplicating MiniStore mutations).
   - Enforces per-run Resource Safety Budget (`actions_executed`, `http_requests_executed`, `orders_created`, `wait_seconds_used`), returning HTTP 429 (`SAFETY_BUDGET_EXCEEDED`) when exceeded.
   - Merges `affected_entities` into `all_order_ids`, `all_payment_ids`, `all_event_ids`, `all_variant_ids` for multi-action Oracle evaluation.

2. **Server-Side Scenario Builder (`execute_composed_workflow`)**:
   - Validates all steps upfront via `validate_workflow_steps()`.
   - Executes steps sequentially on the server (including bounded `WAIT` and `RESUME_SCOPED_EVENT_DELIVERY` output binding from earlier steps' `affected_entities`).
   - Persists each step's outcome (`SUCCEEDED`, `FAILED`, `UNKNOWN_OUTCOME`) immediately so partial runs remain auditable.

3. **Mid-Run Evidence Preservation (`monitoring/service.py`)**:
   - When an investigation `SupervisorJob` is already `RUNNING`, newly observed anomaly evidence is persisted as `Evidence(kind=OBSERVED_FACT, source="CONTINUOUS_COMMERCE_MONITOR_MID_RUN")` instead of being dropped.

4. **Dual-Stream Timeline (`build_dual_stream_timeline`)**:
   - Separates `judge_stream` (blind-sanitized as `HIDDEN_BLIND_ACTION` until evaluation) from `guardian_stream` (Monitor detections, AI investigations, recovery commands, independent verifications).
