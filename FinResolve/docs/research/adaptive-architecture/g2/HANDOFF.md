# G2 shared evidence and B1 review

**G2_PARTIAL** · **NOT_RUN_NO_AUTHORIZATION**

- Research branch `research/adaptive-agent-g2-shared-evidence-b1`
- Accepted G1 `635bc348f1bbb4af0aa69e3841cafef948dba51b`
- Source checkpoint `79407a10c5b327bea2f1d20b540dcb41d5a37fe6`
- Observed main `d321538daafaa8dd6a8142df8d90d6b2d5abea17`, an ancestor of G1
- Mandatory offline criteria `11 PASS / 28 BLOCKED / 1 NOT_RUN` in the committed matrix before remote attestation

The implementation adds scoped PostgreSQL read attempts and consumer links for managed simulator investigations, simulator order-version cache reuse, one-use server refresh tickets, a typed context projection and a specialist adapter to the existing B1 scheduler. Legacy single and batch readers share admission where the caller can release its transaction. The same classifier separates policy and experience from facts on both runtimes. Gemini G1 remains the only inference gateway. The existing ZaloPay Shared restrictions and payment write contracts remain in force.

The three G2 flags default to false. See [test results](TEST_RESULTS.md), [gate matrix](g2_acceptance.json), and [migration and rollback](MIGRATION_AND_ROLLBACK.md). The matrix identifies remaining positive external attestation, completeness and conflict projection, ticket dispatch, crash and cap saturation, and combined G1/G2 acceptance work.

Full runtime validation uses only synthetic fixtures. No paid inference, provider payments, AEA activation, or public deployment. Historical main HTTP500 coverage stays as recorded in the accepted G1 handoff.

**STOP_FOR_G2_REVIEW**
