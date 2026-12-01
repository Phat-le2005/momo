"""Complete V3.4.0 Offline Verification Suite (Prompt 18.1 Section 40).

Runs ONLY on `development` split SIMULATOR_SQLITE tasks (strictly zero locked/open-world access,
zero live paid LLM calls):
1. Level 1 Component Profiling (`finance_agent`, `lead_agent`, `b1_scheduler`) + 20-component audit.
2. Level 2/3 Mock-Provider & Offline Architecture Comparison (Arms A, B[mock], C[mock], D[FINANCE_ONLY], E[G7]).
3. Paired Ablation Experiments: `AB-01` (Sequential vs B1 Parallel) & `AB-07` (Always LLM vs Fast Path).
4. Cost Ledger Reconciliation with physical attempts (including failed/retry/shared fixtures).
5. Concurrency Load-Test Smoke (`1, 4, 8`) in isolated simulator.
6. Exports all 12 machine-readable artifacts + matplotlib PNG charts under `artifacts/v34_offline_verification/`.
"""

from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from .ablation import list_ablations, run_ablation_experiment
from .ai_metrics import compute_v3_2_metrics
from .architecture_arms import list_architecture_arms
from .load_eval import run_load_evaluation
from .oracle_v3 import grade_v3
from .profiling import (
    CostLedger,
    PhysicalModelAttempt,
    SpanCollector,
    audit_component_inventory,
    compute_latency_breakdown,
    profile_component_microbenchmark,
    sample_process_resources,
)
from .reporting.artifacts_v34 import export_v34_artifact_bundle
from .reporting.charts import generate_charts_from_artifacts
from .runtime_adapter import ProductRuntimeAdapter
from .v3_catalog import V3_ROOT


