# G0 handoff

**G0_COMPLETE · STOP_FOR_G0_REVIEW**.

- Branch `research/adaptive-agent-g0-baseline`. Code candidate `403aa505504f4b48bb6d77025d8755300bf8b648` with main `617620e`, B1 `78be43c` and Finance `e4dcf31` as ancestors. The final branch tip adds the handoff and one characterization test for PG fallback settlement. Runtime source is identical to this code candidate.
- FinResolve full PostgreSQL regression 392 passed. MiniStore 40 passed including ZaloPay Shared and migration 0007. Benchmark V2 33 passed plus 20 subtests. Both isolated Compose acceptance variants passed.
- The twelve gaps are characterized. The key G1 dependencies are real parent-fence composition, preserving provider usage fields, and exact per-attempt settlement. Opt-in flags stay off by default.
- Graphify is available to Codex locally. AST graph and incremental cache stay outside Git, with evidence in [Graphify](./GRAPHIFY.md).
- Zero live model or payment requests. The Competition and ZaloPay environments were separate from this task. Shared stays non-authoritative and the recorded product status remains `SHARED_SANDBOX_PRODUCT_PARTIAL`.

[Branch](https://github.com/Phat-le2005/momo/tree/research/adaptive-agent-g0-baseline) · [20-gate matrix](./g0_acceptance.json) · [Baseline](./ARCHITECTURE_BASELINE.md) · [Integration](./INTEGRATION_DIFF.md) · [Tests](./TEST_RESULTS.md) · [Gaps](./GAP_CHARACTERIZATION.md) · [Interfaces](./INTERFACE_FREEZE.md) · [G1 handoff](./G1_HANDOFF.md)
