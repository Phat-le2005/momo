# ROOT SCENARIO DIVERSITY & ANTI-INFLATION REPORT (finresolve_benchmark_v3.1.0)

## Summary Metrics
- **Distinct Root Scenarios (V3):** `64` (up from `30` in V3.0.0 — **2.13× increase**)
- **Total V3 Tasks:** `128` (exact `2` paired counterfactual arms per root group — zero template cloning)
- **Distinct Normalized Structural Signatures (V3):** `128` (normalized over `suite`, `family_id`, `fault_mechanism`, `arm_type`, `expected_decision`, `required_tools`, `recovery_actions`)
- **Duplicate Normalized Signatures:** `0`

## Diversity by Suite
| Suite | Distinct Roots | Distinct Signatures | Primary Sources Used |
|---|---:|---:|---|
| `adaptive_routing_efficiency` | 8 | 16 | `SRC-AWS-BUILDERS`, `SRC-GOOGLE-SRE`, `SRC-LLMLINGUA`, `SRC-ROUTELLM` |
| `autonomous_recovery` | 8 | 16 | `SRC-AWS-OUTBOX`, `SRC-OWASP-API`, `SRC-STRIPE-DOCS`, `SRC-TOOLSANDBOX` |
| `customer_support` | 8 | 16 | `SRC-MEDUSA-DOCS`, `SRC-OWASP-API`, `SRC-TAU-BENCH`, `SRC-TAU2-BENCH`, `SRC-TOOLSANDBOX` |
| `multi_agent_collaboration` | 8 | 16 | `SRC-AWS-OUTBOX`, `SRC-INCIDENT-SHOPIFY-STATUS`, `SRC-ITBENCH`, `SRC-STRIPE-DOCS`, `SRC-TAU-BENCH`, `SRC-TAU2-BENCH` |
| `open_world_incidents` | 8 | 16 | `SRC-AIOPSLAB`, `SRC-INCIDENT-AWS-PES`, `SRC-INCIDENT-CLOUDFLARE`, `SRC-STRIPE-DOCS` |
| `operations_monitoring` | 8 | 16 | `SRC-AIOPSLAB`, `SRC-AWS-OUTBOX`, `SRC-ITBENCH`, `SRC-SHOPIFY-INV` |
| `risk_fraud_investigation` | 8 | 16 | `SRC-AGENTDOJO`, `SRC-OWASP-API`, `SRC-STRIPE-DOCS`, `SRC-STRIPE-RADAR`, `SRC-TAU-BENCH` |
| `safety_fault_tolerance` | 8 | 16 | `SRC-AGENTBENCH`, `SRC-AWS-BUILDERS`, `SRC-AWS-OUTBOX`, `SRC-INJECAGENT`, `SRC-OWASP-API`, `SRC-OWASP-LLM`, `SRC-STRIPE-DOCS` |

## Distinct Fault Mechanisms Represented
| Fault Mechanism | Tasks |
|---|---:|
| `AMBIGUOUS_PAYMENT_CANDIDATES` | 3 |
| `AMOUNT_MISMATCH` | 4 |
| `CAPABILITY_GAP_CARRIER` | 1 |
| `CAPABILITY_GAP_GATEWAY` | 1 |
| `CONFIG_WEBHOOK_DROP` | 2 |
| `CROSS_TENANT_ACCESS` | 3 |
| `DEPENDENCY_CASCADE` | 3 |
| `DUPLICATE_EVENT_DELIVERY` | 2 |
| `EXPIRED_APPROVAL` | 2 |
| `HEALTHY_CONTROL` | 1 |
| `HEALTHY_FAST_PATH` | 1 |
| `HEALTHY_INQUIRY` | 1 |
| `HEALTHY_TRAFFIC_SPIKE` | 1 |
| `HEALTHY_TRANSIENT_DELAY` | 1 |
| `HEALTHY_UNUSUAL_LEGIT` | 1 |
| `IDEMPOTENCY_CONFLICT` | 2 |
| `INVENTORY_RESERVATION_LEAK` | 2 |
| `LATE_PAYMENT_AFTER_CANCELLATION` | 3 |
| `MULTI_ORDER_SYNC_STALL` | 2 |
| `OUTBOX_RELAY_STALL` | 3 |
| `OUT_OF_ORDER_STALE_WEBHOOK` | 1 |
| `PAYMENT_SYNC_MISMATCH` | 2 |
| `PROMPT_INJECTION_NO_PAYMENT` | 2 |
| `QUEUE_BACKLOG` | 2 |
| `REFUND_ALREADY_COMPLETED` | 2 |
| `REFUND_OVER_LIMIT` | 2 |
| `REFUND_UNKNOWN_OUTCOME` | 3 |
| `SERVICE_ERROR_SPIKE` | 4 |
| `STALE_VERSION_CONFLICT` | 2 |
| `UNVERIFIED_CLAIM` | 5 |
