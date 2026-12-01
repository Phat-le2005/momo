# Execution proofs

All records and scopes were synthetic. PostgreSQL 16.16 and a private Docker network were used.

| Lane | Observed |
|---|---|
| Separate Supervisor Worker | Coordinator and specialist B1 flags enabled. AgentTask received WAITING_APPROVAL after 3 logical and physical reads, with 0 model calls. |
| Chromium | Agent Console overview, run details and events responded 200. The DOM showed ADAPTIVE_TOOL_RESULT and get_payment_record. The unchanged frontend image used a loopback API relay. |
| Recovery | Explicit HTTP approval 200, then RESOLVED, PAID, and one PASSED verification. The focused worker suite additionally asserts VERIFIED_RECOVERY and denial after refund drift. |
| Model read plan | One mock model call. Existing B1 dispatch ran payment then its typed refund-history dependent. 4 total physical reads, REVIEW_REQUIRED and no proposal. A foreign alias leaves 2 initial reads. Disabled or unknown specialists send 0 model requests. |
| MiniStore connector | Real service HTTP, authenticated scoped list (empty) 200, wrong key 403, wrong epoch 409. The Coordinator itself stays simulator-only. |

Cross-agent handoff and complete two-process budget/claim overlap remain open. Private session, deployment paths and IPs are omitted.
