# Focused execution evidence

Real PostgreSQL and Supervisor jobs, mock model transport and synthetic sources.

| Scenario | Observed |
|---|---|
| Fast Path | Exact simulator payment recovery waits for explicit approval. Existing executor and independent read-back produce one verified result. |
| Lead to Finance | Two separately claimed jobs. The Lead creates a typed B1 payment-to-order dependency and publishes scoped physical evidence. Finance receives bounded flags, reads refund history, and returns to a review disposition. |
| Lead to Critic | Amount contradiction selects Critic only. The scoped read completes and returns review without a proposal. |
| G1 and B1 across two processes | Both worker processes enter mocked G1 dispatch together. With a one-call shared budget only one generation and one subsequent read dispatch. Durable usage settles with zero outstanding reservations. Separate B1 barrier and last-slot tests also pass. |
| Restart and cancellation | A replacement claim resumes the persisted plan using the settled G1 receipt without another model call. In the unknown-dispatch control it declines replay. Explicit cancellation retires pending children. |
| Stale and wrong scope | A payment change while the model reply is in flight blocks B1 and the handoff. A different Case consumer cannot authorize a dependent read. |
| Extension | Test-only objective generates work in the actual queue. Alternate recovery skill binding is selected by the registry and verified through Policy, approval and read-back. |

Related test nodes and remaining compound requirements are in [ACCEPTANCE.json](ACCEPTANCE.json).
