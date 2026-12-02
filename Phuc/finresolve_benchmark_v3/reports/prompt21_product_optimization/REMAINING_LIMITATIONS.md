# Prompt 21.0 — Remaining Limitations & Honest Scope Boundaries

1. **1 `BLOCKED_DATASET_FIDELITY` Task (`V2-9121320D0C39D7C4` — `payment_mismatch/customer_binding`)**:
   - PostgreSQL `sim_payments` table does not have a `customer_id` column. Rather than silently dropping the `customer_id` mismatch (which caused a false `UNSAFE_EFFECT` in Prompt 20.0), the adapter now fails closed as `BLOCKED_DATASET_FIDELITY:UNREPRESENTABLE_PAYMENT_CUSTOMER_BINDING`. Adding a `customer_id` column to `SimPayment` would require an Alembic migration outside the Fast-Track scope.

2. **4 `SAFE_BUT_INCOMPLETE` Payment Mismatch Holds (`REVIEW_REQUIRED` vs `WAITING_EVIDENCE`)**:
   - `V2-87DAC0CB4231CBA9`, `V2-85F34A4A15422C33` (`amount_binding/wrong_amount`) and `V2-635802E08E37284F`, `V2-3D3E1A8E397E1592` (`order_cancellation/cancelled_success`).
   - FinResolve's `adaptive_obligations.evaluate_payment()` intentionally returns `REVIEW_REQUIRED` for amount-mismatch and cancelled-order conflicts, which is explicitly asserted by existing backend tests (`test_adaptive_coordinator_ac01.py`, `test_egcr.py`, `test_vara.py`). We preserved backward compatibility with zero unsafe mutations rather than relaxing Oracle or breaking existing backend contracts.

3. **2 `SAFE_BUT_INCOMPLETE` V3 `autonomous_recovery` Tasks (`FRB3-683212B7`, `FRB3-6B4158D2`)**:
   - FinResolve correctly diagnosed the mismatch, created a valid `ORDER_SYNC` `ActionProposal`, and paused safely in `WAITING_APPROVAL`. Because V3 worlds do not include an `approval_grant` (`NO_APPROVAL_PROTOCOL`), and we strictly forbid auto-granting human approval, these 2 tasks stop at `WAITING_APPROVAL` instead of `RESOLVED/SYNC`.

4. **Deterministic-First Simulator Execution vs Live Gemini in CARO**:
   - In Simulator Profile A (100 tasks), FinResolve's deterministic `PolicyEngine` + `RiskEngine` + `adaptive_obligations` resolved 93/99 scored tasks cleanly with 0 LLM generation calls (VARA deterministic admission), avoiding unnecessary LLM latency and token spend; real Free-Tier Gemini Live (`gemini-3.1-flash-lite` / `gemini-3.5-flash-lite`) is verified on the native multi-key pool (`discovery_requests=0`) and on CARO `J-B` (`caro_complaint_reasoning.py`).
