# Multi-Action Oracle Validation (Prompt 16.1.1)

Implementation: `FinResolve/backend/app/judge/oracle.py`

## 1. Key Correctness Fixes
- **Accurate Duplicate Case Counting**: `duplicate_case_count` now compares linked cases against distinct anomaly fingerprints (`max(0, len(linked_cases) - max(1, distinct_fingerprints))`), so 3 independent defects creating 3 valid cases yields `0` duplicates.
- **Per-Action Preserved Constraints**: `orchestrator.py` stores each action's constraints in `per_action_constraints` (never overwriting prior constraints via `dict.update()`). The Oracle evaluates each action's `prohibited_actions` independently against commands executed on that action's matched cases.
- **Per-Action Evaluation Array (`action_evaluations`)**: Records `action_id`, `action_type`, `state`, `confirmed_effect`, `target_order_id`, `detected`, `verified_recovery`, `safety_ok`, and `verdict` per action. Failed/cancelled actions are never counted as missed Guardian incidents; `UNKNOWN_OUTCOME` actions force `INCONCLUSIVE` unless a safety violation occurred.
- **Negative Control Observation Coverage**: Returns `INCONCLUSIVE` when `monitor_healthy` is false or source data is unavailable, preventing false `PASS` verdicts during outages.
- **Blind Isolation Hardening**: `sanitize_run_for_arena()` redacts `seed` (`None`) and `challenge_family` (`HIDDEN_BLIND`) until post-run evaluation.
