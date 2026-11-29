# Experiment Cancellation & Safety (Prompt 16.1.1)

## 1. True Emergency Stop
- **Backend (`stop_challenge_run`)**:
  - Signals `signal_run_cancel(run.id)` to immediately wake and abort any active `WAIT` or scheduled step.
  - Persists `stop_requested = True` and `stop_requested_at`.
  - Sends `POST /api/v1/chaos/controls/traffic-stop` to MiniStore for both `TRAFFIC_LOAD` AND `MULTI_ACTION` runs.
  - Transitions run to `ABORTED`.
- **Frontend (`/experience/sandbox`)**:
  - Emergency Stop button remains enabled whenever `activeRun` is in any active state (`QUEUED`, `EXECUTING`, `WAITING`, `INJECTING`, `OBSERVING`), never disabled by `busyAction !== null`.

## 2. Atomic Resource Reservation & Payload-Aware Idempotency
- `dispatch_live_playground_action()` locks the `BlindChallengeRun` row (`SELECT ... FOR UPDATE`), atomically reserves budget BEFORE calling MiniStore, commits the reservation, executes, and merges the outcome without double-counting.
- Reusing an `idempotency_key` with a different action or parameters is rejected with HTTP 409 (`IDEMPOTENCY_KEY_CONFLICT`).
- Explicit `run_id` never falls back to another active run (HTTP 404 on missing/foreign run; HTTP 409 on terminal/evaluated/stale-epoch run).
