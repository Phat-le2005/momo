# G0 interface freeze

| Next interface | Reuse in baseline | Boundary and compatibility |
|---|---|---|
| ExecutionScope | `RuntimeExecutionContext` job/claim/session/epoch in telemetry and Supervisor, `AgentRunState.scope_contract` source and role fields | Server derives scope. Nested planner must preserve job claim/epoch/cancellation, activity and speculative result discard. Direct API may have session scope only. GAP-01 is a blocking fixture before enabling this composition. |
| ModelRequest / ProviderAttempt / ProviderUsage | `LLMModelAdapter._invoke_provider`, `LlmRequestDescriptor`, `LlmInvocationRecord`, StructuredJsonInvocationResult | Logical turn and immutable physical Attempt ID have separate results. Keep old adapter result consumed by legacy runtime while introducing normalized fields and completeness. Unknown differs from zero; returned usage is retained even for invalid JSON/truncation. |
| Durable budget authority | Existing SupervisorState counters and PG locking, BudgetNode facade, concurrency leases | G1b reserves under session/incident/task/attempt atomically. One owner of admission and retry, explicit IDs for release/settlement, retain dispatched unknown exposure. Keep existing admission until parity is measured. No G0 migration. |
| Evidence / obligation | Current case Evidence/Observation, `AgentRunState`, Finance evidence/reconciliation and validators | Extend authoritative store and scope/digest/version checks. General Evidence Gap interface is INTERFACE_PENDING in this pinned tree. Do not create a competing engine. Decision sufficiency and action readiness remain separate. |
| ReadBatch | `ReadTaskSpec`, `TaskOutputRef`, `validate_task_graph`, `ReadTaskScheduler.execute_graph` | Only B1 schedules reads. Flat specialist requests can become nodes with no edges after G2. Revalidate role ∩ grant ∩ source after typed ref resolution and preserve context/budget/fence. |
| Task/Handoff | `AgentDefinition`, `AgentHandoffRequest`, Finance validator and result builder | Proposal only. Future coordinator handles work identity, dedup, dependency, expiry, budget and state. Role output does not dispatch peers directly. |
| Recovery | Existing PolicyEngine, approval digest, commerce_write and independent verifier | Verify same-source preconditions and postconditions, explicit writes and idempotency. Preserve LOCAL_MOCK, owned providers and Shared non-authority. |

Frozen pricing ownership: provider adapter records raw metadata/known fields, normalizer maps completeness, versioned PriceBook derives a reference estimate and ledger records authoritative reservation/exposure. Actual billed amount needs separate billing evidence. Do not reuse a historical price as current authority.

Rollout remains default off. G1a changes usage and price interfaces before G1b composes contexts and persists reservation state. G1c tiers/models/quotas require approved project and data policy. G2 Evidence Gap/B1 remains separate from G1.
