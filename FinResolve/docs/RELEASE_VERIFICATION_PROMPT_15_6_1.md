# Release Verification Report — Prompt 15.6.1

- **Branch**: `feat/prompt-15-1-signature-experience` (no changes or merges to `main`)
- **Starting Commit**: `13097f33ae962e4e6815c7cb4b2727a7db215c22`
- **Target Scope**: Runtime Intelligence Integration, Payload-Aware Per-Attempt LLM Budget, Fulfillment SLA, Complete Commerce Pagination, Authoritative Payment Status, Live Scoped Order Detail, Exception-Driven Notifications, and Truthful Incident Grouping.

## 1. Root Causes Fixed
1. **Unwired Triage**: Connected `triage_anomaly()` into `record_or_update_anomaly()` (`app/monitoring/service.py`) and deterministic-first `SAFE_AUTOMATIC_RECOVERY` into `process_next_supervisor_job()` (`app/supervisor/service.py`).
2. **Constant Token Reservation & Unbudgeted Retries**: Added `LlmRequestDescriptor`, payload-aware `estimate_llm_request_tokens(descriptor=...)`, per-attempt reservation inside `LLMModelAdapter._invoke_provider()`, and pre-truncation usage extraction (`_OutputTruncatedError`) across Gemini, OpenAI-compatible, and Anthropic adapters.
3. **Static 30-Min D03 Threshold**: Added `app/monitoring/fulfillment_sla.py` classifying `ON_TRACK`, `DUE_SOON`, `OVERDUE`, `TECHNICALLY_BLOCKED`, and `UNKNOWN`, escalating technically blocked orders to `HIGH` / `LLM_INVESTIGATION_REQUIRED`.
4. **200-Record Commerce Cap & Pending Refund Mixing**: Added `after_id` cursor pagination to MiniStore `/service/refunds`, added `list_all_orders/payments/refunds()` walkers in `CommerceReadConnector`, separated `completed_refunds_value_vnd` from `pending_refunds_value_vnd`, and separated attempt success rate from paid-order rate.
5. **First-Payment Heuristic**: Replaced with `app/incidents/payment_status.py` (`reconcile_order_payment_status`) covering all 8 mandatory scenarios without hiding contradictions.
6. **Stale Order Detail & Silent Frontend Catches**: Added live refresh on `worldEpoch` / `overview.updated_at` with `AbortController` + stale-response guard + partial error banners in `orders/[orderId]/page.tsx`, and removed `.catch(() => {})` in `business/page.tsx`.
7. **Counter-Delta Notifications & Misleading Status Fallbacks**: Upgraded `detectOverviewToasts()` to actionable exception-driven notifications with stable `dedupFingerprint`, and changed unknown/missing status fallbacks to `"Chưa xác định"` / `"Chưa có dữ liệu"`.
8. **Grouping Instability**: Updated `app/incidents/grouping.py` for stable hash `group_id`, max active member severity, and complete mixed execution state counts.

## 2. Independent Readiness Classification

| Dimension | Status | Evidence / Honest Scope Note |
| :--- | :---: | :--- |
| `RUNTIME_TRIAGE_INTEGRATION_READINESS` | **READY** | Wired in `monitoring/service.py` & `supervisor/service.py`; verified by integration tests |
| `LLM_BUDGET_READINESS` | **READY** | Payload-aware per-attempt reservation & truncation accounting verified via MockTransport + DB |
| `FULFILLMENT_POLICY_READINESS` | **READY** | `fulfillment_sla.py` + D03 detector distinguish `ON_TRACK`, `OVERDUE`, `TECHNICALLY_BLOCKED` |
| `COMMERCE_DATA_CORRECTNESS_READINESS` | **READY** | Cursor walkers verified past 200 records (250-order test); accurate KPIs & `completeness` |
| `PAYMENT_STATUS_READINESS` | **READY** | All 8 multi-attempt, duplicate, refund, and cancelled-order contradiction scenarios verified |
| `LIVE_DATA_READINESS` | **READY** | Order Detail live-refreshes on epoch/overview updates with stale guard & partial errors |
| `EXCEPTION_NOTIFICATION_READINESS` | **READY** | Actionable exception-driven policy verified by frontend unit tests (34/34 PASS) |
| `FINANCIAL_SAFETY_READINESS` | **READY** | Policy Engine, signed commands, fencing, and Independent Verifier untouched and enforced |
| `CUSTOMER_EXPERIENCE_READINESS` | **PARTIAL** | Automated lint/typecheck/unit/build/E2E pass; full multi-viewport manual screenshot review pending |
| `COMPETITION_DEMO_READINESS` | **PARTIAL** | CI + Docker Compose E2E pass; 60-minute continuous soak test & live LLM benchmark not run in this session |

## 3. Potential Merge Conflict Files with `main`
- `FinResolve/backend/app/api/v1/experience.py`
- `FinResolve/backend/app/monitoring/service.py`
- `FinResolve/backend/app/monitoring/detectors.py`
- `FinResolve/backend/app/supervisor/service.py`
- `FinResolve/backend/app/ai_core/model_adapter.py`
- `MiniStore/backend/app/api/service_read.py`
- `FinResolve/frontend/src/lib/experience-utils.ts`
- `FinResolve/frontend/src/app/experience/business/page.tsx`
