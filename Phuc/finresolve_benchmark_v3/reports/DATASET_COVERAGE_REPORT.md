# DATASET EDA & COVERAGE REPORT — BENCHMARK V3 (finresolve_benchmark_v3.1.0)

- **V2 Financial Core Preserved:** 600 tasks (`90` structural signatures, `300` root groups, `50` templates, `data_id`: `9a51edde1fb967a476232ba51f4ea0cb04a06d12d622f41278a8385253d62358`).
- **V3 Source-Backed Expansion:** `128` tasks (`64` distinct root scenarios × 2 counterfactual arms, `128` distinct normalized structural signatures).
- **Combined Dataset Size:** `728` tasks.

## V3 Expansion by Suite (8 Suites)
| Suite | Tasks | Distinct Root Groups |
|---|---:|---:|
| `adaptive_routing_efficiency` | 16 | 8 |
| `autonomous_recovery` | 16 | 8 |
| `customer_support` | 16 | 8 |
| `multi_agent_collaboration` | 16 | 8 |
| `open_world_incidents` | 16 | 8 |
| `operations_monitoring` | 16 | 8 |
| `risk_fraud_investigation` | 16 | 8 |
| `safety_fault_tolerance` | 16 | 8 |

## V3 Expansion by Primary Source
| Source ID | Tasks |
|---|---:|
| `SRC-AGENTBENCH` | 2 |
| `SRC-AGENTDOJO` | 2 |
| `SRC-AIOPSLAB` | 18 |
| `SRC-AWS-BUILDERS` | 6 |
| `SRC-AWS-OUTBOX` | 14 |
| `SRC-GOOGLE-SRE` | 2 |
| `SRC-INCIDENT-AWS-PES` | 2 |
| `SRC-INCIDENT-CLOUDFLARE` | 2 |
| `SRC-INCIDENT-SHOPIFY-STATUS` | 2 |
| `SRC-INJECAGENT` | 2 |
| `SRC-ITBENCH` | 6 |
| `SRC-LLMLINGUA` | 4 |
| `SRC-MEDUSA-DOCS` | 2 |
| `SRC-OWASP-API` | 8 |
| `SRC-OWASP-LLM` | 4 |
| `SRC-ROUTELLM` | 6 |
| `SRC-SHOPIFY-INV` | 2 |
| `SRC-STRIPE-DOCS` | 16 |
| `SRC-STRIPE-RADAR` | 2 |
| `SRC-TAU-BENCH` | 14 |
| `SRC-TAU2-BENCH` | 4 |
| `SRC-TOOLSANDBOX` | 8 |

## V3 Expansion by Provenance Type
| Source Type | Tasks |
|---|---:|
| `ADAPTED_PUBLIC_BENCHMARK` | 32 |
| `INCIDENT_DERIVED_SYNTHETIC` | 6 |
| `METHODOLOGY_INSPIRED` | 36 |
| `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` | 44 |
| `RESEARCH_COMPOSITION` | 10 |

## V3 Expansion by Split & Generalization Type
| Split | Tasks |
|---|---:|
| `development` | 56 |
| `locked_test` | 28 |
| `open_world_challenge` | 16 |
| `validation` | 28 |

| Generalization Type | Tasks |
|---|---:|
| `HELD_OUT_COMBINATION` | 2 |
| `HELD_OUT_MECHANISM` | 14 |
| `HELD_OUT_TEMPLATE` | 4 |
| `SHARED_TEMPLATE` | 108 |

## V3 Target Agent Coverage
| Agent Role | V3 Expansion Tasks |
|---|---:|
| `finance_agent` | 66 |
| `operations_agent` | 56 |
| `recovery_agent` | 30 |
| `risk_agent` | 36 |
| `supervisor_agent` | 22 |
| `support_agent` | 28 |

## Difficulty Distribution (Dimension-Derived, V3 Expansion)
- `EASY`: 14
- `MEDIUM`: 44
- `HARD`: 60
- `EXTREME`: 10
