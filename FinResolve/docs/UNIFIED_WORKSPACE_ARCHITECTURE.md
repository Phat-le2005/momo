# Unified Workspace Architecture (Prompt 15.5)

## 1. Core Design Principle
**One route — one purpose — one consistent session & data truth.**

Previously, `ExperienceCommandCenter.tsx` (~1,400 lines) managed every dashboard panel via local `section` state, duplicating `BusinessCharts`, `LivingBusinessNetwork`, `ActionCenterPanel`, and legacy anomaly lists across views.

Prompt 15.5 decomposes the product into independent Next.js App Router routes sharing a single layout and a single session/polling provider:

```text
FinResolve/frontend/src/
├── providers/
│   └── ExperienceSessionProvider.tsx      # Single shared useExperience() + polling + incidentSummary
├── components/experience/
│   └── ExperienceShell.tsx                # Unified Sidebar, Header, Breadcrumb, Modals, Focus Mode
└── app/experience/
    ├── layout.tsx                         # Wraps all routes in ExperienceSessionProvider + ExperienceShell
    ├── loading.tsx                        # Shared skeleton
    ├── error.tsx                          # Error boundary
    ├── page.tsx                           # Clean 5-Section Executive Overview
    ├── business/page.tsx                  # Orders, Payments, Refunds, Inventory
    ├── monitoring/page.tsx                # Grafana/SRE Telemetry Charts + Incident Markers
    ├── incidents/
    │   ├── page.tsx                       # Dedicated Incident Management Workspace
    │   └── [incidentId]/page.tsx          # Dedicated 5-Tab Incident Detail & Investigation Workspace
    ├── guardian/page.tsx                  # Guardian Core + Living Business Network + Focus Mode
    ├── approvals/page.tsx                 # Human-in-the-Loop Policy Approvals & Financial Risk
    ├── reports/page.tsx                   # Deterministic Guardian Impact Report & Category Trends
    └── sandbox/page.tsx                   # Isolated Judge Sandbox Launchpad
```

## 2. Session Unification & Legacy Compatibility
- **Root cause fixed**: `/experience` used `finresolve_experience_session_token_v1` while `/cases` used `finresolve_demo_session_v1`, causing `/cases` to create a brand-new session when opened from Experience and silently select `list[0]` when the requested `case` ID was missing.
- **Fix**:
  1. `syncExperienceSessionToLegacyStorage()` in `demo-session.ts` synchronizes the verified `DemoSession` from `/experience/bootstrap` into `finresolve_demo_session_v1` (same backend `DemoSession` entity, zero privilege escalation, zero token in URL).
  2. `CasesWorkspace.tsx` no longer falls back to `list[0]` when an explicit `?case=` parameter is missing; it renders an explicit Vietnamese error banner and keeps the requested ID intact.
  3. Default customer investigation navigation now routes to `/experience/incidents/[incidentId]?tab=investigation` instead of `/cases`.
