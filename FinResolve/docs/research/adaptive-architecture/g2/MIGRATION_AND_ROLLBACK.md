# Migration and rollback

FinResolve moves from `0021_gemini_durable_attempts` to additive revision `0022`, with a single head. The new tables reference existing sessions and Cases. No payment or G1 accounting schema was changed. MiniStore keeps its existing `0007` migration.

The compatibility flags are `AGENT_SPECIALIST_B1_ENABLED`, `AGENT_SHARED_READS_ENABLED` and `AGENT_SEMANTIC_CONTEXT_ENABLED`. All default false. Set them false to disable these research paths while retaining the forward-compatible schema and evidence history. The classifier and refresh safety checks still apply. The compatibility mode has the prior local Governor. Do not apply a destructive downgrade to a database with read evidence, and do not assume mixed deployments with divergent admission settings are safe.
