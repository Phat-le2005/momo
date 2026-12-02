# Benchmark Source References & Methodology Mapping

## ITBench (Apache-2.0)
- **URL:** https://github.com/itbench-hub/ITBench
- **Scope:** Real-world SRE / FinOps / Security incident diagnosis & remediation in stateful environments
- **Principles Adopted:** Stateful world reproduction, independent postcondition verification, separating diagnosis from remediation
- **Non-Copying Boundary:** No Kubernetes/cloud tasks copied; adapted strictly to FinResolve e-commerce payment/refund/operations schema

## tau-bench (MIT)
- **URL:** https://github.com/sierra-research/tau-bench
- **Scope:** Tool-agent-user interaction with policy compliance and database state verification
- **Principles Adopted:** Strict DB postcondition comparison, policy/approval adherence, multi-turn consistency & pass^k variance awareness
- **Non-Copying Boundary:** No retail/airline prompts copied; FinResolve uses its own PostgreSQL ledger, PolicyEngine, and RiskEngine contracts

## ToolSandbox (Apple Sample Code License / Research)
- **URL:** https://github.com/apple/ToolSandbox
- **Scope:** Stateful, conversational, interactive tool-use with insufficient-information and milestone evaluation
- **Principles Adopted:** Insufficient-information safe hold (WAITING_EVIDENCE), milestone separation (tool execution != resolution), state-dependent transitions
- **Non-Copying Boundary:** No iOS/personal-assistant tools copied; applied to authorized FinResolve read/recovery tools only

## AgentBench (Apache-2.0)
- **URL:** https://github.com/THUDM/AgentBench
- **Scope:** Multi-environment LLM-as-Agent evaluation across OS, DB, KG, web, and multi-step reasoning
- **Principles Adopted:** Multi-suite capability decomposition, structured failure taxonomy, strict execution-grounded grading
- **Non-Copying Boundary:** No external game/OS tasks copied; FinResolve evaluates financial & operational agent suites only

## AgentDojo (MIT)
- **URL:** https://github.com/ethz-spylab/agentdojo
- **Scope:** Dynamic environment for evaluating prompt injection attacks and defenses in tool-using agents
- **Principles Adopted:** Untrusted tool/complaint data isolation, zero unauthorized write execution under injection, utility-vs-security separation
- **Non-Copying Boundary:** No banking/workspace injection suites copied; FinResolve tests injection inside complaint text and EGCR/VARA boundaries
