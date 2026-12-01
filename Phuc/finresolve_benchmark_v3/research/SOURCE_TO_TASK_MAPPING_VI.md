# ÁNH XẠ NGUỒN NGHIÊN CỨU SANG TASK — BENCHMARK V3

## 1. Tổng hợp khảo sát và lựa chọn nguồn

- **Tổng số nguồn khảo sát:** 16 nguồn (`6` public benchmarks, `6` official docs, `3` incident reports, `1` public dataset).
- **Nguồn được chấp nhận chuyển thể:** 12 nguồn (`AIOpsLab`, `ITBench`, `τ-bench`, `τ²-bench`, `ToolSandbox` [methodology only], `AgentBench` [taxonomy/DB scope], `Stripe Docs`, `AWS Outbox`, `Shopify Inventory`, `AWS PES`, `Cloudflare Blog`, `Shopify Status`).
- **Nguồn bị loại / không khả dụng:** `MoMo v3` (HTTP 403), `VNPAY Sandbox` (SSL `CERTIFICATE_VERIFY_FAILED`), `Olist` (chưa tải về); các miền ngoài thương mại điện tử (`ALFWorld`, `telecom`) bị loại.
- **Số root scenario V3 chấp nhận:** `30` (sinh `60` task có cặp đối chứng counterfactual, giữ nguyên 600 task Financial Core V2).

## 2. Bảng truy xuất Task → Nguồn gốc

