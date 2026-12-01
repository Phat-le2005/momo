# Causal and race proofs

The PostgreSQL test kills independent processes after reservation and after dispatch. An expired reservation can refund once. A physical start stays charged when the process dies. A recent orphan is fenced for the existing 30-second operation bound even after acquiring its advisory lock. Aged orphan attempts with owner loss settle UNKNOWN and stay in the audit ledger. The replacement must perform its own read.

Publication checks owner connection health and uses a RUNNING-only compare-and-set. The existing order-version and session-epoch races retain a redacted late audit envelope without exposing a reusable result. Cancellation of a waiting follower does not release another caller's physical permit. Separate scheduler counts now identify worker start, actual physical dispatch, cache hit and follower.

Exact versioned order projections can use cache. Tests exercise an expired hit, a timeout, physical rechecks of a missing order and a positive read after actual PostgreSQL insertion. No negative cache is enabled without insertion/absence validity. B12 is covered.

Still open: process termination at the database commit boundary, advisory-connection loss while an external read remains in flight, combined concurrent refresh/grant/credential revalidation, application material revision and wakeup CAS, and specialist precharge reconciliation. A conservative UNKNOWN conflict does not prove a legitimate temporal transition.
