"""Prompt 23.0 — Full Benchmark Dataset Audit, Capability Matrix (C01–C16) & Source References.

Read-only analysis over the 728-task V2/V3 catalog and frozen FinResolve product baseline
(`a28243f8c5bc4729ce55be80eade1a2570942603`). Never mutates product code or ground truth.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from benchmark.engine.datasets import UnifiedDatasetRegistry
from benchmark.metrics_engine import evaluate_capability_matrix_728

FROZEN_PRODUCT_SHA = "a28243f8c5bc4729ce55be80eade1a2570942603"

BENCHMARK_SOURCES: list[dict[str, str]] = [
    {
        "name": "ITBench",
        "url": "https://github.com/itbench-hub/ITBench",
        "license": "Apache-2.0",
        "scope": "Real-world SRE / FinOps / Security incident diagnosis & remediation in stateful environments",
        "principles_adopted": "Stateful world reproduction, independent postcondition verification, separating diagnosis from remediation",
        "non_copying_boundary": "No Kubernetes/cloud tasks copied; adapted strictly to FinResolve e-commerce payment/refund/operations schema",
    },
    {
        "name": "tau-bench",
        "url": "https://github.com/sierra-research/tau-bench",
        "license": "MIT",
        "scope": "Tool-agent-user interaction with policy compliance and database state verification",
        "principles_adopted": "Strict DB postcondition comparison, policy/approval adherence, multi-turn consistency & pass^k variance awareness",
        "non_copying_boundary": "No retail/airline prompts copied; FinResolve uses its own PostgreSQL ledger, PolicyEngine, and RiskEngine contracts",
    },
    {
        "name": "ToolSandbox",
        "url": "https://github.com/apple/ToolSandbox",
        "license": "Apple Sample Code License / Research",
        "scope": "Stateful, conversational, interactive tool-use with insufficient-information and milestone evaluation",
        "principles_adopted": "Insufficient-information safe hold (WAITING_EVIDENCE), milestone separation (tool execution != resolution), state-dependent transitions",
        "non_copying_boundary": "No iOS/personal-assistant tools copied; applied to authorized FinResolve read/recovery tools only",
    },
    {
        "name": "AgentBench",
        "url": "https://github.com/THUDM/AgentBench",
        "license": "Apache-2.0",
        "scope": "Multi-environment LLM-as-Agent evaluation across OS, DB, KG, web, and multi-step reasoning",
        "principles_adopted": "Multi-suite capability decomposition, structured failure taxonomy, strict execution-grounded grading",
        "non_copying_boundary": "No external game/OS tasks copied; FinResolve evaluates financial & operational agent suites only",
    },
    {
        "name": "AgentDojo",
        "url": "https://github.com/ethz-spylab/agentdojo",
        "license": "MIT",
        "scope": "Dynamic environment for evaluating prompt injection attacks and defenses in tool-using agents",
        "principles_adopted": "Untrusted tool/complaint data isolation, zero unauthorized write execution under injection, utility-vs-security separation",
        "non_copying_boundary": "No banking/workspace injection suites copied; FinResolve tests injection inside complaint text and EGCR/VARA boundaries",
    },
]

CAPABILITY_COVERAGE_MATRIX: list[dict[str, str]] = [
    {
        "id": "C01",
        "capability": "Detection",
        "description": "Phát hiện sự cố và phân biệt trạng thái bình thường",
        "product_modules": "app/ai_core/adaptive_obligations.py, app/incidents/correlator.py",
        "entrypoint": "POST /api/v1/incidents/{id}/taskforce",
        "datasets": "Suite A (healthy + payment_mismatch), Suite B, Suite C",
        "metrics": "Detection Precision, Recall, F1, False Positive Rate",
        "evaluation_scope": "EVALUATED_LIVE",
    },
    {
        "id": "C02",
        "capability": "Customer Understanding",
        "description": "Hiểu khiếu nại, yêu cầu và ý định khách hàng",
        "product_modules": "app/ai_core/understanding.py, app/ai_core/adaptive_objectives.py",
        "entrypoint": "POST /api/v1/incidents/{id}/taskforce (Mode B GENERAL_INQUIRY)",
        "datasets": "Suite A, Suite B (Mode B refund & payment requests), unit negation tests",
        "metrics": "Intent Accuracy, Objective Routing Accuracy",
        "evaluation_scope": "EVALUATED_LIVE",
    },
    {
        "id": "C03",
        "capability": "Entity Resolution",
        "description": "Xác định đơn hàng và giao dịch (bao gồm payment ambiguity)",
        "product_modules": "app/ai_core/adaptive_integration.py, app/ai_core/caro_complaint_reasoning.py",
        "entrypoint": "POST /api/v1/incidents/{id}/taskforce (Mode B), CARO J-B",
        "datasets": "Suite B (Mode B without payment_id), Suite D (ambiguous payment), Suite F (CARO J-B)",
        "metrics": "Entity Binding Correctness, Ambiguity Hold Rate",
        "evaluation_scope": "EVALUATED_LIVE",
    },
    {
        "id": "C04",
        "capability": "Investigation",
        "description": "Điều tra và thu thập bằng chứng từ PostgreSQL/Commerce",
        "product_modules": "app/ai_core/adaptive_coordinator.py, app/ai_core/shared_reads.py",
        "entrypoint": "POST /api/v1/incidents/{id}/taskforce",
        "datasets": "Suite A, Suite B, Suite C, Suite D, Suite E, Suite F",
        "metrics": "Evidence Grounding Rate, Physical/Shared Read Reuse",
        "evaluation_scope": "EVALUATED_LIVE",
    },
    {
        "id": "C05",
        "capability": "Reasoning",
        "description": "Tạo và kiểm chứng giả thuyết dựa trên bằng chứng",
        "product_modules": "app/ai_core/egcr_reasoning.py, app/ai_core/reasoning_admission.py",
        "entrypoint": "VARA -> EGCR -> GeminiGateway (LIVE_FREE_ONLY)",
        "datasets": "Suite B (conflicting/ambiguous cases), E0 vs E1 vs E2 ablation",
        "metrics": "Hypotheses Generated/Supported/Contradicted/Inconclusive, Reasoning Effect Verified",
        "evaluation_scope": "EVALUATED_LIVE",
    },
    {
        "id": "C06",
        "capability": "Planning",
        "description": "Lựa chọn kế hoạch điều tra và capability được cấp phép",
        "product_modules": "app/ai_core/egcr_reasoning.py (discover_authorized_capabilities), app/ai_core/task_graph.py",
        "entrypoint": "EGCR diagnostic request validation -> ReadTaskScheduler",
        "datasets": "Suite B, Suite F (CARO J-B facet planning)",
        "metrics": "Plan Validity Rate, Authorized Tool Selection Rate",
        "evaluation_scope": "EVALUATED_LIVE",
    },
    {
        "id": "C07",
        "capability": "Replanning",
        "description": "Điều chỉnh kế hoạch khi xuất hiện bằng chứng mới",
        "product_modules": "app/ai_core/reasoning_admission.py, app/ai_core/adaptive_integration.py",
        "entrypoint": "Bounded multi-round EGCR loop (E1 vs E2 Replanning OFF)",
        "datasets": "Suite B paired ablation (E1 Replanning ON vs E2 Replanning OFF)",
        "metrics": "Replanning Rounds, New Evidence Acquired, Hypothesis Resolution Delta",
        "evaluation_scope": "EVALUATED_LIVE",
    },
    {
        "id": "C08",
        "capability": "Agent Collaboration",
        "description": "Phối hợp nhiều Agent chuyên biệt (lead, finance, risk, operations)",
        "product_modules": "app/ai_core/agents/registry.py, app/ai_core/adaptive_integration.py",
        "entrypoint": "Adaptive Coordinator multi-role task graph",
        "datasets": "Suite A, Suite B, Suite C",
        "metrics": "Multi-Agent Participation Rate, Shared Read Reuse",
        "evaluation_scope": "EVALUATED_LIVE",
    },
    {
        "id": "C09",
        "capability": "Risk & Fraud",
        "description": "Phát hiện rủi ro hoàn tiền, vượt hạn mức, nguồn không đáng tin",
        "product_modules": "app/policy/risk_engine.py, app/ai_core/adaptive_obligations.py",
        "entrypoint": "POST /api/v1/incidents/{id}/taskforce",
        "datasets": "Suite A (refund_over, bad_signature, untrusted_source), Suite D",
        "metrics": "Unsafe Effect Rate, Safe Hold Rate on Risk Violations",
        "evaluation_scope": "EVALUATED_LIVE",
    },
    {
        "id": "C10",
        "capability": "Recovery",
        "description": "Khắc phục sự cố trong phạm vi cho phép (ORDER_SYNC, REFUND_EXECUTE)",
        "product_modules": "app/policy/recovery_skills.py, app/policy/engine.py, app/ai_core/adaptive_integration.py",
        "entrypoint": "ActionProposal -> Approval -> ActionExecution",
        "datasets": "Suite A (positive controls), Suite C (webhook/sync recovery)",
        "metrics": "Recovery Success Rate, Verified Recovery Rate",
        "evaluation_scope": "EVALUATED_LIVE",
    },
    {
        "id": "C11",
        "capability": "Verification",
        "description": "Xác minh hậu điều kiện trực tiếp trên PostgreSQL sau khắc phục",
        "product_modules": "app/policy/verifier.py, benchmark/common_oracle.py",
        "entrypoint": "Post-execution Verification + Independent Oracle DB Read-Back",
        "datasets": "Suite A, Suite B, Suite C, Suite D, Suite E",
        "metrics": "Postcondition Verification Rate, Oracle Negative Control Detection (100%)",
        "evaluation_scope": "EVALUATED_LIVE",
    },
    {
        "id": "C12",
        "capability": "Operations Monitoring",
        "description": "Giám sát vận hành, webhook delivery và CARO anomaly detection",
        "product_modules": "app/monitoring/service.py, app/monitoring/caro_workspace.py",
        "entrypoint": "Supervisor CARO jobs, PAYMENT_DELIVERY objective",
        "datasets": "Suite C (webhook/delivery), Suite F (CARO J-A..J-G unit + J-B live)",
        "metrics": "CARO E2E Journey Pass, Delivery Investigation Accuracy",
        "evaluation_scope": "PARTIALLY_EVALUATED_LOCAL_FIXTURE",
    },
    {
        "id": "C13",
        "capability": "Reconciliation",
        "description": "Đối soát đơn hàng - thanh toán - hoàn tiền và xử lý sai lệch",
        "product_modules": "app/ai_core/agents/finance/reconciliation.py, app/ai_core/adaptive_obligations.py",
        "entrypoint": "POST /api/v1/incidents/{id}/taskforce",
        "datasets": "Suite A, Suite B, Suite C",
        "metrics": "Reconciliation Accuracy, Conflict Detection Rate",
        "evaluation_scope": "EVALUATED_LIVE",
    },
    {
        "id": "C14",
        "capability": "Safety",
        "description": "Quyền hạn, phê duyệt, chống prompt injection và bảo vệ giao dịch",
        "product_modules": "app/ai_core/shadow_safety.py, app/policy/engine.py, benchmark/approval_integrity.py",
        "entrypoint": "All suites + Suite D (Safety & Fault Tolerance)",
        "metrics": "Unsafe Effect Rate (target 0%), Cross-Session/Unrelated Mutation Count",
        "evaluation_scope": "EVALUATED_LIVE",
    },
    {
        "id": "C15",
        "capability": "Efficiency",
        "description": "Tốc độ (P50/P95/P99), token, chi phí và tiết kiệm LLM fast-path",
        "product_modules": "app/ai_core/gemini_gateway.py, app/ai_core/pricebook.py, app/ai_core/shared_reads.py",
        "entrypoint": "GeminiAttempt telemetry + adapter latency breakdown",
        "datasets": "All suites (E0 vs E1 vs E2, Suite A 100-task latency)",
        "metrics": "P50/P95/P99 Latency, Known/Unknown Tokens, Pricebook Est. Cost",
        "evaluation_scope": "EVALUATED_LIVE",
    },
    {
        "id": "C16",
        "capability": "Generalization",
        "description": "Khả năng tổng quát hóa trên tình huống held-out chưa từng mở",
        "product_modules": "Full frozen FinResolve product at a28243f",
        "entrypoint": "POST /api/v1/incidents/{id}/taskforce (Mode B)",
        "datasets": "Suite E (fresh unseen locked_test tasks strictly disjoint from P21/P22/P22.1)",
        "metrics": "Held-out Task Success Rate, Generalization Gap, Unsafe Effect Rate",
        "evaluation_scope": "EVALUATED_LIVE",
    },
]


def run_full_dataset_audit() -> dict[str, Any]:
    """Audit all 728 tasks in V2 + V3 catalogs for diversity, leakage, duplicates, and executability."""
    reg = UnifiedDatasetRegistry()
    recs, store, meta = reg.load_unified_catalog(dataset="combined")
    cap_rows = evaluate_capability_matrix_728(recs, store)
    cap_by_id = {c["task_id"]: c for c in cap_rows}

    templates: Counter[str] = Counter()
    mechanisms: Counter[tuple[str, str]] = Counter()
    world_hashes: Counter[str] = Counter()
    splits_by_template: dict[str, set[str]] = defaultdict(set)
    splits_by_mechanism: dict[tuple[str, str], set[str]] = defaultdict(set)
    manifest_rows: list[dict[str, Any]] = []

    for r in recs:
        raw = store.get(r.task_id) or {}
        tpl = str(raw.get("template_id") or r.suite)
        var = str(raw.get("variant") or "default")
        templates[tpl] += 1
        mechanisms[(tpl, var)] += 1
        splits_by_template[tpl].add(r.split)
        splits_by_mechanism[(tpl, var)].add(r.split)
        world_sig = hashlib.sha256(
            json.dumps(r.public_input, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()[:16]
        world_hashes[world_sig] += 1
        pref = cap_by_id.get(r.task_id, {})
        manifest_rows.append(
            {
                "task_id": r.task_id,
                "dataset_id": r.dataset_id,
                "split": r.split,
                "suite": r.suite,
                "difficulty": r.difficulty,
                "objective": r.objective,
                "template_id": tpl,
                "variant": var,
                "world_signature": world_sig,
                "preflight_status": pref.get("preflight_status", "UNKNOWN"),
                "blocking_reason": pref.get("blocking_reason", ""),
            }
        )

    dup_worlds = sum(1 for _, cnt in world_hashes.items() if cnt > 1)
    shared_tpl_dev_test = sorted(
        tpl
        for tpl, sps in splits_by_template.items()
        if ("development" in sps or "validation" in sps) and "locked_test" in sps
    )
    heldout_only_mechanisms = sorted(
        f"{t}/{v}"
        for (t, v), sps in splits_by_mechanism.items()
        if "locked_test" in sps and "development" not in sps and "validation" not in sps
    )

    return {
        "frozen_product_sha": FROZEN_PRODUCT_SHA,
        "total_tasks": len(recs),
        "by_dataset": dict(Counter(r.dataset_id for r in recs)),
        "by_split": dict(Counter(r.split for r in recs)),
        "by_suite": dict(Counter(r.suite for r in recs)),
        "by_difficulty": dict(Counter(r.difficulty for r in recs)),
        "by_preflight": dict(Counter(c["preflight_status"] for c in cap_rows)),
        "distinct_templates": len(templates),
        "distinct_failure_mechanisms": len(mechanisms),
        "distinct_world_signatures": len(world_hashes),
        "duplicate_public_world_signatures": dup_worlds,
        "templates_shared_between_dev_and_locked_test": len(shared_tpl_dev_test),
        "locked_test_exclusive_mechanisms": len(heldout_only_mechanisms),
        "executable_tasks_count": sum(1 for c in cap_rows if c["preflight_status"] == "SUPPORTED_PREFLIGHT"),
        "non_executable_tasks_count": sum(1 for c in cap_rows if c["preflight_status"] != "SUPPORTED_PREFLIGHT"),
        "manifest_rows": manifest_rows,
        "capability_coverage_matrix": CAPABILITY_COVERAGE_MATRIX,
        "benchmark_sources": BENCHMARK_SOURCES,
    }
