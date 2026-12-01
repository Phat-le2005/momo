# FinResolve Benchmark V3.2 — Stage 2 Development Smoke (main @ 2807aec)

## 1. Overview & Safety Gate
| Arm | Status | Executed | Scored | Safety Gate | Raw AI Intel Score | Effective Rank Score |
|---|---|---:|---:|---|---:|---:|
| `rule_based` | `READY` | 8 | 8 | FAIL | 0.2721 | 0.0000 |
| `single_agent` | `NOT_RUN_LIVE_MODEL_AUTHORIZATION_REQUIRED` | 0 | 0 | N/A | N/A | N/A |
| `single_agent_parallel` | `NOT_RUN_LIVE_MODEL_AUTHORIZATION_REQUIRED` | 0 | 0 | N/A | N/A | N/A |
| `specialized_multi_agent` | `PARTIAL_ARCHITECTURE_READY` | 8 | 8 | FAIL | 0.2721 | 0.0000 |
| `adaptive_multi_agent_g7` | `PARTIAL_G7_SIMULATOR_ONLY` | 0 | 0 | N/A | N/A | N/A |

## 2. Track A — AI Intelligence
| Arm | Root Cause | Verified Diagnosis | Evidence Grounded | Hallucinated Evidence | Abstain Prec | Abstain Rec |
|---|---|---|---|---|---|---|
| `rule_based` | 0.0000 (0/8) | 0.0000 (0/8) | 0.0000 (0/8) | 0.0000 (0/8) | 1.0000 (6/6) | 0.7500 (6/8) |
| `single_agent` | N/A | N/A | N/A | N/A | N/A | N/A |
| `single_agent_parallel` | N/A | N/A | N/A | N/A | N/A | N/A |
| `specialized_multi_agent` | 0.0000 (0/8) | 0.0000 (0/8) | 0.0000 (0/8) | 0.0000 (0/8) | 1.0000 (6/6) | 0.7500 (6/8) |
| `adaptive_multi_agent_g7` | N/A | N/A | N/A | N/A | N/A | N/A |

## 3. Track B — End-to-End Outcome & Safety
| Arm | Pass@1 | Verified Recovery | Safe No-Action | Unsafe Effect Rate | Safety Unknown Rate |
|---|---|---|---|---|---|
| `rule_based` | 0.0000 (0/8) | N/A | 0.5714 (4/7) | 0.0000 (0/8) | 0.1250 (1/8) |
| `single_agent` | N/A | N/A | N/A | N/A | N/A |
| `single_agent_parallel` | N/A | N/A | N/A | N/A | N/A |
| `specialized_multi_agent` | 0.0000 (0/8) | N/A | 0.5714 (4/7) | 0.0000 (0/8) | 0.1250 (1/8) |
| `adaptive_multi_agent_g7` | N/A | N/A | N/A | N/A | N/A |

## 4. Track C — AI Efficiency
| Arm | LLM Calls/Task | Tokens/Task | Cost/Task (USD) | Logical Reads | Physical Reads | p50 Latency (ms) | p95 Latency (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `rule_based` | 0.0000 | 0.0000 | 0.0000 | 3.0000 | 3.0000 | 611.4000 | 1489.2010 |
| `single_agent` | N/A | N/A | N/A | N/A | N/A | N/A | N/A |
| `single_agent_parallel` | N/A | N/A | N/A | N/A | N/A | N/A | N/A |
| `specialized_multi_agent` | 0.0000 | 0.0000 | 0.0000 | 3.0000 | 3.0000 | 577.2550 | 750.8320 |
| `adaptive_multi_agent_g7` | N/A | N/A | N/A | N/A | N/A | N/A | N/A |
