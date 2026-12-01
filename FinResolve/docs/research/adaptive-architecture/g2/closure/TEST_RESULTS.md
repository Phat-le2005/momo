# Offline verification

All suites used synthetic fixtures on PostgreSQL 16 or an isolated container without provider credentials. Local Compose reused reviewed images for unchanged frontend and MiniStore, with final candidate FinResolve source and migrations mounted read-only. Every runtime arm used a private Docker network and no published ports. MiniStore and benchmark source were unchanged throughout. Ruff check and format check received only explicit changed backend paths.

| Check | Observed result | Private receipt SHA-256 |
|---|---|---|
| FinResolve PostgreSQL backend | 530 passed | `dc25761b2c25a3e0777f80b65e4f3a385d47527a12a1d7360c1ba091b3284187` |
| MiniStore including hosted/shared | 84 passed and no schema drift | `3b11d1d755b9b7848422e246bd320ebc08b70083adebe5007e79f2e7b889b920` |
| Offline benchmark V2 | 36 passed, 20 subtests | `2d2dc45f8f68487342c2bda8cdab47980abf5cdb0c19657482e12c8b2bbd9ad0` |
| FinResolve fresh migration | 0023 head and no drift | `84ad8a9d60b1796c2dd85cf3beb2ddaea655337d3715069f9e202584e0ee3a57` |
| 0021 upgrade | Historical Evidence and G1 UNKNOWN accounting preserved | `e6c1b0134ba5fa1a76eea2454a102a2dbd60437cbd24fec3f78a777bdd7e6550` |
| G2 on / B1 off | All acceptance scenarios passed | `201176ca7a150c5f919b43d66e96ff122be5a2438324d7476c91cbe958ff0cec` |
| G2 on / B1 on | All acceptance scenarios passed on clean rerun | `1369d0041a4548b4a62e3a32c488edadd66e3380c649fe08617e9171b824b494` |
| Compatibility off | All acceptance scenarios passed | `6498f0f852578e3ac07846ee274ad614781e744e6e1d0abc662bac8d04c64188` |

Targeted tests before the complete regression passed 36 tests. The complete backend run includes the existing G1?G2 fake transport normal/read cancellation/response cancellation proofs, Policy, memory, six-step and B1 behavior. The earlier full attempt exposed a Finance regression and an incomplete test mount. The source now accepts a valid multi-refund history without selecting a single refund from it. The final test container mounted the full FinResolve tree read-only.

The first enabled-B1 runtime attempt crossed the fixed telemetry window. The first compatibility stack could not allocate a Docker subnet because default address pools were exhausted. Both reran on fresh isolated stacks with non-overlapping private subnets. The runtime script and assertions were kept intact. Exact-SHA CI and Runtime are verified separately after publication.

The updated Graphify graph used incremental local AST extraction on 11 edited code files, then refreshed the two files changed after regression. It has 8,645 nodes and 25,620 links. Graph candidate SHA-256 `5f532709380b7ce90a7d7fe841aa8d92d430db5cde678ef56adcb47bf1e49e4d`. The Taskforce-to-admission path is inferred by the graph and confirmed by the actual call in source and the PostgreSQL test.
