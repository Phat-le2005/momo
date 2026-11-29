# Final Runtime Correctness Report (Prompt 15.6.2)

## 1. Preserved Architecture
All core layers remain intact without rewrites: Continuous Monitoring, Detectors D01–D08, Open-World Hybrid Detection, Intelligent Triage, Agentic AI Runtime (Planning/Tool Calling/Replanning), Policy RAG, Experience Memory, Supervisor, Taskforce, Recovery Planner, Policy Engine, Independent Verifier, Commerce Integration, Audit Trail, and Unified Light Blue Workspace.

## 2. P0 Correctness Fixes Implemented
1. **Real `DETERMINISTIC_CHECK` Execution (`app/monitoring/service.py`)**:
   - `_run_deterministic_triage_check()` actively queries `NormalizedEvent` for D06 recovery confirmation and tracks D08 lag trends (`MONITORING` vs `MONITORING_TREND_UP`), storing structured results in `verification_json["deterministic_check"]`.
2. **Evidence-Driven Reinvestigation on Existing Case (`app/monitoring/service.py`)**:
   - `_enqueue_reinvestigation_on_existing_case()` reuses the existing `Case` (`obs.linked_case_id`), attaches new `Evidence(kind=OBSERVED_FACT)`, bumps `case.version`, and enqueues a new bounded `SupervisorJob` when `evidence_revision` changes or severity escalates — while strictly blocking duplicates if an active job is already queued/running or a pending approval exists without escalation.
   - `SAFE_AUTOMATIC_RECOVERY` (`app/supervisor/service.py`) now requires BOTH `lifecycle_state == "RECOVERED"` AND `verification_verdict == "VERIFIED_RECOVERY"`.
3. **Conservative Uncertain LLM Usage & Official Gemini Thinking Config (`app/supervisor/service.py`, `app/ai_core/model_adapter.py`)**:
   - `compute_conservative_unknown_usage()` charges 75% of the payload-aware reservation on `TIMEOUT`/`OUTPUT_TRUNCATED`/`INVALID_JSON` without usage metadata (and 100% of reservation on `SUCCEEDED` without usage metadata) instead of flat 500 tokens.
   - `_build_gemini_thinking_config()` follows official Gemini API docs (`ai.google.dev`): `thinkingLevel: "LOW"` for Gemini 3.x (avoiding deprecated `thinkingBudget` HTTP 400), `thinkingBudget: 256` for Gemini 2.5, and omitted for older models; `maxOutputTokens` raised to `1536` (synchronized with `LlmRequestDescriptor`) because Gemini counts thinking + output together under `maxOutputTokens`.
4. **Financial Reconciliation & Incomplete-Data Guards (`app/incidents/payment_status.py`, `app/api/v1/experience.py`)**:
   - Distinguishes `UNDERPAID` (with `shortfall_vnd`), `OVERPAID` (with `overpaid_vnd`), `CURRENCY_MISMATCH` (`CONFLICT`), and `PARTIAL` completeness.
   - Incomplete payment/refund lists never conclude `UNPAID` or clean `PAID`.
5. **Notification Severity Escalation, Persistent Dedup & Truthful Monitor/Budget Status (`experience-utils.ts`, `useExperience.ts`)**:
   - Fires `SEVERITY_ESCALATED` when an active anomaly escalates (`MEDIUM -> HIGH -> CRITICAL`) even without lifecycle change.
   - Bounded `seenToastFingerprintsRef` (max 200) prevents dismissed notifications from reappearing on subsequent polls.
   - Budget exhaustion notice checks real `monitor_healthy` + `source_available` (3 distinct truthful messages).
6. **Source-Side Scoped Commerce Queries & Merchant SLA (`service_read.py`, `commerce.py`, `experience.py`, `fulfillment_sla.py`, `business/page.tsx`)**:
   - Added `order_id` filter on MiniStore `/service/payments` and `/service/refunds`; Order Detail now queries O(1) scoped records instead of scanning all store payments/refunds.
   - Added `resolve_merchant_fulfillment_policy()` supporting explicit per-merchant overrides and explicit `None` (`UNKNOWN`).
   - Replaced raw `overview.updated_at` polling trigger in `business/page.tsx` with a business KPI change fingerprint.
