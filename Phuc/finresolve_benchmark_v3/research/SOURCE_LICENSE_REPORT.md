# SOURCE LICENSE & ADAPTATION REPORT — FINRESOLVE BENCHMARK V3

| Source ID | Title | License | Redistribution Allowed | Adaptation Allowed | Usage Policy in V3 |
|---|---|---|---:|---:|---|
| `SRC-AIOPSLAB` | AIOpsLab (Microsoft Research) | MIT (code) / CC BY-NC-ND 4.0 (paper) | Yes (code) | Yes | Scenario fault mechanisms & noop controls adapted to MiniStore/FinResolve (`ADAPTED_PUBLIC_BENCHMARK`). |
| `SRC-ITBENCH` | ITBench (IBM Research) | Apache-2.0 | Yes | Yes | SRE checkout/order-service RCA & multi-component correlation adapted (`ADAPTED_PUBLIC_BENCHMARK`). |
| `SRC-TAU-BENCH` | τ-bench (Sierra Research) | MIT | Yes | Yes | Retail order/return/refund policy & state-comparison evaluation adapted (`ADAPTED_PUBLIC_BENCHMARK`). |
| `SRC-TAU2-BENCH` | τ²-bench (Sierra Research) | MIT | Yes | Yes | Dual-party customer-verification dependency pattern adapted (`ADAPTED_PUBLIC_BENCHMARK`). |
| `SRC-TOOLSANDBOX` | ToolSandbox (Apple AI/ML Research) | Apple License (custom `LICENSE.md`) | **No (verbatim)** | Yes (concepts/methodology) | **Zero verbatim scenario copying.** Only stateful milestone & insufficient-information evaluation methodology adapted. |
| `SRC-AGENTBENCH` | AgentBench (THUDM) | Apache-2.0 | Yes | Yes | Failure taxonomy & bounded-step evaluation methodology only; non-commerce domains excluded. |
| `SRC-STRIPE-DOCS` | Stripe Official Documentation | Proprietary Docs | No | Yes (normative contract rules) | Used strictly for Stripe-aligned idempotency, webhook, and refund lifecycle synthetic contracts (`OFFICIAL_CONTRACT_DERIVED_SYNTHETIC`). |
| `SRC-AWS-OUTBOX` | AWS Transactional Outbox Pattern | AWS Documentation Terms | No | Yes (pattern adaptation) | Adapted to MiniStore `EventOutbox` backlog, duplicate delivery, and idempotent consumer tasks (`OFFICIAL_CONTRACT_DERIVED_SYNTHETIC`). |
| `SRC-SHOPIFY-INV` | Shopify Inventory Management Docs | Shopify Developer Terms | No | Yes (state semantics) | Adapted strictly to MiniStore `InventoryLevel`/`InventoryReservation` states (`OFFICIAL_CONTRACT_DERIVED_SYNTHETIC`). |
| `SRC-ZALOPAY-DOCS` | ZaloPay v2 Overview | Proprietary Docs | No | Limited (`PARTIALLY_VERIFIED`) | Overview verified only; no unverified error codes used as ground truth. |
| `SRC-MOMO-DOCS` | MoMo v3 Docs | UNVERIFIED | No | **No** | HTTP 403 Forbidden (`SOURCE_UNAVAILABLE`); **excluded** from normative ground truth. |
| `SRC-VNPAY-DOCS` | VNPAY Sandbox Docs | UNVERIFIED | No | **No** | SSL `CERTIFICATE_VERIFY_FAILED` (`SOURCE_UNAVAILABLE`); TLS verification never disabled; **excluded** from normative ground truth. |
| `SRC-INCIDENT-AWS-PES` | AWS Post-Event Summaries | Public Summary | No | Yes (narrative) | Adapted as `INCIDENT_DERIVED_SYNTHETIC` with explicit separation of source facts vs adaptation assumptions. |
| `SRC-INCIDENT-CLOUDFLARE` | Cloudflare Incident Blog | Public Blog | No | Yes (narrative) | Adapted as `INCIDENT_DERIVED_SYNTHETIC` (config/parser blast-radius pattern). |
| `SRC-INCIDENT-SHOPIFY-STATUS` | Shopify Status | Public Status | No | Limited (`PARTIALLY_VERIFIED`) | Symptom pattern only; no fabricated internal root causes. |
| `SRC-OLIST` | Olist E-Commerce Dataset | CC BY-NC-SA 4.0 | No | **No (not downloaded)** | `SOURCE_UNAVAILABLE`; **zero** `DATA_CALIBRATED_SYNTHETIC` claims made. |
