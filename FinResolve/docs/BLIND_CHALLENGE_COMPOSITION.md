# Blind Challenge Composition (Prompt 16.1)

Implementation: `build_composed_blind_steps()`, `execute_composed_workflow()`, `build_dual_stream_timeline()` in `FinResolve/backend/app/judge/orchestrator.py` and `evaluate_blind_challenge()` in `FinResolve/backend/app/judge/oracle.py`.

## 1. Three Blind Challenge Levels
- **Level 1 (`BLIND_LEVEL_1`)**: Randomly selects 1 single action from the fault catalog (optionally including `CREATE_NORMAL_ORDERS` as a negative control) using a deterministic `seed`.
- **Level 2 (`BLIND_LEVEL_2`)**: Composes a realistic multi-action scenario:
  1. `CREATE_NORMAL_ORDERS` (`background_orders=2`) — baseline legitimate traffic.
  2. One randomly selected business defect (`INJECT_PAYMENT_SYNC_DELAY`, `INJECT_UNCONFIRMED_PAYMENT`, `INJECT_LATE_PAYMENT_ON_CANCELLED`, `INJECT_REFUND_UNCERTAINTY`, `INJECT_INVENTORY_DRIFT`, `DELAY_EVENT_DELIVERY`, or `SUBMIT_UNVERIFIED_CLAIM`).
  3. `RUN_LOCAL_TRAFFIC_LOAD` (20 local HTTP requests, concurrency 4, allowlisted `/api/v1/store/products`).
- **Level 3 (`BLIND_JUDGE_BUILT`)**: Judge designs a custom sequence in Scenario Builder and executes it in Blind mode (`is_blind=True`).

## 2. Hard Ground-Truth Isolation
- `execute_composed_workflow()` automatically enforces `is_blind = True` whenever `mode.startswith("BLIND")`.
- Before evaluation (`run.state` not terminal), `build_dual_stream_timeline()` redacts every item in `judge_stream` to `action_type="HIDDEN_BLIND_ACTION"` and hides exact fault labels/entities.
- Zero `AnomalyObservation` or `Case` rows are ever created by the orchestrator; FinResolve Monitor & Guardian must detect and investigate purely from MiniStore state.
- Only after `POST /api/v1/experience/sandbox/runs/{run_id}/evaluate` does the Independent Oracle reveal ground truth and produce the Judge vs Guardian Scorecard.
