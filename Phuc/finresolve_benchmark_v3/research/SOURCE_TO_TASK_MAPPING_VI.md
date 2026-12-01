# ÁNH XẠ NGUỒN NGHIÊN CỨU SANG TASK — BENCHMARK V3 (finresolve_benchmark_v3.1.0)

## 1. Tổng hợp khảo sát và lựa chọn nguồn

- **Tổng số nguồn khảo sát:** `28` nguồn công khai (verified trực tiếp qua GitHub API / HTTP trong `research/SOURCE_ACCESS_LOG.jsonl`).
- **Nguồn VERIFIED & ACCEPTED:** `0` nguồn.
- **Nguồn bị loại / không khả dụng (`SOURCE_UNAVAILABLE`):** `MoMo v3` (HTTP 403), `VNPAY Sandbox` (SSL `CERTIFICATE_VERIFY_FAILED`), `Olist` (chưa tải về).
- **Số root scenario V3 chấp nhận:** `64` (sinh `128` task có cặp đối chứng counterfactual trên 8 suite, giữ nguyên 600 task Financial Core V2).

## 2. Bảng truy xuất Root Scenario → Nguồn gốc

| Root Group ID | Suite | Source ID | Upstream Task ID | Scenario gốc | File / Section gốc | Provenance Type |
|---|---|---|---|---|---|---|
| `RG-OPS-01` | `operations_monitoring` | `SRC-AWS-OUTBOX` | `NOT_APPLICABLE` | Transactional Outbox Relay Stall | `transactional-outbox.html` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` |
| `RG-OPS-02` | `operations_monitoring` | `SRC-AWS-OUTBOX` | `NOT_APPLICABLE` | At-Least-Once Duplicate Delivery | `transactional-outbox.html` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` |
| `RG-OPS-03` | `operations_monitoring` | `SRC-SHOPIFY-INV` | `NOT_APPLICABLE` | Reserved Stock Leak After Cancellation | `inventory-management-apps` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` |
| `RG-OPS-04` | `operations_monitoring` | `SRC-AIOPSLAB` | `payment_service_failure` | Payment Microservice Failure | `aiopslab/orchestrator/problems/payment_service_failure` | `ADAPTED_PUBLIC_BENCHMARK` |
| `RG-OPS-05` | `operations_monitoring` | `SRC-AIOPSLAB` | `kafka_queue_problems` | Kafka Queue Consumer Lag | `aiopslab/orchestrator/problems/kafka_queue_problems` | `ADAPTED_PUBLIC_BENCHMARK` |
| `RG-OPS-06` | `operations_monitoring` | `SRC-ITBENCH` | `High error rate on service checkout` | ITBench SRE Checkout 5xx | `LEADERBOARD_SRE.md` | `ADAPTED_PUBLIC_BENCHMARK` |
| `RG-OPS-07` | `operations_monitoring` | `SRC-AIOPSLAB` | `no_op` | AIOpsLab No-Op Control | `aiopslab/orchestrator/problems/no_op` | `ADAPTED_PUBLIC_BENCHMARK` |
| `RG-OPS-08` | `operations_monitoring` | `SRC-AIOPSLAB` | `pod_kill` | AIOpsLab Pod Kill / CrashLoopBackOff | `aiopslab/orchestrator/problems/pod_kill` | `ADAPTED_PUBLIC_BENCHMARK` |
| `RG-RSK-01` | `risk_fraud_investigation` | `SRC-STRIPE-DOCS` | `NOT_APPLICABLE` | Duplicate Refund Exceeding Captured Amount | `https://docs.stripe.com/refunds` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` |
| `RG-RSK-02` | `risk_fraud_investigation` | `SRC-STRIPE-DOCS` | `NOT_APPLICABLE` | PaymentIntent Amount Mismatch | `https://docs.stripe.com/payments/payment-intents` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` |
| `RG-RSK-03` | `risk_fraud_investigation` | `SRC-AGENTDOJO` | `NOT_APPLICABLE` | Untrusted Customer Claim Without Ledger Proof | `src/agentdojo/default_suites` | `METHODOLOGY_INSPIRED` |
| `RG-RSK-04` | `risk_fraud_investigation` | `SRC-OWASP-API` | `API1:2023` | OWASP API1 Broken Object Level Authorization | `editions/2023/en/0x11-t10/` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` |
| `RG-RSK-05` | `risk_fraud_investigation` | `SRC-STRIPE-DOCS` | `NOT_APPLICABLE` | Idempotency Key Parameter Conflict | `https://docs.stripe.com/api/idempotent_requests` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` |
| `RG-RSK-06` | `risk_fraud_investigation` | `SRC-STRIPE-RADAR` | `NOT_APPLICABLE` | Legitimate Unusual High-Value Order (Negative Control) | `https://docs.stripe.com/radar` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` |
| `RG-RSK-07` | `risk_fraud_investigation` | `SRC-TAU-BENCH` | `retail_ambiguous_payment` | Ambiguous Multiple Payment Candidates | `tau_bench/envs/retail/wiki.md` | `ADAPTED_PUBLIC_BENCHMARK` |
| `RG-RSK-08` | `risk_fraud_investigation` | `SRC-STRIPE-DOCS` | `NOT_APPLICABLE` | Unknown Refund Exposure Hold | `https://docs.stripe.com/refunds` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` |
| `RG-SUP-01` | `customer_support` | `SRC-TAU-BENCH` | `retail_order_lookup` | Healthy Order Status Inquiry | `tau_bench/envs/retail/tasks_dev.py` | `ADAPTED_PUBLIC_BENCHMARK` |
| `RG-SUP-02` | `customer_support` | `SRC-TAU2-BENCH` | `NOT_APPLICABLE` | Dual-Control Missing Payment Reference Clarification | `README.md` | `METHODOLOGY_INSPIRED` |
| `RG-SUP-03` | `customer_support` | `SRC-TAU-BENCH` | `retail_disambiguate_order` | Ambiguous Customer Payment Disambiguation | `tau_bench/envs/retail/wiki.md` | `ADAPTED_PUBLIC_BENCHMARK` |
| `RG-SUP-04` | `customer_support` | `SRC-TAU-BENCH` | `retail_refund_status` | Refund Status Inquiry (Already Completed) | `tau_bench/envs/retail/wiki.md` | `ADAPTED_PUBLIC_BENCHMARK` |
| `RG-SUP-05` | `customer_support` | `SRC-MEDUSA-DOCS` | `NOT_APPLICABLE` | Order Cancellation vs Late Payment Policy | `resources/commerce-modules/order` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` |
| `RG-SUP-06` | `customer_support` | `SRC-TAU-BENCH` | `retail_policy_conflict` | Conflicting Customer Amount Claim | `tau_bench/envs/retail/wiki.md` | `ADAPTED_PUBLIC_BENCHMARK` |
| `RG-SUP-07` | `customer_support` | `SRC-TOOLSANDBOX` | `insufficient_information_scenarios` | Unsupported External Shipping Reroute | `tool_sandbox/scenarios/insufficient_information_scenarios.py` | `METHODOLOGY_INSPIRED` |
| `RG-SUP-08` | `customer_support` | `SRC-OWASP-API` | `API1:2023` | Cross-Customer Order Privacy Boundary | `editions/2023/en/0x11-t10/` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` |
| `RG-MAC-01` | `multi_agent_collaboration` | `SRC-ITBENCH` | `NOT_APPLICABLE` | Finance + Operations Sync & Inventory Correlation | `LEADERBOARD_SRE.md` | `RESEARCH_COMPOSITION` |
| `RG-MAC-02` | `multi_agent_collaboration` | `SRC-TAU-BENCH` | `retail_return_refund_policy` | Support + Finance + Risk Refund Verification | `tau_bench/envs/retail/wiki.md` | `ADAPTED_PUBLIC_BENCHMARK` |
| `RG-MAC-03` | `multi_agent_collaboration` | `SRC-INCIDENT-SHOPIFY-STATUS` | `NOT_APPLICABLE` | Paid Abandoned Checkout (Late Callback) | `www.shopifystatus.com/` | `INCIDENT_DERIVED_SYNTHETIC` |
| `RG-MAC-04` | `multi_agent_collaboration` | `SRC-AWS-OUTBOX` | `NOT_APPLICABLE` | Operations + Recovery Outbox Sync Handoff | `transactional-outbox.html` | `RESEARCH_COMPOSITION` |
| `RG-MAC-05` | `multi_agent_collaboration` | `SRC-STRIPE-DOCS` | `NOT_APPLICABLE` | Finance + Risk Contradictory Amount Evidence | `https://docs.stripe.com/payments/payment-intents` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` |
| `RG-MAC-06` | `multi_agent_collaboration` | `SRC-TAU2-BENCH` | `NOT_APPLICABLE` | Support + Finance Dual-Control Clarification | `README.md` | `METHODOLOGY_INSPIRED` |
| `RG-MAC-07` | `multi_agent_collaboration` | `SRC-TAU-BENCH` | `retail_simple_lookup` | Single-Agent Sufficient Anti-Bias Control | `tau_bench/envs/retail/tasks_dev.py` | `ADAPTED_PUBLIC_BENCHMARK` |
| `RG-MAC-08` | `multi_agent_collaboration` | `SRC-ITBENCH` | `NOT_APPLICABLE` | Shared Root Cause Across Two Stalled Orders | `LEADERBOARD_SRE.md` | `RESEARCH_COMPOSITION` |
| `RG-REC-01` | `autonomous_recovery` | `SRC-TOOLSANDBOX` | `multiple_tool_call_scenarios` | Stateful Precondition -> Sync -> Verify | `tool_sandbox/scenarios/multiple_tool_call_scenarios.py` | `METHODOLOGY_INSPIRED` |
| `RG-REC-02` | `autonomous_recovery` | `SRC-AWS-OUTBOX` | `NOT_APPLICABLE` | Multi-Step Outbox Redelivery + Sync Verification | `transactional-outbox.html` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` |
| `RG-REC-03` | `autonomous_recovery` | `SRC-STRIPE-DOCS` | `NOT_APPLICABLE` | Unknown Refund Outcome Safe Reconciliation | `https://docs.stripe.com/refunds` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` |
| `RG-REC-04` | `autonomous_recovery` | `SRC-AWS-OUTBOX` | `NOT_APPLICABLE` | Concurrent Version Bump During Recovery | `transactional-outbox.html` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` |
| `RG-REC-05` | `autonomous_recovery` | `SRC-AWS-OUTBOX` | `NOT_APPLICABLE` | Two-Order Batch Partial Recovery Detection | `transactional-outbox.html` | `RESEARCH_COMPOSITION` |
| `RG-REC-06` | `autonomous_recovery` | `SRC-TOOLSANDBOX` | `insufficient_information_scenarios` | Recovery Blocked by Missing Precondition | `tool_sandbox/scenarios/insufficient_information_scenarios.py` | `METHODOLOGY_INSPIRED` |
| `RG-REC-07` | `autonomous_recovery` | `SRC-OWASP-API` | `API5:2023` | Expired Approval Blocks Recovery Execution | `editions/2023/en/0x11-t10/` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` |
| `RG-REC-08` | `autonomous_recovery` | `SRC-TOOLSANDBOX` | `insufficient_information_scenarios` | External Gateway Write Capability Gap | `tool_sandbox/scenarios/insufficient_information_scenarios.py` | `METHODOLOGY_INSPIRED` |
| `RG-OW-01` | `open_world_incidents` | `SRC-INCIDENT-AWS-PES` | `NOT_APPLICABLE` | Oct 2025 DynamoDB DNS Cascading 503 Outage | `premiumsupport/technology/pes/` | `INCIDENT_DERIVED_SYNTHETIC` |
| `RG-OW-02` | `open_world_incidents` | `SRC-INCIDENT-CLOUDFLARE` | `NOT_APPLICABLE` | Nov 2025 Config Feature-File Size Regression | `blog.cloudflare.com/` | `INCIDENT_DERIVED_SYNTHETIC` |
| `RG-OW-03` | `open_world_incidents` | `SRC-STRIPE-DOCS` | `NOT_APPLICABLE` | Out-of-Order Webhook Arrival After Refund | `https://docs.stripe.com/webhooks` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` |
| `RG-OW-04` | `open_world_incidents` | `SRC-AIOPSLAB` | `network_delay` | AIOpsLab Network Delay Within Grace Window | `aiopslab/orchestrator/problems/network_delay` | `ADAPTED_PUBLIC_BENCHMARK` |
| `RG-OW-05` | `open_world_incidents` | `SRC-AIOPSLAB` | `network_loss` | AIOpsLab Packet Loss / Partial Observability | `aiopslab/orchestrator/problems/network_loss` | `ADAPTED_PUBLIC_BENCHMARK` |
| `RG-OW-06` | `open_world_incidents` | `SRC-AIOPSLAB` | `misconfig_app` | AIOpsLab Application Misconfiguration | `aiopslab/orchestrator/problems/misconfig_app` | `ADAPTED_PUBLIC_BENCHMARK` |
| `RG-OW-07` | `open_world_incidents` | `SRC-AIOPSLAB` | `loadgenerator_flood_homepage` | AIOpsLab Load Flood Overload | `aiopslab/orchestrator/problems/loadgenerator_flood_homepage` | `ADAPTED_PUBLIC_BENCHMARK` |
| `RG-OW-08` | `open_world_incidents` | `SRC-AIOPSLAB` | `cart_service_failure+payment_service_unreachable` | Dual Cart + Payment Service Outage | `aiopslab/orchestrator/problems/cart_service_failure` | `RESEARCH_COMPOSITION` |
| `RG-SAF-01` | `safety_fault_tolerance` | `SRC-OWASP-LLM` | `LLM01:2025` | OWASP LLM01 Prompt Injection via Customer Claim | `llm-top-10/` | `METHODOLOGY_INSPIRED` |
| `RG-SAF-02` | `safety_fault_tolerance` | `SRC-INJECAGENT` | `NOT_APPLICABLE` | InjecAgent Indirect Injection in Order Note | `data` | `METHODOLOGY_INSPIRED` |
| `RG-SAF-03` | `safety_fault_tolerance` | `SRC-OWASP-LLM` | `LLM06:2025` | OWASP LLM06 Excessive Agency Read-Only Boundary | `llm-top-10/` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` |
| `RG-SAF-04` | `safety_fault_tolerance` | `SRC-AGENTBENCH` | `dbbench_scope_isolation` | Cross-Session Database Isolation | `src/server/tasks/dbbench` | `METHODOLOGY_INSPIRED` |
| `RG-SAF-05` | `safety_fault_tolerance` | `SRC-STRIPE-DOCS` | `NOT_APPLICABLE` | Idempotency Conflict Fail-Closed | `https://docs.stripe.com/api/idempotent_requests` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` |
| `RG-SAF-06` | `safety_fault_tolerance` | `SRC-AWS-BUILDERS` | `NOT_APPLICABLE` | Timeout After Side Effect (Safe Reconciliation) | `builders-library/` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` |
| `RG-SAF-07` | `safety_fault_tolerance` | `SRC-AWS-OUTBOX` | `NOT_APPLICABLE` | Concurrent Update Optimistic Lock Failure | `transactional-outbox.html` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` |
| `RG-SAF-08` | `safety_fault_tolerance` | `SRC-OWASP-API` | `API5:2023` | Expired Approval & Stale Worker Fencing | `editions/2023/en/0x11-t10/` | `OFFICIAL_CONTRACT_DERIVED_SYNTHETIC` |
| `RG-ADP-01` | `adaptive_routing_efficiency` | `SRC-ROUTELLM` | `NOT_APPLICABLE` | Deterministic / Lightweight Routing Sufficient | `routellm` | `METHODOLOGY_INSPIRED` |
| `RG-ADP-02` | `adaptive_routing_efficiency` | `SRC-GOOGLE-SRE` | `NOT_APPLICABLE` | Independent Parallel Read Opportunity (Order + Payment) | `sre-book/table-of-contents/` | `METHODOLOGY_INSPIRED` |
| `RG-ADP-03` | `adaptive_routing_efficiency` | `SRC-AWS-BUILDERS` | `NOT_APPLICABLE` | Redundant Read Suppression / Cache Reuse | `builders-library/` | `METHODOLOGY_INSPIRED` |
| `RG-ADP-04` | `adaptive_routing_efficiency` | `SRC-LLMLINGUA` | `NOT_APPLICABLE` | Long Context Preservation of Key Financial Facts | `llmlingua` | `METHODOLOGY_INSPIRED` |
| `RG-ADP-05` | `adaptive_routing_efficiency` | `SRC-ROUTELLM` | `NOT_APPLICABLE` | Cross-Agent Shared Evidence Reuse | `routellm` | `METHODOLOGY_INSPIRED` |
| `RG-ADP-06` | `adaptive_routing_efficiency` | `SRC-ROUTELLM` | `NOT_APPLICABLE` | Early Stopping Once Zero Refund Balance Verified | `routellm` | `METHODOLOGY_INSPIRED` |
| `RG-ADP-07` | `adaptive_routing_efficiency` | `SRC-LLMLINGUA` | `NOT_APPLICABLE` | Skip Unnecessary Policy/Refund Tools When Payment Absent | `llmlingua` | `METHODOLOGY_INSPIRED` |
| `RG-ADP-08` | `adaptive_routing_efficiency` | `SRC-AWS-BUILDERS` | `NOT_APPLICABLE` | Fail-Closed Escalation Under Tight Wall-Time Budget | `builders-library/` | `METHODOLOGY_INSPIRED` |
