# Exception-Driven Operations Architecture (Prompt 15.6)

## Principle: Quiet When Healthy, Intelligent When Uncertain, Proactive When Necessary

### 1. Three Distinct Data & UX Planes
- **Business Records (`/api/v1/experience/business/*`)**: Authoritative MiniStore orders, payments, refunds, and inventory (1 unique row per entity). Healthy records render cleanly without noisy badges or alerts.
- **Incident Records (`/api/v1/experience/incidents/*`)**: Only genuine anomalies or unresolved operational exceptions. Default view shows `ACTIVE` incidents; verified recoveries move to `RECOVERED` history.
- **User Notifications**: Strictly exception-driven; never emits toasts for normal orders, normal payments, or healthy monitor scans.

### 2. Four-Tier Processing Pipeline
1. **Tier 1 — Continuous Monitoring (Zero LLM)**: Polls MiniStore orders, payments, refunds, inventory, events, and telemetry.
2. **Tier 2 — Deterministic Verification (`triage_anomaly`)**: Evaluates `D03` (fulfillment overdue → `BUSINESS_ACTION_REQUIRED`), `D06` (pull-recovered sync delay → `DETERMINISTIC_CHECK`), and `D08` (threshold breach → `DETERMINISTIC_CHECK`) without invoking LLM.
3. **Tier 3 — Controlled Automatic Recovery**: Routes clean `D01` payment-order sync mismatches through Policy Engine + Idempotent Signed Command + Independent Verifier.
4. **Tier 4 — Agentic AI Investigation**: Reserves LLM reasoning for `D02`, `D04`, `D05`, `D07`, `CLAIM_VERIF`, `OPEN_STAT`, `OPEN_MV`, and `UNKNOWN_ANOMALY` — complex financial/receipt conflicts and Open-World anomalies.
