# Scenario Builder Architecture (Prompt 16.1)

## 1. Execution Model
All Scenario Builder workflows execute **server-side** via `POST /api/v1/experience/sandbox/workflows` (`execute_composed_workflow()` in `app/judge/orchestrator.py`). The browser never orchestrates timing loops or holds MiniStore credentials.

## 2. Supported Capabilities (P0 Scope Implemented)
- **Sequential Composition**: 1 to 10 validated atomic actions per workflow.
- **Bounded Timing (`WAIT`)**: 0.5–30s per step, capped at 60s total per run.
- **Typed Output Binding**: `RESUME_SCOPED_EVENT_DELIVERY` accepts `target_from_step_index` (validated strictly `< current_index`), automatically resolving `order_id` and `event_id` from that earlier step's persisted `affected_entities` (with safe fallback to the most recent prior action with an entity ID).
- **Judge Cleanup Attribution**: Any `RESUME_SCOPED_EVENT_DELIVERY` step marks `judge_cleanup_performed = True` on the run so the Independent Oracle NEVER credits Judge cleanup as AI recovery.
- **Blind Level 3 (`BLIND_JUDGE_BUILT`)**: Judges can build a custom multi-step workflow and execute it in Blind mode, hiding step details until post-run evaluation.

## 3. Deferred P1 Scope (Explicitly Tracked)
- Parallel step groups (concurrent branches within a single workflow) and natural-language-to-workflow draft planner are intentionally deferred to P1 and are not claimed as shipped in Prompt 16.1.
