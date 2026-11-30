# Remaining limitations

Product status `SHARED_SANDBOX_PRODUCT_PARTIAL`.

- The Merchant path returned 3/0 twice, then 2/-217. ZaloPay lists -217 as BANK_ERROR. The operator's Checkout report and provider API state diverged. The underlying processor reason remains unresolved.
- Exactly-once confirmation was not demonstrated live after a timely Merchant observation. The paid Worker case and the PostgreSQL fixtures exercise the shared ledger path.
- The owned ZaloPay Sandbox and owned callback live path require credentials from the provider.
- Shared callback and refunds are disabled by design. Public deployment and Agent-triggered Query are outside this profile.
- The live request budget was three Creates. No fourth order was dispatched to force a positive result.
