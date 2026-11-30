# ZaloPay Shared Sandbox design

The same HostedSandboxAdapter creates a durable payment intent before calling Gateway v2. Its Shared binding requires an explicit local demo profile, the published trial app and the fingerprint of its published request key. It uses a domain-separated binding ID and persists the credential scope at creation. PostgreSQL prevents updates to that scope. Existing owned binding IDs retain their original digest. Historical rows with no scope require a recognizable pre-scope intent and binding evidence. A provider name or a success status alone is insufficient.

| Dimension | Shared demo |
|---|---|
| Outcome | A paid Query may set the isolated payment to `SUCCEEDED` and let Commerce Worker confirm the synthetic order. |
| Provenance | `SHARED_SANDBOX`, `ZALOPAY_SHARED_QUERY`, `SHARED_PROVIDER_API`. Durable attempt distinguishes `MERCHANT` from `COMMERCE_WORKER`. |
| Trust | Demo verification only. `signature_verified=false`, `authority_verified=false`, `authoritative_success=false`, owned `verified_sources=[]`. |
| Effects | The worker uses the existing reservation, voucher and stock transaction. Expired and canceled orders stay canceled. Shipment, refund and recovery writes are denied. |

- The server selects the test card method with an empty bank code. Both Create and resume enforce exact approved HTTPS hosts and the `/openinapp` path. The application supplies the originally recorded provider reference and amount. An uncertain Create schedules reconciliation of the original intent without dispatching another Create.
- Both Query callers acquire the same Order → Payment locks, reserve the same eligible checkpoint and use a fenced lease. The accepted observation and query history finish in a single transaction. Query status and demo sync eligibility have separate checks.
- The isolated Compose project owns its DB, network, receipts and service credentials. The API validates loopback origins, a dedicated database name, and disabled public and financial integration settings. Shared events remain in local audit storage with no delivery mapping. The outbox claim path also rejects Shared events. Shared revenue is excluded from normal totals and Shared orders are excluded from fulfillment.
- FinResolve renders one server-side read-only view using scoped MiniStore service GETs in the isolated instance. It rechecks Shared scope and false authority before displaying status or actor. The environment key stays server-side and the route is unavailable by default. No changes to Agent Runtime, B1, Parallel Read DAG, AEA, connector contracts, active policies, the Competition Compose file or other provider profiles.

The published callback key was excluded from this profile. Even a matching MAC with that key would be reproducible by anyone who can read the documentation. A separate prototype and promotion into the owned authority checks were both unsuitable for this demo.
