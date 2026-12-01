# Execution proofs

Use the PostgreSQL tests in [test_adaptive_base.py](../../../../backend/tests/test_adaptive_base.py).

| Scenario | Expected and observed controls |
|---|---|
| Actual two-process read barrier | Lead and Finance workers reached the tool call concurrently. Two physical receipts shared one Incident budget. Risk waited for Finance, then stopped at the read cap. |
| Last-slot barrier | Two distinct workers reached admission together. One got a physical receipt and one stopped at the cap. The active Supervisor pointer cleared after the queue completed. |
| Lease recovery | A deterministic interruption after checkpoint left a running child. The replacement Supervisor claim recorded DISPATCH_UNKNOWN, without adding a read or repeating the prior dispatch. |
| Material change | The normal idle Supervisor poll queued a single continuation after the normalized scoped payment changed. No explicit caller wake was needed and unchanged input created no further work. |
| Typed evidence dependency | A substituted consumer from another Case was rejected before the Risk read. Receipt links require the same Case and physical run. |
| Registry and verifier | An unrelated registered evaluator ran through a queued child. A second registered ORDER_SYNC variant was denied with a forged binding and verified with its actual binding and explicit approval. |
| Identity discovery | B1 followed a single candidate with a payment record read. For an ambiguous candidate set, exactly one tool read ran and the dependent read was skipped. |

Existing MiniStore HTTP, browser traces and schema smoke at the reviewed parent remain historical evidence. Current exact workflow and local integration results are recorded independently in the checkout attestation and GitHub Actions.
