# G1 design decisions

## One Gemini Gateway

The existing `GeminiGateway`, `GeminiStore`, admin API, and encrypted account store remain the application entry points. Legacy single-key generation now calls this same Gateway with a legacy route and retains the configured model and structured result shape. The key stays in the existing settings source. Managed requests route through the existing project/model quota and account registry. Gemini model catalog probes, key-lookup operations and generation probes have durable attempt IDs. ADC refresh is Google control-plane plumbing and the ledger records its enclosing key-lookup operation. The standalone benchmark harness is isolated research code and remains outside the production admission boundary.

| Owner | Responsibility |
| --- | --- |
| Model adapters | Prompt construction, compatible structured result and domain schema validation |
| GeminiGateway | Authorization, profile, count strategy, bounded route iteration, short dispatch lifetime, and shared provider entry |
| GeminiStore | Attempt status, quota windows, project queue, reconciliation, and transactions |
| gemini_budget | Resource accounting inside the GeminiStore transaction, projected Supervisor counters |
| gemini_provider | Fixed transport endpoint, typed provider errors and normalized response facts |
| PriceBook | Dated reference rate and Decimal arithmetic, without invoice attribution |
| Supervisor and specialist runtime | Trusted identity, inherited fences, deadline composition, local tool/replan caps and usage projection |

~~~mermaid
sequenceDiagram
    participant A as Model adapter
    participant G as Existing GeminiGateway
    participant S as GeminiStore/PostgreSQL
    participant P as Provider transport
    A->>G: Trusted scope and structured request
    G->>S: Reserve quota and resource exposure
    G->>S: Record guarded dispatch intent
    G->>P: Send one request
    P-->>G: Return usage and provider outcome
    G->>S: Settle by attempt ID
    G-->>A: Return only if active and within deadline
~~~

The PostgreSQL order is global resource advisory lock, project advisory lock, then scoped state and job fence. Reservation and quota footprint commit together. HTTP executes outside the transaction. Settlement uses the original attempt scope, and a stale response can update metering while its decision is rejected. Main's Supervisor counters remain a compatibility projection. Existing hooks continue serving non-Gemini provider and synthetic adapter paths.

Approval and write authority continue to live in FinResolve's domain policy and executor. Agent Memory remains advisory. No G2 Evidence pool or specialist B1 scheduling is included.
