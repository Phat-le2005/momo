# Prompt 22.2 — Remaining Limitations

1. **Dynamic Capability Catalog Size (Phase 4):** The existing verified read-only diagnostic catalog in `_CATALOG` currently contains two implemented scoped read capabilities (`INSPECT_DELIVERY_HISTORY` -> `get_order_events`, `INSPECT_REFUND_EXPOSURE` -> `get_refund_history`); no synthetic/fake tools were added.
2. **Task Success Parity on Safe-Hold Conflicts:** On `wrong_amount` and `cancelled_success`, FinResolve intentionally holds at `REVIEW_REQUIRED` after Gemini's diagnostic investigation to preserve financial safety rather than overriding human-review policies.
3. **Locked Test Reuse Policy:** The 10 locked test cases opened in Prompt 22.1 are not re-claimed as an independent unseen locked test here.
4. **CARO Commerce Transport Fixture:** `EXP-06` executes the real FinResolve CARO Supervisor + `investigate_candidates()` + live Gemini Gateway + `ReadTaskScheduler` + PostgreSQL `CaseEvent` pipeline against a deterministic local commerce HTTP fixture (`MockTransport`) while live MiniStore HTTP server is outside the CI runner process.
