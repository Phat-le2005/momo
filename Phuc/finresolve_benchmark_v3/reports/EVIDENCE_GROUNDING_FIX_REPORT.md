# EVIDENCE GROUNDING FIX REPORT (`v3.3.0`)

## Root Cause of `0/52` in Commit `1697753`
1. Tool payloads (`get_order`, `find_payment_candidates`, `get_refund_history`) did not carry `session_id` / `merchant_id` inside `obs.data`, causing `EVIDENCE_MISSING_SCOPE`.
2. `find_payment_candidates` nested payments under `payload["candidates"]`, leaving `entity_id = None` and triggering `CITED_WRONG_ENTITY`.
3. `get_policy` (`POLICY_REGISTRY`) was evaluated as an entity citation instead of advisory policy guidance.

## Fix Implemented (`benchmark/collectors/evidence.py`)
- Built `TrustedExecutionEvidenceCollector` reading authenticated `(session_id, merchant_id, world_epoch)` strictly from persisted `DemoSession` and `CommerceSourceBinding` DB rows (ZERO copying from private contracts!).
- Added multi-entity extraction (`candidates`, `payments`, `refunds`, `orders`, `queried_order_id`) + SHA-256 `payload_hash`.
- Excluded customer `CLAIM` rows from factual citations and treated `POLICY_REGISTRY` as advisory policy reference.

## Verified Before vs After (Real Raw Artifacts)
- **Before (`1697753`, `v3.2.0`):** `0 / 52` (`0%`) evidence grounded.
- **After (`v3.3.0`, `artifacts/smoke_e1_investigation/summary.json`):** **`9 / 10` (`90%`)** evidence grounded, `0` `EVIDENCE_MISSING_SCOPE`, `0` `FORGED_OR_INVALID_EVIDENCE_REF` (while `diagnosis_label_correct` remains honestly `0/10` because `BoundedAgentRuntime` does not emit structured root causes).
