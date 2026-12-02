# Remaining Limitations (Official Full System Evaluation)

1. **Remaining Supported Tasks (`310 / 410`):** EXP-02 executed 100% of held-out Validation (71/71), 100% of supported V3 (8/8), and 25 stratified V2 Development tasks (100 total). The remaining 310 supported tasks (`176` V2 dev + `134` V2 locked_test) are recorded as `NOT_RUN_DEFERRED_FOR_RESUME` in `FINAL_TASK_MANIFEST.csv` and can be resumed via SQLite checkpoint.
2. **Deterministic Routing on Simulator Tasks:** On Profile A Financial Simulator (`EXP-02`), FinResolve resolved/held all 100 tasks deterministically without reaching VARA; live Gemini reasoning was exercised naturally on Profile B CARO Journey J-B (`caro_complaint_reasoning.py`).
3. **44 V3 Locked/Open-World Contracts:** Not present in public repo (`BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT`).
4. **30 Non-SQL World Table Tasks:** Require MiniStore outbox/inventory-reservation/event-schedule adapter (`BLOCKED_RUNTIME_ADAPTER`).
5. **Pending Review:** Branch `research/finresolve-final-benchmark-fast-track` is NOT merged into `main` until review and CI verification.
