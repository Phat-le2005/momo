# FINRESOLVE AI — VISUAL EXCELLENCE & TRUTHFUL LIVE EXPERIENCE REPORT (PROMPT 15.2)

- **Branch**: `feat/prompt-15-1-signature-experience` (ONLY branch modified; **NOT** merged or rebased with `main`)
- **Starting Commit**: `0c25938d0d842ef37218e04661a5ca94a785521e`
- **Main Reference Audited**: `origin/main` at `8f4138d7740a19b6fdb33b02612702f9fae73487`
- **VNPAY Status**: Intentionally untouched on this branch (VNPAY Limited Sandbox changes remain isolated on `origin/main`)

---

## 1. Independent Readiness Classification (Honest Assessment)

| Readiness Dimension | Classification | Basis & Remaining Gaps |
| --- | :---: | --- |
| `TRUTHFUL_VISUAL_STATE_READINESS` | **READY** | Pure `guardian-visual-state.ts` engine with 14/14 dedicated regression tests passing; zero global `VERIFIED` leaks, zero fabricated `HEALTHY` states, strict `(session_id, world_epoch)` event deduplication, and active-case-scoped tool highlights. |
| `ENGINEERING_READINESS` | **READY** | `eslint`, `tsc --noEmit`, `27/27` frontend unit tests, and `next build` (9/9 FinResolve + 10/10 MiniStore routes) all PASS; CI verified on branch. |
| `BROWSER_E2E_READINESS` | **READY** | Extended `guardian-experience.spec.ts` covering Landing CTA, Command Center, Living Business Network map/table toggle, interactive node detail panel, Focus Mode + `Escape` exit, zero secret leakage, and Mobile `390×844` zero overflow — verified via Playwright Chromium in GitHub Actions `Runtime Acceptance`. |
| `USER_EXPERIENCE_READINESS` | **READY_WITH_POLISH_BACKLOG** | 3-column Focus Mode 2.0 Presentation Stage, live-updating 4-section Incident Detail Drawer (`z-[60]`), and Operator/Reset modals (`z-[70]`) eliminate z-index overlap and stale drawer snapshots. |
| `VISUAL_QUALITY_READINESS` | **PARTIAL_LOCAL_SCREENSHOT_UNVERIFIED** | Automated Chromium rendering and mobile overflow are verified in Playwright CI; manual multi-viewport screenshot review (`1920×1080`, `1440×900`, `1280×720`, `768×1024`, `390×844`) was not executed locally because Chrome Remote Debugging (`DevToolsActivePort`) is unavailable on the workstation. |
| `LIVE_AI_DEMO_READINESS` | **VERIFIED_ON_BASE_RELEASE** | Live `gemini-3.5-flash-lite` autonomous recovery was verified in Prompt 14.10 (`RUN-D1EA5D1035`, `RUN-3DD467D451`, `RUN-479CB81C87`); no live LLM call was re-executed in this frontend-only Prompt 15.2 pass. |

---

## 2. Defects Identified & Fixed from Prompt 15.1

1. **Global `VERIFIED` Leak Across Unrelated Nodes** (`LivingBusinessNetwork.tsx`):
   - *Before*: `verifiedCount > 0 && !orderAnom` caused `Orders` and `Payment` to turn green (`VERIFIED`) even when only an `Outbox` (`D06`) or `Refund` (`D04`) anomaly was recovered.
   - *Fix*: `mapAnomalyToNodes()` strictly scopes each anomaly to its directly affected node(s) (`D06 → outbox`, `D04 → refund`, `D05 → inventory`, `D01 → orders/payment`, `D07/D08/D09 → openWorldAnomalies`).
2. **Fabricated Stability Claims Without Evidence**:
   - *Before*: `Refund` displayed `"Không có tồn đọng"` and `Inventory` displayed `"Đồng bộ ổn định"` even with zero telemetry.
   - *Fix*: Nodes without observed telemetry report `UNKNOWN` (`"Chưa đủ bằng chứng"` / `"Chưa có mẫu hoàn tiền"` / `"Chưa có telemetry kho"`). Stale data (>60s) reports `STALE` and downgrades Guardian to `DEGRADED`.
