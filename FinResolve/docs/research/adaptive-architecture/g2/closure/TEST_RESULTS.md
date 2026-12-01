# Offline verification

All suites used synthetic fixtures on PostgreSQL 16 or an isolated container without provider credentials. Local Compose reused reviewed images for unchanged frontend and MiniStore, with final candidate FinResolve source and migrations mounted read-only. Every runtime arm used a private Docker network and no published ports. MiniStore and benchmark source were unchanged throughout. Ruff check and format check received only explicit changed backend paths.

| Check | Observed result | Private receipt SHA-256 |
|---|---|---|
| FinResolve PostgreSQL backend | 532 passed | `5252dcfcbb26523e4aa3879d2c5811940513c4505bcb7f17d8edefab2c233cc6` |
| MiniStore including hosted/shared | 84 passed and no schema drift | `3b11d1d755b9b7848422e246bd320ebc08b70083adebe5007e79f2e7b889b920` |
| Offline benchmark V2 | 36 passed, 20 subtests | `2d2dc45f8f68487342c2bda8cdab47980abf5cdb0c19657482e12c8b2bbd9ad0` |
| FinResolve fresh migration | 0023 head and no drift | `84ad8a9d60b1796c2dd85cf3beb2ddaea655337d3715069f9e202584e0ee3a57` |
| 0021 upgrade | Historical Evidence and G1 UNKNOWN accounting preserved | `e6c1b0134ba5fa1a76eea2454a102a2dbd60437cbd24fec3f78a777bdd7e6550` |
| G2 on / B1 off | All acceptance scenarios passed | `5c6c9cb95507ea83d502126ce123d57bc04a289c99915f228253052a5909889a` |
| G2 on / B1 on | All acceptance scenarios passed on clean rerun | `e5d24e902a51e57bca4ecf181d296f448835c7e5c6fdfea8851f9979e3bb0ce5` |
| Compatibility off | All acceptance scenarios passed | `f8728ed391bac3a168e16e75d58cf17a857b7b1288e967cad939beb2d3d3743f` |

Targeted tests before the complete regression passed 36 tests. The final regression includes two added PostgreSQL crash-boundary tests. A diagnostic attempt with overlapping suites was discarded after discovering a shared fixture database in the harness. Both suites were re-run against dedicated databases. The supplementary Taskforce suite with shared reads enabled passed 10 tests. The 12-Case I03 scenario still reaches the inherited 12-read incident cap and waits for evidence, reproduced independently on the reviewed base. The missing-refund case keeps NOT_FOUND on the wire while recovery and refund conclusions remain UNKNOWN. The mandatory full suite uses the default flags. The complete backend run includes the existing G1?G2 fake transport normal/read cancellation/response cancellation proofs, Policy, memory, six-step and B1 behavior. The earlier full attempt exposed a Finance regression and an incomplete test mount. The source now accepts a valid multi-refund history without selecting a single refund from it. The final test container mounted the full FinResolve tree read-only.

The first enabled-B1 runtime attempt crossed the fixed telemetry window. The first compatibility stack could not allocate a Docker subnet because default address pools were exhausted. Both reran on fresh isolated stacks with non-overlapping private subnets. The runtime script and assertions were kept intact. Exact-SHA CI and Runtime are verified separately after publication.

The updated Graphify graph uses incremental local AST extraction on 11 edited code files. The follow-up re-indexed the race tests and the Taskforce file changed for descriptive absence. It has 8,658 nodes and 25,647 links. Graph candidate SHA-256 `66b46cf8b91c5d917525de5a1c9c411bad3efc54edf183c93ea2a9a0475f5bf4`. The Taskforce-to-admission path is inferred by the graph and confirmed by the actual call in source and the PostgreSQL test.
