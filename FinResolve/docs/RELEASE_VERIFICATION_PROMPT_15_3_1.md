# Release Verification Report — Prompt 15.3.1 (Full Stability, Incident Experience & Real Business Analytics)

- **Branch**: `feat/prompt-15-1-signature-experience` (strictly isolated; `main` untouched)
- **Previous Commit**: `a83ab8c6a060e6da74539571e52ce16571eedf91`
- **Scope**: Stabilize concurrent scan execution, decouple incident detail loading from `/overview`, connect `BusinessCharts` to real persisted PostgreSQL analytics APIs, fix `/cases` deep-link parameter mismatch, fix CI frontend unit test discovery, and complete the Vietnamese Business Language Layer & Action Center search/filters.

---

## 1. Root Causes Identified & Resolved

| # | Defect | Root Cause | Resolution | Verification |
|---|---|---|---|---|
| **P0 #1** | Intermittent `POST /api/v1/experience/scan` HTTP 500 (`INTERNAL_ERROR` in CI run `46236059270`) | `run_binding_scan()` executed without a per-binding PostgreSQL advisory lock, allowing `monitor-worker` and manual `/scan` requests to race on `NormalizedEvent` / `AnomalyObservation` writes and raise unhandled `IntegrityError`. | Added `_binding_scan_lock(db, binding_id)` using a dedicated `AUTOCOMMIT` PostgreSQL connection (`pg_advisory_lock(hashtext('monitor_scan:' || binding_id))`) so the lock persists across internal `db.commit()` calls, refreshes `binding`, and catches `IntegrityError` cleanly. | `test_concurrent_experience_scan_never_returns_500` (6 concurrent calls, 0 HTTP 500s) + Docker Runtime Acceptance CI. |
| **P0 #2** | Incident detail drawer failed or showed blank/stale state; `/cases` deep-link ignored selected case | 1) Drawer read `overview.anomalies.find(...)` directly instead of a dedicated scoped API.<br>2) `ExperienceCommandCenter.tsx` linked to `/cases?caseId=...`, while `CasesWorkspace.tsx:49` only read `?case=...`. | 1) Added `GET /api/v1/experience/incidents/{anomaly_id}` (strictly `session_id` scoped, returns `anomaly`, `case`, scrubbed `evidences`, strictly linked `recovery_commands`, `approvals`, `timeline`, and `404` on missing/cross-session).<br>2) Built standalone `IncidentDetailDrawer.tsx` with `AbortController`, stale-request guard, loading/404/retry, `Escape` close, `z-[60]`, 6 customer questions, evidence table, and collapsible technical details.<br>3) Updated `CasesWorkspace.tsx` to read `case ?? caseId` and normalized links to `/cases?case=...`. | `test_incident_detail_scoped_and_decoupled_from_overview` (200 owner, 404 cross-session, 404 missing, secret scrubbing). |
| **P0 #3** | `BusinessCharts.tsx` only plotted browser-session memory (lost on refresh) and ignored time-window selection; `/analytics/timeseries` truncated at oldest 120 rows | 1) `BusinessCharts` never called `/analytics/timeseries` or `/analytics/guardian-impact`.<br>2) Backend queried `.order_by(asc).limit(120)` and fell back to `last_scan_coverage_json` without checking `last_successful_scan_at >= window_start`. | 1) Updated backend to query newest 600 rows in `[window_start, now]`, evenly downsample to ≤120 chronological points preserving start→end, enforce `scan_dt >= window_start` on snapshot fallback, and compute honest `completeness` (`COMPLETE`/`PARTIAL`/`SNAPSHOT_ONLY`/`EMPTY`) and `freshness`.<br>2) Connected `BusinessCharts.tsx` to live `/analytics/timeseries?window=...` (`5m|15m|1h|24h|7d`) and `/analytics/guardian-impact` with `AbortController`, proportional timestamp X-axis, and separated Incident vs Command safety counters. | `test_analytics_timeseries_downsamples_recent_window_and_respects_snapshot_bounds`, `test_analytics_timeseries_excludes_stale_fallback_snapshot`, Playwright E2E time-window test. |
| **P0 #4** | Technical raw rationales leaked into primary UI; Action Center lacked filtering/search | Raw `a.rationale` and `a.anomaly_type` rendered directly in list rows; no status filter pills or order/payment search. | Added `humanizeAnomalyRationale()` in `business-language.ts`, upgraded `ActionCenterPanel.tsx` with 6 status filter pills + search input (by incident label, order ID, payment ID, case ID), and humanized anomaly rows in `ExperienceCommandCenter.tsx`. | Unit test #20 in `guardian-visual-state.test.mts` + Playwright E2E filter/search assertions. |
| **P0 #5** | `.github/workflows/ci.yml` hardcoded 2 test files, skipping `guardian-visual-state.test.mts` | Line 26 explicitly passed only `session-state.test.mts` and `experience-api.test.mts`. | Added `"test:unit": "node --experimental-strip-types --test \"src/lib/*.test.mts\""` in `FinResolve/frontend/package.json` and updated `.github/workflows/ci.yml` to run `npm run test:unit`. | Local `npm run check` ran all 33/33 unit tests + CI `Web` job. |

---

## 2. Independent Readiness Classification (Honest Assessment)

| Dimension | Status | Evidence & Notes |
|---|---|---|
| **Backend Static Analysis & Unit/Integration Tests** | **READY** | `ruff format --check`, `ruff check`, `mypy app` (94 files, 0 errors), `pytest` (including 4 new Prompt 15.3.1 regression tests on PostgreSQL 17). |
| **Frontend Static Analysis, Unit Tests & Production Build** | **READY** | `npm run check` (`eslint .`, `tsc --noEmit`, `npm run test:unit` 33/33 PASS, `next build` 9/9 routes). |
| **Docker 9-Service Runtime Acceptance & Playwright E2E** | **PENDING CI VERIFICATION** | Verified automatically in GitHub Actions `Runtime Acceptance` upon push (updated with CI run URL after push). |
| **Long-Duration Soak / Multi-Hour Production Load Test** | **PARTIAL / NOT RUN** | Short concurrency stress test (6 parallel `/scan` calls) passed; multi-hour soak testing has not been executed. |
| **Branch Merge Hygiene (`origin/main` Overlap)** | **TRACKED** | `main` was intentionally NOT touched. Files overlapping with `origin/main` (`8f4138d`, Operator Auth/CORS & VNPAY Limited Sandbox) are listed below for future controlled merge. |

---

## 3. Known `origin/main` Overlap Inventory (Do Not Auto-Merge)

When ready to merge `feat/prompt-15-1-signature-experience` into `main`, expect careful review on these overlapping files:
- `FinResolve/backend/app/api/v1/experience.py`
- `FinResolve/frontend/src/components/ExperienceCommandCenter.tsx`
- `FinResolve/frontend/src/lib/experience-api.ts`
- `FinResolve/frontend/src/lib/experience-utils.ts`
- `FinResolve/frontend/e2e/guardian-experience.spec.ts`
- `MiniStore/frontend/src/components/StoreShell.tsx`
