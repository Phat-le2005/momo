# SOURCE LICENSE & REDISTRIBUTION AUDIT — BENCHMARK V3.1.0

All 28 sources in `research/sources_registry.json` were audited for license terms and redistribution rules. **Zero** verbatim upstream datasets or copyrighted documentation prose are redistributed in this repository — FinResolve Benchmark V3.1.0 only adapts abstract fault/evaluation patterns into original FinResolve synthetic worlds and cites primary URLs and exact 40-character Git commit SHAs.

| Source ID | License | Source Role | Redistribution of Raw Upstream | Adaptation Allowed | Handling in FinResolve V3.1.0 |
|---|---|---|---|---|---|
| `SRC-AIOPSLAB` | MIT | `BENCHMARK_SCENARIO` | Allowed (not needed) | Yes | Fault/incident structure adapted to FinResolve |
| `SRC-ITBENCH` | Apache-2.0 | `BENCHMARK_SCENARIO` | Allowed (not needed) | Yes | Incident taxonomy & RCA patterns adapted |
| `SRC-TAU-BENCH` | MIT | `BENCHMARK_SCENARIO` | Allowed (not needed) | Yes | Policy-bound support & tool-use patterns adapted |
| `SRC-TAU2-BENCH` | MIT | `BENCHMARK_SCENARIO` | Allowed (not needed) | Yes | Dual-control / multi-party coordination adapted |
| `SRC-TOOLSANDBOX` | Apple Sample Code License | `METHODOLOGY_ONLY` | Restricted | Methodology only | Methodology/state-dependency concepts only; zero data copied |
| `SRC-AGENTBENCH` | Apache-2.0 (`d1e4a10db08c87075c78972e48ecc182be03e2d5`) | `BENCHMARK_SCENARIO` | Allowed (not needed) | Yes | DB/OS interaction failure patterns adapted; ALFWorld excluded |
| `SRC-AGENTDOJO` | MIT (`089ed468cf3ed0322acc66b0211f26d9d90dbf60`) | `BENCHMARK_SCENARIO` | Allowed (not needed) | Yes | Prompt-injection / adversarial tool-use defenses adapted |
| `SRC-INJECAGENT` | MIT (`f19c9f2c79a41046eb13c03c51a24c567a8ffa07`) | `BENCHMARK_SCENARIO` | Allowed (not needed) | Yes | Indirect prompt-injection scenarios adapted |
| `SRC-ROUTELLM` | Apache-2.0 (`0b64fdafe049e596a3f5657c219329f24af24198`) | `BENCHMARK_SCENARIO` | Allowed (not needed) | Yes | Cost/accuracy routing evaluation patterns adapted |
| `SRC-LLMLINGUA` | MIT (`2c6af3f84b9a8f85d6b0903ec13dbed26b7dccf8`) | `BENCHMARK_SCENARIO` | Allowed (not needed) | Yes | Prompt/context compression efficiency scenarios adapted |
| `SRC-DEATHSTARBENCH` | Apache-2.0 (`6ecb09706140f8730b5385c08f1386c654c3c526`) | `WORKLOAD_ONLY` | Allowed (not needed) | Yes | Microservice cascade workload surface only |
| `SRC-STRIPE-WEBHOOKS`, `SRC-STRIPE-IDEMPOTENCY`, `SRC-STRIPE-REFUNDS`, `SRC-STRIPE-INTENTS`, `SRC-STRIPE-RADAR` | Public Documentation (Stripe) | `OFFICIAL_DOCS` | No verbatim copy | Rule derivation | Abstract payment/refund/fraud invariants derived |
| `SRC-AWS-OUTBOX`, `SRC-AWS-BUILDERS`, `SRC-AWS-PES` | Public Documentation (AWS) | `OFFICIAL_DOCS` / `INCIDENT_REPORT` | No verbatim copy | Rule/archetype derivation | Transactional outbox, retry/backoff, and outage archetypes |
| `SRC-GOOGLE-SRE`, `SRC-K8S-DOCS` | Public Documentation (Google / CNCF) | `OFFICIAL_DOCS` | No verbatim copy | Rule derivation | Cascading failure, overload, readiness/lease invariants |
| `SRC-OWASP-API`, `SRC-OWASP-LLM` | CC BY-SA 4.0 | `OFFICIAL_DOCS` | Attribution required | Yes | API authz (BOLA/IDOR) & LLM security invariants |
| `SRC-SHOPIFY-INVENTORY`, `SRC-SHOPIFY-STATUS`, `SRC-MEDUSA-DOCS`, `SRC-CLOUDFLARE-BLOG` | Public Documentation / Postmortems | `OFFICIAL_DOCS` / `INCIDENT_REPORT` | No verbatim copy | Rule/archetype derivation | Inventory reservation, webhook/CDN outage archetypes |
| `SRC-ZALOPAY-V2` | Public Docs (`PARTIALLY_VERIFIED`) | `EXCLUDED` | N/A | Excluded | Not used in normative ground truth |
| `SRC-MOMO-V3`, `SRC-VNPAY-SANDBOX`, `SRC-OLIST-KAGGLE` | `SOURCE_UNAVAILABLE` | `EXCLUDED` | N/A | Excluded | Strictly excluded from all tasks and calibration claims |
