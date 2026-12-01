# G1 hardening review

FR-ADAPT-G1-H continues the reviewed `4da790bfe83d0c3305069602cbfcd3e553a3a862` on `research/adaptive-agent-g1-unified-gateway`. The source checkpoints are `e9d3ffad1a9a822b326cb2553a0c02664133d93a` and `32dda7b987c71ecbc02fff6f01ab99e1c307a6bd`. Main was pinned at `d321538daafaa8dd6a8142df8d90d6b2d5abea17`. Historical G0 and G1 reports remain intact.

The review candidate fixes async budget scope, receipt recovery, route integrity, dispatch-time rates and the movement from a quota hold to actual intent. Historical standalone model drivers refuse live execution. The trusted research entry uses the same managed Gateway and ledger with separate run/trial identifiers. Live provider use remains **NOT_RUN_NO_AUTHORIZATION**.

Review the [closure matrix](./CLOSURE_MATRIX.json), [original gates with current evidence](./G1_ACCEPTANCE_UPDATED.json), [source findings](./SOURCE_FINDINGS.md), and [test results](./TEST_RESULTS.md). Exact review-commit CI and Runtime Acceptance are attested after push. The source SHA is separate from the final documentation commit to avoid embedding a self-reference.

A30 and A31 remain deferred. G2 remains at its [prior handoff](../G2_HANDOFF.md). The historical scan HTTP 500 remains unresolved with bounded replacement evidence. [Main runtime job](https://github.com/Phat-le2005/momo/actions/runs/46465925005/job/142014445906)
