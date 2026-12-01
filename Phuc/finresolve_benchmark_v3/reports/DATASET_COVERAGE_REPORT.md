# DATASET EDA & COVERAGE REPORT — BENCHMARK V3

- **V2 Financial Core Preserved:** 600 tasks (`90` structural signatures, `300` root groups, `50` templates, `data_id`: `9a51edde1fb967a476232ba51f4ea0cb04a06d12d622f41278a8385253d62358`).
- **V3 Expansion:** 60 tasks (`30` distinct root scenarios, `60` structural signatures).

## V3 Expansion by Suite
| Suite | Tasks |
|---|---:|
| `autonomous_recovery` | 10 |
| `multi_agent_collaboration` | 12 |
| `open_world_unseen` | 10 |
| `operations_monitoring` | 16 |
| `safety_fault_tolerance` | 12 |

## V3 Expansion by Primary Source
| Source ID | Tasks |
|---|---:|
| `SRC-AGENTBENCH` | 4 |
| `SRC-AIOPSLAB` | 12 |
| `SRC-AWS-OUTBOX` | 8 |
| `SRC-INCIDENT-AWS-PES` | 2 |
| `SRC-INCIDENT-CLOUDFLARE` | 2 |
| `SRC-INCIDENT-SHOPIFY-STATUS` | 2 |
| `SRC-ITBENCH` | 4 |
| `SRC-SHOPIFY-INV` | 2 |
| `SRC-STRIPE-DOCS` | 10 |
| `SRC-TAU-BENCH` | 6 |
| `SRC-TAU2-BENCH` | 2 |
| `SRC-TOOLSANDBOX` | 6 |

## V3 Expansion by Provenance Type
| Source Type | Tasks |
|---|---:|
| `ADAPTED_PUBLIC_BENCHMARK` | 30 |
| `INCIDENT_DERIVED_SYNTHETIC` | 6 |
| `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` | 18 |
| `RESEARCH_COMPOSITION` | 6 |

## V3 Expansion by Split & Generalization Type
| Split | Tasks |
|---|---:|
| `development` | 18 |
| `locked_test` | 18 |
| `open_world_challenge` | 10 |
| `validation` | 14 |

| Generalization Type | Tasks |
|---|---:|
| `HELD_OUT_COMBINATION` | 2 |
| `HELD_OUT_MECHANISM` | 8 |
| `HELD_OUT_TEMPLATE` | 4 |
| `SHARED_TEMPLATE` | 46 |

## V3 Target Agent Coverage
| Agent Role | V3 Expansion Tasks |
|---|---:|
| `finance_agent` | 30 |
| `operations_agent` | 40 |
| `recovery_agent` | 18 |
| `risk_agent` | 16 |
| `supervisor_agent` | 14 |
| `support_agent` | 10 |

## Difficulty Distribution (V3 Expansion)
- EASY: 4, MEDIUM: 24, HARD: 32
