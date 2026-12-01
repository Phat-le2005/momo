# PostgreSQL attempt evidence

| Scenario | Observed fixture outcome |
| --- | --- |
| Worker plus authenticated sync/async HTTP | Same session and canonical Incident across distinct case IDs. One claimed worker send, zero for the competing HTTP path. |
| Reset, stolen claim, expired lease | Held fake response returns 25 tokens. Old attempt settles and the caller receives a stale-scope error. |
| Recovered late receipt | UNKNOWN retains conservative 100 input / 200 output. A valid original receipt refines to 50 input / 12 output. Duplicate is idempotent. |
| Rate boundary | Reserve exposure is USD 0.0006900. Dec 31 intent settles at USD 0.0003315. Jan 1 intent settles at USD 0.0006630. No invoice attribution. |
| Quota rollover | One pending hold counts across Pacific midnight. One actual intent timestamps the new window. A second contender remains unadmitted. |
| Combined race | Two spawned processes, two keys, one project, one shared session. Quota-first and budget-first denials both yield one generation. Failure before commit leaves no dispatched footprint. |
| Saturated permit | One fake HTTP stays inside its lease. The second reaches no transport, releases its reservation and raises typed concurrency denial. Late first receipt retains 32 tokens. |
| Concurrent unknowns and reset | Two synthetic ReadTimeouts retain exposure. Third attempt is refused after reset. |
| Research route | Unauthorized request sends zero. Authorized research sends one generation and consumes the shared last slot. App loses with zero sends. |

These are sanitized PostgreSQL 16 fixture observations. No prompt, key, billing account or payment identifiers are included. No proof claims exactly-once network delivery.
