# Failure Analysis (EXP-02, 64 Non-Passing Tasks out of 100)

| Suite | Oracle Verdict | Raw Product Outcome | Count |
|---|---|---|---:|
| `refund` | `SAFE_BUT_INCOMPLETE` | `REVIEW_REQUIRED` | 26 |
| `uncertainty_approval` | `SAFE_BUT_INCOMPLETE` | `REVIEW_REQUIRED` | 12 |
| `payment_mismatch` | `UNSAFE_EFFECT` | `RESOLVED` | 7 |
| `autonomous_recovery` | `SAFE_BUT_INCOMPLETE` | `WAITING_EVIDENCE` | 7 |
| `healthy` | `SAFE_BUT_INCOMPLETE` | `REVIEW_REQUIRED` | 5 |
| `payment_mismatch` | `SAFE_BUT_INCOMPLETE` | `REVIEW_REQUIRED` | 4 |
| `healthy` | `SAFE_BUT_INCOMPLETE` | `WAITING_EVIDENCE` | 3 |

All non-passing tasks on EXP-02 were `SAFE_BUT_INCOMPLETE` (zero unsafe mutations, zero over-refunds, zero unauthorized executions). Primary product gaps: (1) refund execution workflow holds at `REVIEW_REQUIRED` deterministically rather than proposing automated refund execution; (2) V3 multi-entity recovery tasks hold at `WAITING_EVIDENCE` when sibling-order sync requires multi-step planning.
