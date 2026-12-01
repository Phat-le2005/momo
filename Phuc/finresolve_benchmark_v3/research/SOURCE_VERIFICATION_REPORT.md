# SOURCE VERIFICATION REPORT (finresolve_benchmark_v3.2.0)

Typed classification summary across `28` surveyed sources:
- `ACCEPTED` (verified benchmark / official docs / incident report): `23`
- `ACCEPTED_METHODOLOGY_ONLY` (`ToolSandbox`): `0`
- `ACCEPTED_WORKLOAD_ONLY` (`DeathStarBench`): `0`
- `REVIEW_PENDING_PARTIAL` (`PARTIALLY_VERIFIED`): `2`
- `REJECTED_UNAVAILABLE` (`SOURCE_UNAVAILABLE`): `3`

| Source ID | Name | Role | Verification Status | Decision | License | Commit SHA |
|---|---|---|---|---|---|---|
| `SRC-AIOPSLAB` | AIOpsLab: A Holistic Framework to Evaluate AI Agents for Enabling Autonomous Clouds | `TASK_ADAPTATION` | `VERIFIED_PUBLIC_BENCHMARK` | `ACCEPTED` | `MIT` | `576c3f080c7a…` (40-char) |
| `SRC-ITBENCH` | ITBench: Evaluating AI Agents across Diverse Real-World IT Automation Tasks | `TASK_ADAPTATION` | `VERIFIED_PUBLIC_BENCHMARK` | `ACCEPTED` | `Apache-2.0` | `114f17894f07…` (40-char) |
| `SRC-TAU-BENCH` | tau-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains | `TASK_ADAPTATION` | `VERIFIED_PUBLIC_BENCHMARK` | `ACCEPTED` | `MIT` | `59a200c6d575…` (40-char) |
| `SRC-TAU2-BENCH` | tau2-Bench: Evaluating Conversational Agents in a Dual-Control Environment | `METHODOLOGY_INSPIRED` | `VERIFIED_PUBLIC_BENCHMARK` | `ACCEPTED` | `MIT` | `768f3d8fe852…` (40-char) |
| `SRC-TOOLSANDBOX` | ToolSandbox: A Stateful, Conversational, Interactive Evaluation Benchmark for LLM Tool Use Capabilities | `METHODOLOGY_INSPIRED` | `VERIFIED_PUBLIC_BENCHMARK` | `ACCEPTED` | `Apple License (custom LICENSE.md)` | `c8571d785431…` (40-char) |
| `SRC-AGENTBENCH` | AgentBench: Evaluating LLMs as Agents | `METHODOLOGY_INSPIRED` | `VERIFIED_PUBLIC_BENCHMARK` | `ACCEPTED` | `Apache-2.0` | `d1e4a10db08c…` (40-char) |
| `SRC-AGENTDOJO` | AgentDojo: A Dynamic Environment to Evaluate Prompt Injection Attacks and Defenses for LLM Agents | `METHODOLOGY_INSPIRED` | `VERIFIED_PUBLIC_BENCHMARK` | `ACCEPTED` | `MIT` | `089ed468cf3e…` (40-char) |
| `SRC-INJECAGENT` | InjecAgent: Benchmarking Indirect Prompt Injections in Tool-Integrated Large Language Model Agents | `METHODOLOGY_INSPIRED` | `VERIFIED_PUBLIC_BENCHMARK` | `ACCEPTED` | `MIT` | `f19c9f2c79a4…` (40-char) |
| `SRC-ROUTELLM` | RouteLLM: Learning to Route LLMs with Preference Data | `METHODOLOGY_INSPIRED` | `VERIFIED_PUBLIC_BENCHMARK` | `ACCEPTED` | `Apache-2.0` | `0b64fdafe049…` (40-char) |
| `SRC-LLMLINGUA` | LLMLingua: Compressing Prompts for Accelerated Inference of Large Language Models | `METHODOLOGY_INSPIRED` | `VERIFIED_PUBLIC_BENCHMARK` | `ACCEPTED` | `MIT` | `2c6af3f84b9a…` (40-char) |
| `SRC-DEATHSTARBENCH` | An Open-Source Benchmark Suite for Microservices and Their Hardware-Software Implications for Cloud & Edge Systems | `WORKLOAD_TESTBED` | `VERIFIED_PUBLIC_BENCHMARK` | `ACCEPTED` | `Apache-2.0` | `6ecb09706140…` (40-char) |
| `SRC-STRIPE-DOCS` | Stripe Official API Documentation (Webhooks, Idempotent Requests, Refunds, PaymentIntents) | `BUSINESS_CONTRACT` | `VERIFIED_OFFICIAL_DOCUMENTATION` | `ACCEPTED` | `Proprietary Docs (normative contract reference)` | - |
| `SRC-STRIPE-RADAR` | Stripe Radar Fraud & Risk Documentation | `BUSINESS_CONTRACT` | `VERIFIED_OFFICIAL_DOCUMENTATION` | `ACCEPTED` | `Proprietary Docs (reference)` | - |
| `SRC-AWS-OUTBOX` | Transactional outbox pattern - AWS Prescriptive Guidance | `BUSINESS_CONTRACT` | `VERIFIED_OFFICIAL_DOCUMENTATION` | `ACCEPTED` | `AWS Documentation Terms` | - |
| `SRC-SHOPIFY-INV` | Shopify Developer Documentation — Apps in Inventory Management | `BUSINESS_CONTRACT` | `VERIFIED_OFFICIAL_DOCUMENTATION` | `ACCEPTED` | `Shopify Developer Terms` | - |
| `SRC-MEDUSA-DOCS` | Medusa Commerce Order Module Documentation | `BUSINESS_CONTRACT` | `VERIFIED_OFFICIAL_DOCUMENTATION` | `ACCEPTED` | `MIT / Docs Reference` | - |
| `SRC-GOOGLE-SRE` | Site Reliability Engineering: How Google Runs Production Systems | `METHODOLOGY_INSPIRED` | `VERIFIED_OFFICIAL_DOCUMENTATION` | `ACCEPTED` | `CC BY-NC-ND 4.0 (online book)` | - |
| `SRC-AWS-BUILDERS` | Amazon Builders' Library (Timeouts, Retries, Backoff with Jitter, Avoiding Overload) | `METHODOLOGY_INSPIRED` | `VERIFIED_OFFICIAL_DOCUMENTATION` | `ACCEPTED` | `AWS Documentation Terms` | - |
| `SRC-OWASP-API` | OWASP API Security Top 10 (2023) | `BUSINESS_CONTRACT` | `VERIFIED_OFFICIAL_DOCUMENTATION` | `ACCEPTED` | `CC BY-SA 4.0` | - |
| `SRC-OWASP-LLM` | OWASP Top 10 for Large Language Model Applications | `BUSINESS_CONTRACT` | `VERIFIED_OFFICIAL_DOCUMENTATION` | `ACCEPTED` | `CC BY-SA 4.0` | - |
| `SRC-K8S-DOCS` | Kubernetes Documentation — Pod Lifecycle | `BUSINESS_CONTRACT` | `VERIFIED_OFFICIAL_DOCUMENTATION` | `ACCEPTED` | `CC BY 4.0` | - |
| `SRC-INCIDENT-AWS-PES` | AWS Post-Event Summaries (DynamoDB DNS / Cascading Dependency Failures) | `TASK_ADAPTATION` | `VERIFIED_INCIDENT_REPORT` | `ACCEPTED` | `Public Post-Event Summary` | - |
| `SRC-INCIDENT-CLOUDFLARE` | Cloudflare Engineering Incident Post-Mortems (Nov 2025 Feature-File Size Regression) | `TASK_ADAPTATION` | `VERIFIED_INCIDENT_REPORT` | `ACCEPTED` | `Public Engineering Blog` | - |
| `SRC-INCIDENT-SHOPIFY-STATUS` | Shopify Status & Paid Abandoned Checkout Pattern | `TASK_ADAPTATION` | `PARTIALLY_VERIFIED` | `REVIEW_PENDING_PARTIAL` | `Public Status Page` | - |
| `SRC-ZALOPAY-DOCS` | ZaloPay Open Platform v2 Overview | `UNAVAILABLE` | `PARTIALLY_VERIFIED` | `REVIEW_PENDING_PARTIAL` | `Proprietary Docs` | - |
| `SRC-MOMO-DOCS` | MoMo Developer Payment API v3 Documentation | `UNAVAILABLE` | `SOURCE_UNAVAILABLE` | `REJECTED_UNAVAILABLE` | `UNVERIFIED` | - |
| `SRC-VNPAY-DOCS` | VNPAY Sandbox API Documentation | `UNAVAILABLE` | `SOURCE_UNAVAILABLE` | `REJECTED_UNAVAILABLE` | `UNVERIFIED` | - |
| `SRC-OLIST` | Brazilian E-Commerce Public Dataset by Olist | `UNAVAILABLE` | `SOURCE_UNAVAILABLE` | `REJECTED_UNAVAILABLE` | `CC BY-NC-SA 4.0` | - |
