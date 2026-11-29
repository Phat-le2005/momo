# FinResolve Challenge Arena Architecture (Prompt 16)

## 1. End-to-End Runtime Flow
```
Judge Browser (/experience/sandbox)
  │  (X-Demo-Session ONLY — zero admin/service/chaos keys in browser!)
  ▼
FinResolve API (/api/v1/experience/sandbox/*)
  │  _require_active_controller_binding() + LOCAL_MOCK + idempotency + conflict guard
  ▼
Challenge Controller (app/judge/controller.py)
  │  Server-to-server X-Chaos-Admin-Key -> MiniStore /api/chaos/inject or /controls/traffic-load
  ▼
MiniStore Sandbox DB & Telemetry (Real business data mutated)
  │
  ▼ (Zero hints / zero direct Case creation!)
Continuous Monitor -> Detectors D01..D08 & Open-World -> Intelligent Triage -> Agentic AI -> Policy Engine -> Independent Verifier
  │
  ▼
Independent Oracle (app/judge/oracle.py) -> Sanitized Experiment Results
```

## 2. Public Arena API Contract (`/api/v1/experience/sandbox/*`)
- `GET /sandbox/capabilities`: truthful real-time capabilities, limits, disabled reasons, active run ID.
- `GET /sandbox/runs`: sanitized history scoped to session.
- `GET /sandbox/runs/{run_id}`: sanitized live run + baseline + unified real timeline + linked incidents.
- `POST /sandbox/runs`: idempotent start (`mode=CUSTOM|BLIND`) with active controller authorization.
- `POST /sandbox/runs/{run_id}/stop`: emergency stop (`ABORTED`, halts in-flight traffic load).
- `POST /sandbox/runs/{run_id}/evaluate`: runs Independent Oracle and unlocks results/answers.
- `POST /sandbox/runs/{run_id}/cleanup`: scoped outbox cleanup via MiniStore `/api/chaos/controls/restore-scoped`.
