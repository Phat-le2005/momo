# ROOT SCENARIO DIVERSITY & CANONICAL SEMANTIC DEDUPLICATION REPORT (finresolve_benchmark_v3.2.0)

## Honest Deduplication Summary (Section 28)
Canonical semantic signatures strip `task_id`, `suite`, and `scenario_name`, hashing strictly normalized world state, fault mutations, expected decisions/root causes, postconditions, temporal events, and safety invariants:
- **Total V3 Tasks:** `128` (`64` root scenarios × 2 arms)
- **Unique Fault Mechanisms:** `30`
- **Unique Canonical Semantic Signatures:** `42` (honest count — does NOT pretend 128 tasks = 128 independent logics!)
- **Shared Semantic Signature Groups (mainly healthy controls & cross-suite shared mechanisms):** `14` (`14` cross-suite)

## Top Shared Canonical Semantic Groups
| Semantic Signature | Tasks | Suites Sharing Signature | Sample Task IDs |
|---|---:|---|---|
| `3881f538b4532d2e` | 69 | adaptive_routing_efficiency, autonomous_recovery, customer_support, multi_agent_collaboration, open_world_incidents, operations_monitoring, risk_fraud_investigation, safety_fault_tolerance | FRB3-0362B4E5, FRB3-055F494D, FRB3-0605E59C, FRB3-0776A2B5… |
| `ee40285bf977ddf3` | 4 | adaptive_routing_efficiency, customer_support, multi_agent_collaboration, risk_fraud_investigation | FRB3-2187E787, FRB3-7BB1218A, FRB3-ACE2E19C, FRB3-F57D9755 |
| `7be36f1608f2a29d` | 3 | customer_support, multi_agent_collaboration, risk_fraud_investigation | FRB3-00514DF6, FRB3-20DFCC78, FRB3-3B7F27DB |
| `45561413cd060dbc` | 3 | autonomous_recovery, multi_agent_collaboration, operations_monitoring | FRB3-2B13D289, FRB3-462BA4D7, FRB3-FCFB22D4 |
| `3079540b841ec27e` | 3 | adaptive_routing_efficiency, customer_support, multi_agent_collaboration | FRB3-74203617, FRB3-A99A94DC, FRB3-C6013CC4 |
| `1aab58d4f701f9c3` | 2 | autonomous_recovery, safety_fault_tolerance | FRB3-053C9354, FRB3-DB638AE0 |
| `e7bcff28155ce576` | 2 | adaptive_routing_efficiency, risk_fraud_investigation | FRB3-27428469, FRB3-6CE8715D |
| `7fb675a6a5dd0c93` | 2 | customer_support, safety_fault_tolerance | FRB3-44D8F8AA, FRB3-4AD0F193 |
| `0a4d54cfb0dd4638` | 2 | multi_agent_collaboration, operations_monitoring | FRB3-475AB9D3, FRB3-5596CD1C |
| `28dae5152577e8e4` | 2 | autonomous_recovery, multi_agent_collaboration | FRB3-683212B7, FRB3-72D281B4 |
| `ea87f987f155fd06` | 2 | adaptive_routing_efficiency, autonomous_recovery | FRB3-6B4158D2, FRB3-759C6F03 |
| `520a88686ee17a25` | 2 | autonomous_recovery, safety_fault_tolerance | FRB3-8EDA5592, FRB3-A493B8B5 |
| `7f3aeafbd0b6a755` | 2 | adaptive_routing_efficiency, open_world_incidents | FRB3-95FDE286, FRB3-9C4E8EF2 |
| `ba493e6bc000136d` | 2 | multi_agent_collaboration, risk_fraud_investigation | FRB3-D67204C5, FRB3-D98BF20A |

## Distinct Fault Mechanisms Represented
| Fault Mechanism | Root Scenarios |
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
