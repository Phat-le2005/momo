# Persistent Experiment Scheduler (Prompt 16.1.1)

Implementation: `FinResolve/backend/app/judge/orchestrator.py`

## 1. Asynchronous Execution Flow
1. `POST /api/v1/experience/sandbox/workflows` validates all steps (`validate_workflow_steps`), checks payload-aware idempotency across the full session+epoch, atomically reserves the workflow resource budget, persists `BlindChallengeRun(state="QUEUED")` with `planned_steps`, commits, and returns `run_id` immediately (`async_mode=True`).
2. A dedicated background worker thread (`_background_workflow_worker`) opens its own SQLAlchemy session and executes steps sequentially (`QUEUED -> EXECUTING / WAITING -> OBSERVING / ABORTED / INCONCLUSIVE`).
3. Before EVERY step, the worker reloads `run`, `binding`, and `SupervisorState` to verify:
   - Run is not cancelled (`stop_requested` or `ABORTED`).
   - Controller binding is still active (`binding.is_enabled`).
   - `run.world_epoch == sup.world_epoch`.
4. After execution, the worker NEVER overwrites `ABORTED` with `OBSERVING`.

## 2. Interruptible WAIT
- Blocking `time.sleep()` is replaced by polling `get_run_cancel_event(run_id).wait(timeout=0.2)` plus DB cancellation checks so Emergency Stop terminates active waits within ~200ms.
