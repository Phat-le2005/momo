# Source findings

| Finding | Source disposition |
| --- | --- |
| F1 | Async execution previously entered the runtime directly. It now captures the epoch at authenticated enqueue, binds the canonical incident or case subject, and suppresses stale lifecycle events. Business model adapters require a durable scope. The historical benchmark CLI no longer has a standalone live send. |
| F2 | Reserve-time reference previously served as the billed estimate basis. The immutable dispatch snapshot is now taken under the resource lock from the current route and clock. Original conservative reservation remains documented independently. |
| F3 | A RESERVED row previously had a dispatch timestamp. Pending quota holds now apply throughout their lifetime, and the intent transition moves the hold into the current window. Dispatch revalidates route/account, entitlement, and quota. The same key cannot obtain a new quota window by changing between legacy and managed modes. |
| F4 | Reproduced route mismatch and discarded genuine late receipt in PostgreSQL on the reviewed source. After recovery, one original durable receipt may refine usage. Subsequent conflicting receipts flag the row and preserve previously recorded values. |
| F5 | The existing fail-fast permit contract is used by both managed and legacy paths. PostgreSQL advisory lock wait is bounded by the dispatch deadline. Late usage settles while the response is discarded. |
| F6 | Transport/SUCCESS metering, JSON decoding and plan validation are stored separately. The API result contract and administered projects remain stable. |

Baseline characterization `test_dispatch_rejects_mismatched_attempt_route` failed because no error was raised. `test_receipt_after_recovery_refines_exposure_once` left UNKNOWN rather than recording the known receipt. Both findings were reproduced before changing the store.

The isolated research entry remains opt-in and synthetic-only. It is a trusted backend entry point and not a public route. Existing standalone CLI live commands are disabled pending an approved evaluator integration. The historical oracle, dataset partitions and reports are preserved.
