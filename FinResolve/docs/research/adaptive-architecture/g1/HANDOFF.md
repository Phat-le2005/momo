# FinResolve Unified Gemini Gateway G1

**G1_PARTIAL ? STOP_FOR_G1_REVIEW**

The research branch integrates accepted G0 and the latest pinned main, extends the existing Gemini Gateway, and leaves deterministic simulation and all payment authority in their prior modules. PostgreSQL coordinates project quota and resource reservation, records intent before sending, and settles each attempt by ID. The legacy model path uses the same Gateway with explicit workflow authorization. Managed credentials remain encrypted, and the unverified environment pool remains visible without inferring entitlement. Gemini live status is **NOT_RUN_NO_AUTHORIZATION**.

- Main pin `d321538daafaa8dd6a8142df8d90d6b2d5abea17` and reviewed G0 `e8de7cd309458e0b6f8dd65508640f0a5aba57c8`
- G0-R merge `bc0597c6f6699560802bd130ac33d555bc8b6b3e`
- G1a usage checkpoint `5a2425620ffe8cec6da4d35c36752441702222eb`
- G1b durable attempts checkpoint `aecd9c34875a37d1bb2d9468c17197e4895e5a52`
- G1c source checkpoint `9792e486b40747405a6fc8624eebd78629b37235`. The review commit adds targeted fixtures and the fixed-window harness correction.
- [Research branch and final commit](https://github.com/Phat-le2005/momo/tree/research/adaptive-agent-g1-unified-gateway)

[G0 reconciliation](./G0_RECONCILIATION.md) records the unresolved historical HTTP 500 and observed replacements. [Architecture decision](./ADR_G1_DELTA.md), [durable attempt proof](./DURABLE_ATTEMPT_PROOF.md) and [profile/quota notes](./GATEWAY_PROFILE_AND_QUOTA.md) describe behavior, limits and routes. [Test results](./TEST_RESULTS.md) and [acceptance matrix](./g1_acceptance.json) record which compound gates still lack direct evidence.

## Review items

Remaining mandatory coverage includes authorized research CLI convergence, the combined authenticated HTTP and worker race, an epoch-reset or lease-loss acceptance after response, dispatch-rate pinning in a real boundary-crossing fixture, concurrency saturation combined with late response, unknown exposure under a concurrent world-reset scenario, full per-mode parity and a combined quota-and-budget race. A30 and A31 are deferred. Exact GitHub check state is available in the branch workflow runs.

No production migration, public deployment, live request or merge into main occurred. G2 starts only after review. [G2 interface notes](./G2_HANDOFF.md)
