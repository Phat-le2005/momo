# ZaloPay Shared Sandbox handoff

**SHARED_SANDBOX_PRODUCT_PARTIAL** on `feat/zalopay-shared-sandbox-integration`.

- Base `bc40d7e6ee516131639e7c29c3caedbc9727d227`; Query/worker runtime `92a1c3a89df534f2435a74da6c8222f2c3c6c61f`; code and tests pushed for CI `3095ef22494c5976ff02c98e5206e6688c05db43`.
- Local provider run: 3 product Creates, 6 Queries, 0 accepted callbacks. Worker payment and once-only synthetic order sync verified. Merchant paid Query unconfirmed and Merchant-triggered synthetic sync incomplete. Unpaid control verified.
- FinResolve isolated read-only browser view passed. Shared outcomes remain separate from owned evidence, financial totals and recovery authority.
- PostgreSQL regression group passed 40 tests. The strengthened Shared-only suite then passed 25 tests. Migration, loopback Compose and browser evidence are linked below.
- Review candidate only. Shared runs in its own local deployment. No automatic merge or public deployment. See limitations before changing release status.

## GitHub Actions

- [FinResolve CI](https://github.com/Phat-le2005/momo/actions/runs/46431455677) on `3095ef22494c`: success.
- [Runtime Acceptance (Docker Compose)](https://github.com/Phat-le2005/momo/actions/runs/46431455987) on `3095ef22494c`: success.

[Branch Actions](https://github.com/Phat-le2005/momo/actions?query=branch%3Afeat%2Fzalopay-shared-sandbox-integration) shows the latest documentation-inclusive push.

[Architecture](./ARCHITECTURE_DECISIONS.md) ? [Sources](./SOURCE_REVIEW.md) ? [Acceptance](./ACCEPTANCE_MATRIX.md) ? [Live evidence](./LIVE_EVIDENCE.md) ? [Local runbook](./LOCAL_RUNBOOK.md) ? [Policy P2 draft](./ZALOPAY_POLICY_DELTA.md) ? [Remaining blockers](./REMAINING_BLOCKERS.md)