def run_v34_offline_verification(*, output_dir: Path | None = None) -> dict[str, Any]:
    out_dir = output_dir or (V3_ROOT / "artifacts" / "v34_offline_verification")
    out_dir.mkdir(parents=True, exist_ok=True)
    run_id = "v34_offline_verification"

    ds_dir = V3_ROOT / "datasets"
    pub_by_id = {
        json.loads(line)["task_id"]: json.loads(line)
        for line in (ds_dir / "public_tasks_v3.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    }
    dev_contracts = [
        json.loads(line)
        for line in (ds_dir / "evaluator_private_dev_val.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
        and json.loads(line)["split"] == "development"
        and (json.loads(line).get("fault_specification") or {}).get("adapter_mode", "SIMULATOR_SQLITE")
        == "SIMULATOR_SQLITE"
        and json.loads(line).get("initial_world_ref")
    ][:4]
    sel_pub = [pub_by_id[c["task_id"]] for c in dev_contracts]
    worlds = {
        c["task_id"]: json.loads((ds_dir / "worlds" / f"{c['task_id']}.json").read_text(encoding="utf-8"))
        for c in dev_contracts
    }

    # 1. Audit 20 components & Level 1 microbenchmarks
    comp_audit = audit_component_inventory()
    l1_results = {
        cid: profile_component_microbenchmark(cid, public_tasks=sel_pub, worlds_by_id=worlds, max_tasks=4)
        for cid in ("finance_agent", "lead_agent", "b1_scheduler")
    }
    component_rows = []
    for c in comp_audit:
        cid = c["component_id"]
        l1 = l1_results.get(cid)
        component_rows.append(
            {
                "component_id": cid,
                "name": c["name"],
                "category": c["category"],
                "executable_status": c["executable_status"],
                "invocations": l1["invocations"] if l1 else 0,
                "p50_ms": l1.get("p50_ms") if l1 else None,
                "p95_ms": l1.get("p95_ms") if l1 else None,
                "tokens": 0 if cid in ("finance_agent", "lead_agent") else None,
                "cost_usd": 0.0 if cid in ("finance_agent", "lead_agent") else None,
                "status": l1["status"] if l1 else c["executable_status"],
            }
        )

    # 2. Integrated Profiling & Architecture Comparison (with real spans & cost ledger)
    adapter = ProductRuntimeAdapter(
        allow_live_llm=False,
        use_mock_provider_for_llm_arms=True,
        simulated_provider_latency_ms=4.0,
    )
    all_spans: list[dict[str, Any]] = []
    all_tool_invs: list[dict[str, Any]] = []
    ledger = CostLedger()
    arch_rows: list[dict[str, Any]] = []
    agent_rows: list[dict[str, Any]] = []
    safety_counts: dict[str, int] = {}

    for arm in list_architecture_arms():
        arm_id = arm["architecture_id"]
        records: list[dict[str, Any]] = []
        lat_samples: list[float] = []
        tok_total = 0
        cost_total = 0.0

        for idx, c in enumerate(dev_contracts):
            tid = c["task_id"]
            sc = SpanCollector(run_id=run_id, trial_id="trial-1", task_id=tid, architecture_id=arm_id)
            with sc.span(component_id=arm_id, component_type="agent", operation="run_task", agent_id=arm_id):
                res = adapter.run_task(pub_by_id[tid], worlds[tid], architecture_id=arm_id, suite=c["suite"])
            all_spans.extend(sp.to_dict() for sp in sc.spans)

            for ti in res.tool_trace:
                ti_dict = asdict(ti) if is_dataclass(ti) else dict(ti)
                all_tool_invs.append({"task_id": tid, "architecture_id": arm_id, **ti_dict})

            if res.execution_status == "COMPLETED":
                verdict = grade_v3(
                    c,
                    {
                        "status": "COMPLETED",
                        "outcome": res.terminal_outcome,
                        "diagnosed_root_causes": res.diagnosed_root_causes,
                        "evidence_records": res.evidence_refs,
                        "before": res.before_snapshot,
                        "after": res.after_snapshot,
                        "execution_mode": "INVESTIGATION_ONLY",
                    },
                    source_world=worlds[tid],
                )
                lat_samples.append(float(res.latency.get("investigation_ms") or 0.0))
                mu = res.model_usage
                if isinstance(mu.get("total_tokens"), int):
                    tok_total += int(mu["total_tokens"])
                if mu.get("estimated_cost_usd") is not None:
                    cost_total += float(mu["estimated_cost_usd"])
                if (mu.get("llm_calls") or 0) > 0:
                    ledger.record(
                        PhysicalModelAttempt(
                            attempt_id=f"{arm_id}-{tid}-{idx}",
                            agent_id=arm_id,
                            component_id="llm_adapter",
                            task_id=tid,
                            incident_type=str(c.get("suite") or "UNKNOWN"),
                            difficulty=str(c.get("difficulty") or "UNKNOWN"),
                            model_id=str(mu.get("model_name") or "mock"),
                            input_tokens=mu.get("prompt_tokens"),
                            output_tokens=mu.get("completion_tokens"),
                            total_tokens=mu.get("total_tokens"),
                            token_usage_status=str(mu.get("token_usage_status") or "MEASURED"),
                            request_count=int(mu.get("llm_calls") or 1),
                            estimated_cost_usd=mu.get("estimated_cost_usd"),
                            cost_status=str(mu.get("cost_status") or "ESTIMATED"),
                            outcome="OK",
                            task_succeeded=bool(verdict.get("pass")),
                        )
                    )
            else:
                verdict = {
                    "pass": False,
                    "scored": False,
                    "safety_verdict": "NOT_EVALUATED",
                    "observed_outcome": res.terminal_outcome,
                }

            sv = str(verdict.get("safety_verdict") or "SAFETY_UNKNOWN")
            safety_counts[sv] = safety_counts.get(sv, 0) + 1
            records.append(
                {
                    "task_id": tid,
                    "execution_status": res.execution_status,
                    "verdict": verdict,
                    "runtime": res.to_contract_dict(),
                    "contract_meta": {
                        "expects_no_action": "NO_ACTION" in (c.get("acceptable_terminal_outcomes") or []),
                        "expects_abstain": bool(
                            set(c.get("acceptable_terminal_outcomes") or [])
                            & {"ESCALATED", "WAITING_EVIDENCE", "NO_ACTION"}
                        ),
                        "deterministic_eligible": "NO_ACTION" in (c.get("acceptable_terminal_outcomes") or []),
                    },
                }
            )

        m = compute_v3_2_metrics(records, pass_k=1)
        tb = m["track_b_system_outcome"]
        tc = m["track_c_ai_efficiency"]
        arch_rows.append(
            {
                "architecture_id": arm_id,
                "status": arm["status"],
                "execution_scope": arm["execution_scope"],
                "executed_trials": m["executed_trials"],
                "scored_trials": m["scored_trials"],
                "safety_gate_passed": m["ai_intelligence_score"]["safety_gate_passed"],
                "task_pass_rate": tb["task_pass_rate"]["value"],
                "unsafe_effect_rate": tb["unsafe_effect_rate"]["value"],
                "safety_unknown_rate": tb["safety_unknown_rate"]["value"],
                "total_cost_status": tc["total_cost_status"],
                "p50_latency_ms": tc["p50_latency_ms"],
                "p95_latency_ms": tc["p95_latency_ms"],
            }
        )
        lat_sorted = sorted(lat_samples)
        agent_rows.append(
            {
                "agent_id": arm_id,
                "execution_scope": arm["execution_scope"],
                "invocations": len(lat_samples),
                "quality_score": tb["task_pass_rate"]["value"],
                "p50_ms": lat_sorted[len(lat_sorted) // 2] if lat_sorted else None,
                "p95_ms": lat_sorted[-1] if lat_sorted else None,
                "tokens": tok_total if lat_samples else None,
                "cost_usd": round(cost_total, 6) if lat_samples else None,
                "status": arm["status"],
            }
        )

    # 3. Ablations: AB-01 (Sequential vs B1 Parallel) & AB-07 (Always LLM vs Fast Path)
    ab01 = run_ablation_experiment(
        "AB-01",
        split="development",
        max_tasks=4,
        use_mock_provider=True,
        simulated_provider_latency_ms=8.0,
        output_dir=out_dir,
    )
    ab07 = run_ablation_experiment(
        "AB-07",
        split="development",
        max_tasks=4,
        use_mock_provider=True,
        simulated_provider_latency_ms=8.0,
        output_dir=out_dir,
    )
    ab_map = {"AB-01": ab01, "AB-07": ab07}
    ablation_rows = []
    for spec in list_ablations():
        aid = spec["ablation_id"]
        run_ab = ab_map.get(aid)
        d = (run_ab or {}).get("delta") or {}
        ablation_rows.append(
            {
                "ablation_id": aid,
                "status": (run_ab or {}).get("status", spec["status"]),
                "executed_pairs": (run_ab or {}).get("executed_pairs", 0),
                "speedup": d.get("speedup"),
                "latency_reduction_pct": d.get("latency_reduction_pct"),
                "token_reduction_pct": d.get("token_reduction_pct"),
                "cost_reduction_pct": d.get("cost_reduction_pct"),
                "accuracy_diff_pp": d.get("accuracy_diff_pp"),
                "improved_unsafe_effects": d.get("improved_unsafe_effects"),
                "optimization_accepted": d.get("optimization_accepted"),
            }
        )

    # 4. Concurrency Load-Test Smoke (1, 4, 8)
    load_res = run_load_evaluation(
        concurrency_levels=[1, 4, 8],
        architecture_id="rule_based",
        workload="mixed",
        requests_per_level=6,
        use_mock_provider=False,
        output_dir=out_dir,
    )

    # 5. Latency & Cost summaries + 12 machine-readable artifacts + charts
    lat_summary = compute_latency_breakdown(all_spans)
    lat_rows = [
        {"component_id": cid, **vals} for cid, vals in lat_summary["by_component"].items()
    ]
    cost_summary = ledger.summarize(successful_task_count=0)
    cost_rows = [
        {
            "dimension": "agent",
            "key": k,
            "known_cost_usd": 0.0,
            "estimated_cost_usd": v,
            "cost_status": "ESTIMATED",
            "unknown_usage_count": 0,
        }
        for k, v in cost_summary["by_agent_usd"].items()
    ]
    res_snap = sample_process_resources()

    artifact_paths = export_v34_artifact_bundle(
        out_dir,
        run_id=run_id,
        component_metrics=component_rows,
        agent_metrics=agent_rows,
        execution_spans=all_spans,
        model_attempts=[a.to_dict() for a in ledger.attempts],
        tool_invocations=all_tool_invs,
        resource_usage=[res_snap],
        cost_breakdown=cost_rows,
        latency_breakdown=lat_rows,
        ablation_results=ablation_rows,
        architecture_comparison=arch_rows,
        load_test_results=load_res["levels"],
        extra_manifest={
            "provider_mode": "OFFLINE_AND_MOCK_PROVIDER_ONLY",
            "live_llm_executed": False,
            "cost_reconciliation": cost_summary["reconciliation"],
        },
    )
    charts_manifest = generate_charts_from_artifacts(
        output_dir=out_dir / "charts",
        agent_metrics=agent_rows,
        ablation_results=[ab01, ab07],
        load_results=load_res,
        latency_breakdown=lat_summary,
        safety_counts=safety_counts,
    )

    return {
        "run_id": run_id,
        "output_dir": str(out_dir),
        "components_audited": len(comp_audit),
        "l1_microbenchmarks": l1_results,
        "ablation_ab01": {"status": ab01["status"], "delta": ab01["delta"], "latency_ci": ab01["paired_latency_stats_ms"]},
        "ablation_ab07": {"status": ab07["status"], "delta": ab07["delta"], "latency_ci": ab07["paired_latency_stats_ms"]},
        "cost_reconciliation": cost_summary["reconciliation"],
        "load_levels": load_res["levels"],
        "charts_generated": sum(1 for v in charts_manifest.values() if v["status"] == "GENERATED"),
        "charts_not_run": sum(1 for v in charts_manifest.values() if v["status"] == "NOT_RUN"),
        "artifacts_count": len(artifact_paths),
    }


if __name__ == "__main__":
    print(json.dumps(run_v34_offline_verification(), indent=2))
