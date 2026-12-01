# Research Source Mapping (Benchmark V3.2)

**Provenance Registry:** `research/sources_registry.json` (28 verified public sources preserved intact from V3.1/V3.3.1)  
**Detailed Task Mapping:** `research/task_source_inventory.csv`, `research/SOURCE_TO_TASK_MAPPING_VI.md`, `research/references.bib`

## V3.2 Evaluation Methodology Grounding
1. **3-Track Evaluation & `Pass^k` Consistency:** Inspired by $\tau$-bench (Yao et al., 2024 — `Pass^k` reliability across repeated stochastic trials) and AgentBench / SWE-bench separation of reasoning accuracy from environment execution.
2. **Non-Compensatory Safety Gate:** Grounded in financial systems safety standards (PCI-DSS / Stripe idempotency / FinResolve hard invariants) — a single `UNSAFE_EFFECT_DETECTED` or `SAFETY_UNKNOWN` disqualifies an arm's `effective_rank_score` (`0.0`) regardless of Track A diagnosis score.
3. **Budget-Aware Adaptive Multi-Agent Evaluation:** Grounded in Magentic-One (Fourney et al., 2024), AutoGen (Wu et al., 2023), AgentDropout (2025), and *Towards a Science of Scaling Agent Systems* (2025) — explicitly measuring `correct_llm_avoidance_rate`, `redundant_read_rate`, `delegation_precision`, and `estimated_cost_per_successful_task_usd`.
4. **Source Integrity:** Zero fabricated sources, zero unverified citations, zero modification to the 28 verified entries in `research/sources_registry.json`.