3. **Infinite Signal Replay & Stale Tool Highlights**:
   - *Before*: Signal lines animated indefinitely from old events and `recentToolNames` read closed cases.
   - *Fix*: `trackFreshSignalEvents()` deduplicates by `event_id` within `(session_id, world_epoch)` and resets on epoch/session change; tool-read highlights only activate for currently active investigation `case_id`s.
4. **Focus Mode Z-Index Overlap, Missing `Escape` & Misleading Before/After**:
   - *Before*: Focus Mode (`z-50`) covered Incident Detail Drawer (`z-40`) and matched Operator Modal (`z-50`); Before/After compared unrelated active vs recovered counts; telemetry drawer was labeled `"Điều khiển Sandbox"`.
   - *Fix*: Layered `GuardianFocusMode` at `z-40`, Incident Detail Drawer at `z-[60]`, and Operator/Reset modals at `z-[70]`. Added `Escape` key handler, 3-column Presentation Stage (`MiniStore | Living Business Network | Same-Anomaly Before/After & AI Story`), `buildSameAnomalyBeforeAfter()` using the same `anomalyId` occurrence, and honest `"Sandbox Monitor (Telemetry)"` labeling.
5. **Stale Incident Detail Drawer Snapshot**:
   - *Before*: Stored `selectedAnomaly` as a frozen object snapshot.
   - *Fix*: Stores `selectedAnomalyId` and derives live data from `overview.anomalies`, organized into 4 clear sections: **1. Tóm tắt sự cố** (distinguishing verified vs hypothesized cause), **2. Bằng chứng quan sát**, **3. Quyết định & Điều kiện an toàn**, **4. Kết quả sau xử lý**.
6. **Multi-Anomaly Node Selection & Open-World Transparency**:
   - *Before*: Clicking a node only opened `anomalies[0]`.
   - *Fix*: Clicking any node opens an inline **Node Detail Inspector** listing role, status, observed data, timestamp, and ALL related anomalies as selectable buttons; unattributed open-world anomalies (`D07/D08/D09`) render in a dedicated transparent banner without false node attribution.

---

## 3. Core Architecture Delivered

- **Truthful Visual State Engine**: `FinResolve/frontend/src/lib/guardian-visual-state.ts`
- **Unit Test Suite (14 new + 13 existing = 27/27 PASS)**: `FinResolve/frontend/src/lib/guardian-visual-state.test.mts`
- **Guardian Core 2.0 (10 truthful states)**: `FinResolve/frontend/src/components/GuardianCore.tsx` & `GuardianBadge.tsx`
- **Living Business Network 2.0**: `FinResolve/frontend/src/components/LivingBusinessNetwork.tsx`
- **Focus Mode 2.0 & Command Center 2.0**: `FinResolve/frontend/src/components/GuardianFocusMode.tsx` & `ExperienceCommandCenter.tsx`
- **Extended Playwright E2E**: `FinResolve/frontend/e2e/guardian-experience.spec.ts`

---

## 4. Files With Potential Merge Conflicts Against `origin/main` (`8f4138d`)

Because `origin/main` advanced after `8254466` with Operator Auth/CORS fixes (`3edd7ca`), demo seeding (`9832f66`), and VNPAY Limited Sandbox (`8f4138d`), the following overlapping files will require careful manual merge resolution during final integration:

1. `FinResolve/frontend/src/components/ExperienceCommandCenter.tsx`
2. `FinResolve/frontend/src/lib/experience-api.ts`
3. `FinResolve/frontend/src/lib/experience-utils.ts`
4. `FinResolve/frontend/e2e/guardian-experience.spec.ts`
5. `MiniStore/frontend/src/components/StoreShell.tsx`

*(No backend files were modified on this branch, keeping backend merge conflict surface at zero.)*
