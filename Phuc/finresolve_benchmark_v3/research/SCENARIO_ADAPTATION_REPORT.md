# SCENARIO ADAPTATION REPORT (finresolve_benchmark_v3.1.0)

## Adaptation Strategy by Provenance Type
- **`ADAPTED_FROM_BENCHMARK`** (`0` tasks): Structural fault patterns and evaluation protocols adapted from `AIOpsLab`, `ITBench`, `τ-bench`, `τ²-bench`, `AgentBench`, `AgentDojo`, `InjecAgent`, `RouteLLM`, `LLMLingua`, and `DeathStarBench` (workload pattern only) into FinResolve's payment/order/outbox/inventory domain.
- **`DERIVED_FROM_OFFICIAL_DOCS`** (`0` tasks): Engineering invariants derived from `Stripe Docs`, `Stripe Radar`, `AWS Outbox`, `AWS Builders' Library`, `Shopify Inventory`, `Google SRE`, `Kubernetes Docs`, `OWASP API`, `OWASP LLM`, and `Medusa Docs`.
- **`DERIVED_FROM_REAL_INCIDENT_REPORT`** (`0` tasks): Incident archetypes derived from public postmortems (`AWS PES`, `Cloudflare Blog`, `Shopify Status`).

## Strict Separation of Source Facts vs Adaptation Assumptions
Every private contract explicitly separates:
- `source_provenance.source_facts`: verifiable statements directly supported by the primary source.
- `source_provenance.adaptation_assumptions`: FinResolve-specific synthetic schema/currency/policy assumptions (e.g., VND amounts, `SimOrder`/`SimPayment` tables, approval thresholds).
- `source_provenance.original_task_id`: real upstream task identifier when applicable, or `"NOT_APPLICABLE"` for documentation/postmortem sources (never internal FinResolve candidate IDs).
