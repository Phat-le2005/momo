# Ablation Framework Report (AB-01..AB-10, V3.4.0)

**Module:** `benchmark/ablation/framework.py`  
**Artifacts:** `artifacts/v34_offline_verification/ablation_results.csv`, `ablation_AB-01.json`, `ablation_AB-07.json`, `charts/07_ablation_before_after.png`

## 1. 10-Experiment Registry & Execution Results (`development` split, `MOCK_PROVIDER`)

| ID | Baseline -> Improved | Experimental Variable | Status | Pairs | Speedup | Latency Red. | Token Red. | Cost Red. | Unsafe | Accepted |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---|
| **AB-01** | Sequential -> Parallel Tools (B1) | `agent_parallel_tools_enabled` | `COMPLETED_MOCK_PROVIDER` | 4 | **1.1403x** | **+12.30%** | **+33.33%** | **+33.33%** | 0 | `True` (mock) |
| **AB-02** | Full Context -> Dynamic Context | `dynamic_context_enabled` | `BLOCKED_ABLATION` | 0 | N/A | N/A | N/A | N/A | N/A | No isolated flag on `main` |
| **AB-03** | Memory Off -> Memory On | `memory_shared_enabled` | `READY_LIVE_AUTH_REQUIRED` | 0 | N/A | N/A | N/A | N/A | N/A | Live auth required |
| **AB-04** | Independent -> Shared Evidence | `shared_reads_enabled` | `BLOCKED_ABLATION` | 0 | N/A | N/A | N/A | N/A | N/A | G7 `BASE-06` BLOCKED |
| **AB-05** | Critic Off -> Critic On | `critic_agent_enabled` | `BLOCKED_ABLATION` | 0 | N/A | N/A | N/A | N/A | N/A | `critic_agent` DISABLED |
| **AB-06** | Fixed -> Adaptive Routing | `adaptive_routing_enabled` | `BLOCKED_ABLATION` | 0 | N/A | N/A | N/A | N/A | N/A | `supervisor_agent` DISABLED |
| **AB-07** | Always LLM -> Adaptive Fast Path | `model_mode` | `COMPLETED_MOCK_PROVIDER` | 4 | **2.6481x** | **+62.24%** | **+100.00%** | **+100.00%** | 0 | `True` (mock) |
| **AB-08** | Single-Agent -> Specialized (`FINANCE_ONLY`) | `architecture_id` | `READY_FINANCE_ONLY_PARTIAL` | 0 | N/A | N/A | N/A | N/A | N/A | Partial scope |
| **AB-09** | Fixed Multi-Agent -> Adaptive G7 | `adaptive_coordinator_enabled` | `BLOCKED_ABLATION` | 0 | N/A | N/A | N/A | N/A | N/A | Full MA & G7 BLOCKED |
| **AB-10** | Standard -> Managed Gateway | `gemini_gateway_enabled` | `READY_LIVE_AUTH_REQUIRED` | 0 | N/A | N/A | N/A | N/A | N/A | Live auth required |

> [!NOTE]
> `AB-01` and `AB-07` were executed with `MOCK_PROVIDER` (`simulated_provider_latency_ms=8.0`) using alternating arm order and root-group-aware bootstrap CIs (`n_root_groups=4`). This verifies real B1 scheduler dispatch, token/turn reduction, and measurement integrity — it does NOT claim live LLM reasoning quality.
