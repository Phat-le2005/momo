# Playground Action Correctness (Prompt 16.1.1)

## 1. Root Cause & Fix: C05/C06 Action Mapping
- **Defect in `b4ce5c3`**: `FinResolve/backend/app/judge/action_registry.py` mapped `INJECT_INVENTORY_DRIFT -> C05` and `DELAY_EVENT_DELIVERY -> C06`, whereas `MiniStore/backend/app/chaos/engine.py` defines `C05` as suppressed push event delivery (Outbox stuck) and `C06` as inventory reservation drift (`INVENTORY_RESERVATION_INVARIANT_MISMATCH`).
- **Fix**:
  - `DELAY_EVENT_DELIVERY -> C05` (`FAMILY_EXPECTED_DETECTORS["C05"] = {"D06"}`).
  - `INJECT_INVENTORY_DRIFT -> C06` (`FAMILY_EXPECTED_DETECTORS["C06"] = {"D05"}`).
- **Contract Test**: Verified in `FinResolve/backend/tests/test_prompt16_1_1_playground_correctness.py` (`test_c05_c06_action_mapping_contract`).

## 2. Partial Payment Evidence Correctness
- **Defect in `b4ce5c3`**: `reconcile_order_payment_status()` in `FinResolve/backend/app/incidents/payment_status.py` returned `PAID` when `succeeded` was non-empty and `payments_complete=False`.
- **Fix**: Explicitly checks `elif not payments_complete or not refunds_complete: derived_status = "UNKNOWN"` (and `order_total is None or order_total <= 0 -> "UNKNOWN"`), ensuring incomplete payment evidence never yields a false `PAID` verdict.

## 3. Pending Mid-Run Evidence Reinvestigation
- **Defect in `b4ce5c3`**: Mid-run evidence saved while a `SupervisorJob` was `RUNNING` did not guarantee reinvestigation once the job finished if the next scan observed no additional delta.
- **Fix**: `FinResolve/backend/app/monitoring/service.py` now tracks `evidence_tracking` (`latest_observed_revision`, `last_scheduled_revision`, `pending_evidence_revision`) on `obs.verification_json` and automatically triggers reinvestigation on the existing Case once the in-flight job completes.
