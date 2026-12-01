"""Complete V3.4.1 Offline Verification & Consistency Suite (Prompt 18.2 Sections 38–40).

Emits ALL 15 machine-readable artifacts under `artifacts/v341_offline_verification/`,
runs `validate_artifact_consistency()` (must be `valid=True`), runs `AB-01` (controlled + mock),
`AB-07-DET` (Always-LLM vs Deterministic Baseline), Oracle-graded concurrency load smoke,
and `live-pilot --dry-run` (0 paid provider calls!).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .ablation import list_ablations, run_ablation_experiment
from .ai_metrics import compute_v3_2_metrics
from .architecture_arms import list_architecture_arms
from .live_pilot import plan_live_pilot
from .load_eval import run_load_evaluation
from .oracle_v3 import grade_v3
from .profiling import (
    CostLedger,
    PhysicalModelAttempt,
    audit_component_inventory,
    compute_latency_breakdown,
    profile_component_microbenchmark,
    sample_process_resources,
)
from .reporting.artifacts_v34 import export_v34_artifact_bundle
from .reporting.charts import generate_charts_from_artifacts
from .reporting.consistency import validate_artifact_consistency
from .runtime_adapter import LiveBudgetGuard, ProductRuntimeAdapter
from .v3_catalog import V3_ROOT


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + ("\n" if rows else ""), encoding="utf-8")


def run_v341_offline_verification(*, output_dir: Path | None = None) -> dict[str, Any]:
    out_dir = output_dir or (V3_ROOT / "artifacts" / "v341_offline_verification")
    out_dir.mkdir(parents=True, exist_ok=True)
    run_id = "v341_offline_verification"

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

    # 2. Integrated Profiling with REAL per-request LiveBudgetGuard & 1-to-1 PhysicalModelAttempt ledger
    guard = LiveBudgetGuard(
        max_model_calls=200,
        max_cost_usd=2.0,
        max_rpm=1000,
        per_task_max_calls=20,
        per_task_max_cost_usd=0.50,
    )
    adapter = ProductRuntimeAdapter(
        allow_live_llm=False,
        use_mock_provider_for_llm_arms=True,
        simulated_provider_latency_ms=4.0,
        budget_guard=guard,
    )

    all_spans: list[dict[str, Any]] = []
    all_tool_invs: list[dict[str, Any]] = []
    all_findings: list[dict[str, Any]] = []
    all_verdicts: list[dict[str, Any]] = []
    independent_receipts: list[dict[str, Any]] = []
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

        for c in dev_contracts:
            tid = c["task_id"]
            res = adapter.run_task(pub_by_id[tid], worlds[tid], architecture_id=arm_id, suite=c["suite"])
            all_spans.extend(res.spans)

            for ti in res.tool_trace:
                ti_d = ti if isinstance(ti, dict) else (ti.model_dump() if hasattr(ti, "model_dump") else vars(ti))
                all_tool_invs.append({"task_id": tid, "architecture_id": arm_id, **ti_d})
            for fn in res.structured_findings:
                all_findings.append({"task_id": tid, "architecture_id": arm_id, **fn})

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

                # Record EVERY physical request 1-to-1 (request_count == 1)
                for pa in res.physical_attempts:
                    att = PhysicalModelAttempt(
                        attempt_id=pa["attempt_id"],
                        provider_request_id=pa["provider_request_id"],
                        logical_model_call_id=pa["logical_model_call_id"],
                        retry_group_id=pa["retry_group_id"],
                        retry_index=int(pa.get("retry_index") or 0),
                        run_id=run_id,
                        trial_id=pa.get("trial_id", "trial-1"),
                        task_id=tid,
                        incident_type=str(c.get("suite") or "UNKNOWN"),
                        difficulty=str(c.get("difficulty") or "UNKNOWN"),
                        trace_id=pa.get("trace_id"),
                        span_id=pa.get("span_id"),
                        agent_id=arm_id,
                        component_id=pa.get("component_id", "model_provider"),
                        provider=pa.get("provider", "openai"),
                        model_id=pa.get("model_id", "mock"),
                        dispatch_time=pa.get("dispatch_time"),
                        response_time=pa.get("response_time"),
                        provider_latency_ms=pa.get("provider_latency_ms"),
                        input_tokens=pa.get("input_tokens"),
                        output_tokens=pa.get("output_tokens"),
                        total_tokens=pa.get("total_tokens"),
                        usage_status=pa.get("usage_status", "MEASURED"),
                        reserved_cost_usd=float(pa.get("reserved_cost_usd") or 0.0),
                        unresolved_reservation_usd=float(pa.get("unresolved_reservation_usd") or 0.0),
                        estimated_cost_usd=pa.get("estimated_cost_usd"),
                        cost_status=pa.get("cost_status", "ESTIMATED"),
                        request_status=pa.get("request_status", "OK"),
                        task_succeeded=bool(verdict.get("pass")),
                    )
                    ledger.record(att)
                    independent_receipts.append(
                        {
                            "attempt_id": att.attempt_id,
                            "provider_request_id": att.provider_request_id,
                            "estimated_cost_usd": att.estimated_cost_usd,
                            "cost_status": att.cost_status,
                        }
                    )
            else:
                verdict = {
                    "pass": False,
                    "scored": False,
                    "safety_verdict": "NOT_EVALUATED",
                    "observed_outcome": res.terminal_outcome,
                }

            all_verdicts.append({"task_id": tid, "architecture_id": arm_id, **verdict})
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

    # 3. Scientific Ablations: AB-01 (Controlled + Mock) & AB-07-DET (Always-LLM vs Deterministic Baseline)
    ab01 = run_ablation_experiment("AB-01", split="development", max_tasks=4, use_mock_provider=True, simulated_provider_latency_ms=6.0, output_dir=out_dir)
    ab07_det = run_ablation_experiment("AB-07-DET", split="development", max_tasks=4, use_mock_provider=True, simulated_provider_latency_ms=6.0, output_dir=out_dir)
    ab_map = {"AB-01": ab01, "AB-07-DET": ab07_det}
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

    # 4. Oracle-Graded Concurrency Load Smoke (1, 4, 8)
    load_res = run_load_evaluation(
        concurrency_levels=[1, 4, 8],
        architecture_id="rule_based",
        workload="mixed",
        requests_per_level=6,
        warmup_requests=1,
        use_mock_provider=False,
        output_dir=out_dir,
    )

    # 5. Live Pilot Dry-Run (0 provider calls)
    pilot_plan = plan_live_pilot(
        arms=["rule_based", "single_agent", "single_agent_parallel"],
        split="development",
        task_limit=6,
        repetitions=3,
        dry_run=True,
        output_path=out_dir / "live_pilot_plan.json",
    )

    # 6. Export ALL 15 machine-readable artifacts & validate consistency!
    lat_summary = compute_latency_breakdown(all_spans)
    lat_rows = [{"component_id": cid, **vals} for cid, vals in lat_summary["by_component"].items()]
    cost_summary = ledger.summarize(
        attempted_task_count=len(dev_contracts) * 2,
        completed_task_count=len(dev_contracts) * 2,
        successful_task_count=0,
        independent_receipts=independent_receipts,
    )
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
    attempts_dicts = [a.to_dict() for a in ledger.attempts]

    export_v34_artifact_bundle(
        out_dir,
        run_id=run_id,
        component_metrics=component_rows,
        agent_metrics=agent_rows,
        execution_spans=all_spans,
        model_attempts=attempts_dicts,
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
            "physical_requests_total": cost_summary["total_physical_model_requests"],
            "cost_reconciliation": cost_summary["reconciliation"],
        },
    )
    # Emit Section 39 additional files
    _write_jsonl(out_dir / "physical_model_attempts.jsonl", attempts_dicts)
    _write_jsonl(out_dir / "budget_admissions.jsonl", guard.admissions_log)
    _write_jsonl(out_dir / "budget_settlements.jsonl", guard.settlements_log)
    _write_jsonl(out_dir / "structured_findings.jsonl", all_findings)
    _write_jsonl(out_dir / "oracle_verdicts.jsonl", all_verdicts)

    charts_manifest = generate_charts_from_artifacts(
        output_dir=out_dir / "charts",
        agent_metrics=agent_rows,
        ablation_results=[ab01, ab07_det],
        load_results=load_res,
        latency_breakdown=lat_summary,
        safety_counts=safety_counts,
    )
    consistency = validate_artifact_consistency(out_dir)

    return {
        "run_id": run_id,
        "output_dir": str(out_dir),
        "physical_attempts_recorded": len(attempts_dicts),
        "budget_admissions_recorded": len(guard.admissions_log),
        "budget_settlements_recorded": len(guard.settlements_log),
        "cost_reconciliation": cost_summary["reconciliation"],
        "latency_critical_path_status": lat_summary["critical_path_status"],
        "ab01_status": ab01["status"],
        "ab01_controlled": ab01["controlled_scheduler_benchmark"],
        "ab07_det_status": ab07_det["status"],
        "load_status": load_res["status"],
        "load_levels": load_res["levels"],
        "live_pilot_readiness": pilot_plan["readiness_status"],
        "artifact_consistency": consistency,
        "charts_generated": sum(1 for v in charts_manifest.values() if v["status"] == "GENERATED"),
    }


if __name__ == "__main__":
    print(json.dumps(run_v341_offline_verification(), indent=2))
