# Product Research — Professional Incident Management & Operations Experience (Prompt 15.4)

- **Repository**: `https://github.com/Phat-le2005/momo`
- **Branch**: `feat/prompt-15-1-signature-experience`
- **Baseline Commit**: `235c431b3fd55b7d2398efdbaafc0889874d5b53`
- **Methodology**: Direct study of official product documentation, information architecture, and operational workflows across 6 industry-standard platforms (Datadog, PagerDuty, Sentry, Grafana, Stripe, Google SRE), mapped strictly against FinResolve AI's real backend detectors (`D01..D08`, `CLAIM_VERIF`, `OPEN_STAT`, `OPEN_MV`) and store-owner persona (non-technical Vietnamese business operators & competition judges).

---

## 1. Reference Products Analysis

### 1.1 Datadog Incident Management
- **Source**: https://docs.datadoghq.com/service_management/incident_management/
- **Strengths**:
  - Clear separation of **Incident Summary**, **Severity**, **Customer Impact**, **Affected Services**, **Timeline**, **Root Cause**, and **Resolution**.
  - Distinct **Root Cause Status** vs **Lifecycle State** (an incident can be `Resolved` while root cause remains under investigation).
  - Compact executive header answering "what broke, who is impacted, and what is the current status" in under 5 seconds.
- **Applied to FinResolve**:
  - Structured Incident Detail 4.0 with explicit sections A–H (`Tóm tắt`, `Điều gì đang sai?`, `Ảnh hưởng`, `Nguyên nhân`, `AI đang làm gì?`, `Bạn cần làm gì?`, `Trước & Sau`, `Timeline`).
  - Strict separation of `root_cause.status` (`UNKNOWN` | `SUSPECTED` | `CONFIRMED`) from `verification_verdict` (`VERIFIED_RECOVERY`).
- **Not Applied & Why**:
  - Multi-team on-call commander handoffs, Slack/Zoom war-room orchestration, and postmortem PDF workflows are unnecessary complexity for a single-merchant fintech demo.

### 1.2 PagerDuty AIOps
- **Source**: https://support.pagerduty.com/
- **Strengths**:
  - **Alert Grouping & Noise Reduction**: collapses bursts of related operational signals (e.g., 12 delayed outbox events) into one actionable Incident Group while preserving every underlying alert.
  - **Priority vs Actionability**: separates "needs human decision now" from "automated system handling".
- **Applied to FinResolve**:
  - Evidence-based `group_business_incidents()` that groups operational/sync bursts (`D06`, `D08`) within `(session_id, merchant_id, world_epoch, category, reason_code)` and computes honest `PARTIALLY_RESOLVED` progress (e.g. `Đã kiểm chứng 9/12 thông tin`).
  - Strict anti-overgrouping invariant: **independent financial disputes (`D01`, `D02`, `D04`, `D07`, `CLAIM_VERIF`) on different orders are NEVER merged**.
- **Not Applied & Why**:
  - Black-box ML alert clustering without deterministic auditability — FinResolve uses transparent, deterministic evidence-based grouping rules so judges can audit why alerts were grouped.

### 1.3 Sentry
- **Source**: https://docs.sentry.io/
- **Strengths**:
  - Issue-centric table showing exact error title, affected object count, frequency (`occurrence_count`), first/last seen, and clear distinction between **New**, **Regressed/Recurring**, and **Resolved**.
  - Fast server-side search, filtering, and pagination over issue history.
- **Applied to FinResolve**:
  - Professional **Incident Management Workspace** table with server-side pagination, search, category/status/severity filters, and occurrence identity (`{anomaly_id}:occ:{occurrence_count}`).
- **Not Applied & Why**:
  - Stack-trace frame viewers and source-map symbolication — FinResolve's users are store owners inspecting financial/business records, not software developers reading stack frames.

### 1.4 Grafana
- **Source**: https://grafana.com/docs/
- **Strengths**:
  - Full-window time-bucketed charts with **explicit data gaps** (broken line on missing intervals rather than misleading linear interpolation).
  - **Annotations / Incident Markers** overlaid directly on charts linking telemetry spikes to specific incidents.
- **Applied to FinResolve**:
  - PostgreSQL time-bucketed `/analytics/timeseries` covering the entire selected window (`5m | 15m | 1h | 24h | 7d`) instead of truncating at 600 newest rows, respecting metric semantics (`AVG` for RPS/error rate, `MAX` peak for p95/outbox lag).
  - Clickable incident markers on `BusinessCharts` that open the exact incident in `IncidentDetailDrawer`.
- **Not Applied & Why**:
  - PromQL/LogQL query builders and custom panel drag-and-drop editors — out of scope for business operators.

### 1.5 Stripe Dashboard
- **Source**: https://docs.stripe.com/
- **Strengths**:
  - Crisp, high-contrast financial typography (`tabular-nums`, exact VND amounts), clear comparison of **Paid vs Refunded vs Remaining**, and structured **Dispute Evidence** presentation without accusing customers of fraud prematurely.
- **Applied to FinResolve**:
  - Specialized `EvidenceVisualizer` for Payment, Refund, Receipt OCR comparison, Operational, and Inventory evidence.
  - Strict truthfulness: distinguishes *unverifiable*, *contradicted evidence*, and *confirmed fraud*.
- **Not Applied & Why**:
  - Card network chargeback submission forms (Visa/Mastercard) — FinResolve operates in the MiniStore/MoMo sandbox context.

### 1.6 Google SRE — Four Golden Signals
- **Source**: https://sre.google/sre-book/monitoring-distributed-systems/
- **Strengths**:
  - Focuses operational observability on **Traffic (RPS)**, **Latency (p95)**, **Errors (error_rate)**, and **Saturation (outbox_lag / unsynced backlog)**.
- **Applied to FinResolve**:
  - Directly maps to MiniStore's real measured telemetry (`rps`, `p95_latency_ms`, `error_rate`, `outbox_lag`, `unsynced_payments`).
- **Not Applied & Why**:
  - Synthetic CPU/RAM/disk saturation metrics — FinResolve NEVER fabricates infrastructure saturation metrics that MiniStore does not actually measure.
