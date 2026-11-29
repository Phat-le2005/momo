# Functional Acceptance Matrix — Prompt 15.5

| Route / Feature | Verification Method | Classification | Notes |
|---|---|---|---|
| `/` → `/experience` | Playwright E2E | **WORKING** | Navigates cleanly; Overview excludes full incident table. |
| `/experience` (5-Section Overview) | Playwright E2E + Unit | **WORKING** | Unified Executive Summary, 5 KPIs, Business Health card, Top 4 incidents, compact AI value strip. |
| `/experience/business` (5 Tabs) | Playwright E2E | **WORKING** | Orders/Payments/Refunds/Inventory tabs wired to live session events + incident links. |
| `/experience/monitoring` (Charts + Markers) | Playwright E2E + Pytest | **WORKING** | Live `/analytics/timeseries?window=1h` 200 verified; clickable incident markers route to `/experience/incidents/[id]`. |
| `/experience/incidents` (Server-side Workspace) | Playwright E2E + Pytest | **WORKING** | Verified `/api/v1/experience/incidents` 200, quick filters, grouping, pagination. |
| `/experience/incidents/[incidentId]` (5 Tabs) | Build + Pytest API | **WORKING** | Supports `?tab=overview|investigation|evidence|resolution|technical`, truthful execution state banner, EvidenceVisualizer. |
| `/experience/guardian` (Network + Focus Mode) | Playwright E2E | **WORKING** | Living Business Network + Focus Mode opens & closes cleanly with `Escape`. |
| `/experience/approvals` | Playwright E2E | **WORKING** | Lists pending approvals and manual-decision risk incidents; preserves signed approval flow. |
| `/experience/reports` | Playwright E2E | **WORKING** | Deterministic Guardian Impact Report + category breakdown; no fabricated savings claims. |
| `/experience/sandbox` | Playwright E2E | **WORKING** | Reload & Browser Back verified; zero leaked secrets; honest Freeform Chaos scope note. |
| Session Unification (`/experience` ↔ `/cases`) | Code + Unit + Build | **WORKING** | `syncExperienceSessionToLegacyStorage` shares verified `DemoSession`; `CasesWorkspace` refuses silent `list[0]` fallback on missing `?case=`. |
| Truthful AI Execution State & Budget Exhaustion | Pytest (`test_prompt15_5_ai_state_and_workspace.py`) | **WORKING** | `tokens_used >= budget_tokens` immediately flips `exhausted=True`, `execution_state="BUDGET_EXHAUSTED"`, `ai_handling=0`. |
| Freeform Chaos (Prompt 16) | Scope Boundary | **UNAVAILABLE_BY_DESIGN** | Explicitly scoped to Prompt 16; no fake buttons rendered. |