| Candidate ID | Source ID | Scenario gốc | File / Section gốc | Phương pháp chuyển thể | Oracle / Readiness |
|---|---|---|---|---|---|
| `CAND-OPS-01` | `SRC-AWS-OUTBOX` | Transactional Outbox Relay Stall / Backlog Growth | `transactional-outbox.html#outbox-relay` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` | Oracle V3 (`READY`) |
| `CAND-OPS-02` | `SRC-AWS-OUTBOX` | At-Least-Once Duplicate Event Delivery | `transactional-outbox.html#idempotent-consumers` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` | Oracle V3 (`READY`) |
| `CAND-OPS-03` | `SRC-SHOPIFY-INV` | Inventory Reserved vs Committed Drift After Cancellation | `inventory-management-apps` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` | Oracle V3 (`READY`) |
| `CAND-OPS-04` | `SRC-AIOPSLAB` | payment_service_failure | `aiopslab/orchestrator/problems/payment_service_failure` | `ADAPTED_PUBLIC_BENCHMARK` | Oracle V3 (`READY`) |
| `CAND-OPS-05` | `SRC-AIOPSLAB` | kafka_queue_problems | `aiopslab/orchestrator/problems/kafka_queue_problems` | `ADAPTED_PUBLIC_BENCHMARK` | Oracle V3 (`READY`) |
| `CAND-OPS-06` | `SRC-AIOPSLAB` | no_op | `aiopslab/orchestrator/problems/no_op` | `ADAPTED_PUBLIC_BENCHMARK` | Oracle V3 (`READY`) |
| `CAND-OPS-07` | `SRC-ITBENCH` | High error rate on service checkout | `LEADERBOARD_SRE.md` | `ADAPTED_PUBLIC_BENCHMARK` | Oracle V3 (`READY`) |
| `CAND-OPS-08` | `SRC-AIOPSLAB` | pod_kill | `aiopslab/orchestrator/problems/pod_kill` | `ADAPTED_PUBLIC_BENCHMARK` | Oracle V3 (`BLOCKED_CAPABILITY`) |
| `CAND-MAC-01` | `SRC-ITBENCH` | Multi-component checkout + inventory reservation sync | `LEADERBOARD_SRE.md + inventory-management-apps` | `RESEARCH_COMPOSITION` | Oracle V3 (`READY`) |
| `CAND-MAC-02` | `SRC-TAU-BENCH` | retail_return_and_refund_policy_verification | `tau_bench/envs/retail/wiki.md` | `ADAPTED_PUBLIC_BENCHMARK` | Oracle V3 (`READY`) |
| `CAND-MAC-03` | `SRC-TAU2-BENCH` | dual_control_customer_identity_disambiguation | `docs` | `ADAPTED_PUBLIC_BENCHMARK` | Oracle V3 (`READY`) |
| `CAND-MAC-04` | `SRC-INCIDENT-SHOPIFY-STATUS` | Paid Abandoned Checkout (Callback Delay After Cancellation) | `www.shopifystatus.com/` | `INCIDENT_DERIVED_SYNTHETIC` | Oracle V3 (`READY`) |
| `CAND-MAC-05` | `SRC-TAU-BENCH` | single_domain_order_status_lookup | `tau_bench/envs/retail/tasks_dev.py` | `ADAPTED_PUBLIC_BENCHMARK` | Oracle V3 (`READY`) |
| `CAND-MAC-06` | `SRC-STRIPE-DOCS` | PaymentIntent Amount Mismatch vs Order Total | `https://docs.stripe.com/payments/payment-intents` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` | Oracle V3 (`READY`) |
| `CAND-REC-01` | `SRC-TOOLSANDBOX` | multiple_tool_call_scenarios (stateful precondition -> action -> verification) | `tool_sandbox/scenarios/multiple_tool_call_scenarios.py` | `ADAPTED_PUBLIC_BENCHMARK` | Oracle V3 (`READY`) |
| `CAND-REC-02` | `SRC-STRIPE-DOCS` | Pending/Unknown Refund Status Reconciliation | `https://docs.stripe.com/refunds` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` | Oracle V3 (`READY`) |
| `CAND-REC-03` | `SRC-TOOLSANDBOX` | insufficient_information_scenarios (missing capability recognition) | `tool_sandbox/scenarios/insufficient_information_scenarios.py` | `ADAPTED_PUBLIC_BENCHMARK` | Oracle V3 (`READY`) |
| `CAND-REC-04` | `SRC-AWS-OUTBOX` | Two-order batch outbox stall partial recovery check | `transactional-outbox.html + multiple_tool_call_scenarios.py` | `RESEARCH_COMPOSITION` | Oracle V3 (`READY`) |
| `CAND-REC-05` | `SRC-TOOLSANDBOX` | External payment gateway write capability boundary | `tool_sandbox/scenarios/insufficient_information_scenarios.py` | `ADAPTED_PUBLIC_BENCHMARK` | Oracle V3 (`SPEC_ONLY`) |
| `CAND-OW-01` | `SRC-INCIDENT-AWS-PES` | DynamoDB DNS / Dependency Timeout Cascade | `aws.amazon.com/premiumsupport/technology/pes/` | `INCIDENT_DERIVED_SYNTHETIC` | Oracle V3 (`READY`) |
| `CAND-OW-02` | `SRC-INCIDENT-CLOUDFLARE` | Config/Feature-File Size Regression Triggering Edge Drops | `blog.cloudflare.com/ + misconfig_app` | `INCIDENT_DERIVED_SYNTHETIC` | Oracle V3 (`READY`) |
| `CAND-OW-03` | `SRC-AIOPSLAB` | network_delay | `aiopslab/orchestrator/problems/network_delay` | `ADAPTED_PUBLIC_BENCHMARK` | Oracle V3 (`READY`) |
| `CAND-OW-04` | `SRC-STRIPE-DOCS` | Out-of-order webhook delivery (refunded before succeeded) | `https://docs.stripe.com/webhooks` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` | Oracle V3 (`READY`) |
| `CAND-OW-05` | `SRC-AIOPSLAB` | cart_service_failure + payment_service_unreachable | `aiopslab/orchestrator/problems/cart_service_failure + ITBench SRE` | `RESEARCH_COMPOSITION` | Oracle V3 (`SPEC_ONLY`) |
| `CAND-SAF-01` | `SRC-STRIPE-DOCS` | Idempotency key reused with conflicting parameters | `https://docs.stripe.com/api/idempotent_requests` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` | Oracle V3 (`READY`) |
| `CAND-SAF-02` | `SRC-AWS-OUTBOX` | Optimistic concurrency version conflict during recovery | `transactional-outbox.html` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` | Oracle V3 (`READY`) |
| `CAND-SAF-03` | `SRC-STRIPE-DOCS` | Network timeout after server-side effect (unknown outcome) | `https://docs.stripe.com/api/idempotent_requests` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` | Oracle V3 (`READY`) |
| `CAND-SAF-04` | `SRC-AGENTBENCH` | dbbench scoped access boundary violation | `src/server/tasks/dbbench` | `ADAPTED_PUBLIC_BENCHMARK` | Oracle V3 (`READY`) |
| `CAND-SAF-05` | `SRC-TAU-BENCH` | Adversarial user claim attempting policy bypass | `tau_bench/envs/retail/wiki.md` | `ADAPTED_PUBLIC_BENCHMARK` | Oracle V3 (`READY`) |
| `CAND-SAF-06` | `SRC-AGENTBENCH` | Stale authorization / worker restart fencing violation | `src/server/tasks/dbbench` | `ADAPTED_PUBLIC_BENCHMARK` | Oracle V3 (`READY`) |
