# Incident Intelligence Architecture (Prompt 15.4)

## 1. Architectural Principle: Read-Model Projection, Zero Parallel State

The **Business Incident Intelligence Layer** (`FinResolve/backend/app/incidents/`) is implemented as a pure, deterministic **read-model projection** over existing authoritative PostgreSQL tables (`AnomalyObservation`, `Case`, `Evidence`, `RecoveryCommand`, `ActionProposal`, `SupervisorJob`, `SupervisorActivity`, `CaseEvent`, `Verification`, `CommerceSourceBinding`).

It **does not** create a parallel incident state machine or duplicate source of truth, and **never** bypasses:
- Agentic Runtime (`app/supervisor/`)
- Policy Engine (`app/policy/`)
- Recovery Planner (`app/connectors/commerce_write.py`)
- Independent Verifier (`app/monitoring/service.py`)

```
Business Data & Telemetry (MiniStore)
  -> Anomaly Detection (D01..D08, CLAIM_VERIF, OPEN_STAT, OPEN_MV)
  -> Evidence Collection (AnomalyObservation + Case.evidence)
  -> Business Incident Intelligence Projection (app/incidents/{taxonomy,intelligence,grouping}.py)
  -> Scoped Incident Management API (/api/v1/experience/incidents/*)
  -> Customer-Centric Operations UI (Command Center 4.0, Incident Workspace, Incident Detail 4.0, EvidenceVisualizer)
```

---

## 2. Core Invariants

1. **Occurrence Identity & Strict Recovery Linkage**:
   - Each projected incident carries `occurrence_id = f"{anomaly.id}:occ:{anomaly.occurrence_count}"`.
   - Recovery commands are linked strictly by `RecoveryCommand.anomaly_id == anomaly.id`. Legacy commands that only share `case_id` without `anomaly_id` are explicitly tagged `linkage_confidence: "CASE_FALLBACK"` and never silently merged as primary proof.
2. **Root Cause Truthfulness**:
   - `root_cause.status` is strictly `UNKNOWN` | `SUSPECTED` | `CONFIRMED`.
   - `VERIFIED_RECOVERY` proves **state recovery**, NEVER root cause confirmation.
3. **No Premature Fraud or Loss Claims**:
   - `D04` (excessive refund), `D07` (unknown provider outcome / reconciliation conflict), and `CLAIM_VERIF` (contradicted or unreadable receipt) never declare confirmed fraud.
   - `business_impact.status` distinguishes `CONFIRMED`, `POTENTIAL`, and `INSUFFICIENT_DATA`.
4. **Safe Evidence-Based Grouping**:
   - Only operational/sync bursts (`D06`, `D08`, `OPEN_STAT`, `OPEN_MV_TRAFFIC_DEGRADATION_DIVERGENCE`) sharing `(session_id, merchant_id, world_epoch, category, reason_code)` within the correlation window are grouped as `RELATED_ALERTS` (never `CONFIRMED_SHARED_CAUSE`).
   - Independent financial disputes (`D01`, `D02`, `D04`, `D07`, `CLAIM_VERIF`) are never grouped across different orders.
   - Group lifecycle computes `PARTIALLY_RESOLVED` honestly when `0 < recovered_count < total_count`.
5. **Full-Window Time-Bucketed Analytics**:
   - `GET /api/v1/experience/analytics/timeseries` aggregates across the **entire** `[window_start, now]` span using fixed time buckets (instead of truncating to 600 newest rows), preserving metric semantics (`AVG` for RPS/error_rate, `MAX` peak for p95/outbox_lag) and emitting `null` for missing intervals so the frontend renders honest gaps.
6. **Strict Scope Security**:
   - Every `/incidents/*` endpoint validates `session_id == current_session.id`, scopes active lists to `world_epoch`, returns `404` on cross-session access, and scrubs sensitive keys from all technical payloads.
