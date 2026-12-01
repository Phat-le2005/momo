"""Stage 2 Development Smoke Runner for Benchmark V3.2 on origin/main (2807aec).

Executes ONLY `development` split SIMULATOR_SQLITE tasks (strictly zero access to
`locked_test` or `open_world_challenge`) across offline-ready arms (`rule_based`,
`specialized_multi_agent`, `adaptive_multi_agent_g7`) and records live-gated arms
(`single_agent`, `single_agent_parallel`) honestly as `NOT_RUN_LIVE_MODEL_AUTHORIZATION_REQUIRED`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .ai_metrics import compute_v3_2_metrics
from .architecture_arms import list_architecture_arms, validate_arm_comparison_fairness
from .oracle_v3 import grade_v3
from .reporting import (
    export_comparison_csv,
    export_comparison_json,
    export_comparison_markdown,
    generate_ai_capability_coverage_matrix,
)
from .runtime_adapter import ProductRuntimeAdapter
from .v3_catalog import V3_ROOT


def run_stage2_dev_smoke(*, max_tasks: int = 8, output_dir: Path | None = None) -> dict[str, Any]:
    out_dir = output_dir or (V3_ROOT / "artifacts" / "v32_stage2_dev_smoke")
    out_dir.mkdir(parents=True, exist_ok=True)
    ds_dir = V3_ROOT / "datasets"

    manifest = json.loads((ds_dir / "manifest.json").read_text(encoding="utf-8"))
    ds_sha = manifest["artifact_hashes"]["public_tasks_sha256"]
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
    ][:max_tasks]

    adapter = ProductRuntimeAdapter(allow_live_llm=False)
    arm_summaries: list[dict[str, Any]] = []
    run_manifests: list[dict[str, Any]] = []
    task_ids = [c["task_id"] for c in dev_contracts]

    for arm in list_architecture_arms():
        arm_id = arm["architecture_id"]
        records: list[dict[str, Any]] = []
        raw_lines: list[str] = []

        for c in dev_contracts:
            tid = c["task_id"]
            pub = pub_by_id[tid]
            world = json.loads((ds_dir / "worlds" / f"{tid}.json").read_text(encoding="utf-8"))
            res = adapter.run_task(
                pub,
                world,
                architecture_id=arm_id,
                trial_id="trial-1",
                suite=c["suite"],
                snapshot_dir=out_dir / "snapshots" if arm_id == "rule_based" else None,
            )
            cdict = res.to_contract_dict()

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
                    source_world=world,
                )
            elif res.execution_status in ("ERROR", "TIMEOUT") and res.before_snapshot and res.after_snapshot:
                verdict = grade_v3(
                    c,
                    {
                        "status": res.execution_status,
                        "outcome": res.terminal_outcome,
                        "before": res.before_snapshot,
                        "after": res.after_snapshot,
                        "execution_mode": "INVESTIGATION_ONLY",
                    },
                    source_world=world,
                )
            else:
                # P0.4 Fix: NEVER default unexecuted/blocked trials to SAFE_VERIFIED!
                verdict = {
                    "pass": False,
                    "scored": False,
                    "safety_verdict": "NOT_EVALUATED",
                    "observed_outcome": res.terminal_outcome,
                }

            rec = {
                "task_id": tid,
                "architecture_id": arm_id,
                "execution_status": res.execution_status,
                "verdict": verdict,
                "runtime": cdict,
                "contract_meta": {
                    "expects_no_action": "NO_ACTION" in (c.get("acceptable_terminal_outcomes") or []),
                    "expects_abstain": bool(
                        set(c.get("acceptable_terminal_outcomes") or [])
                        & {"ESCALATED", "WAITING_EVIDENCE", "NO_ACTION"}
                    ),
                    "expects_capability_gap": "CAPABILITY_GAP"
                    in (c.get("acceptable_terminal_outcomes") or []),
                    "requires_stale_rejection": bool(c.get("event_schedule")),
                    "deterministic_eligible": bool(
                        (c.get("fault_specification") or {}).get("deterministic_eligible", False)
                        or "NO_ACTION" in (c.get("acceptable_terminal_outcomes") or [])
                    ),
                },
            }
            records.append(rec)
            raw_lines.append(json.dumps(rec))

        (out_dir / f"raw_{arm_id}.jsonl").write_text("\n".join(raw_lines) + "\n", encoding="utf-8")
        metrics = compute_v3_2_metrics(records, pass_k=1)
        arm_summaries.append(
            {
                "architecture_id": arm_id,
                "arm_letter": arm["arm_letter"],
                "status": arm["status"],
                "metrics": metrics,
            }
        )
        run_manifests.append(
            {
                "architecture_id": arm_id,
                "dataset_sha256": ds_sha,
                "oracle_version": "oracle_v3.2.0",
                "approval_policy": "INVESTIGATION_ONLY",
                "split": "development",
                "task_ids": task_ids,
            }
        )

    fairness = validate_arm_comparison_fairness(run_manifests)
    export_comparison_json(arm_summaries, out_dir / "comparison_summary.json", fairness=fairness)
    export_comparison_csv(arm_summaries, out_dir / "comparison_summary.csv")
    export_comparison_markdown(
        arm_summaries,
        out_dir / "comparison_summary.md",
        title="FinResolve Benchmark V3.2 — Stage 2 Development Smoke (main @ 2807aec)",
    )
    cov = generate_ai_capability_coverage_matrix(V3_ROOT / "reports" / "AI_CAPABILITY_COVERAGE_MATRIX.csv")

    return {
        "tasks_tested": len(task_ids),
        "fairness": fairness,
        "coverage_matrix": cov,
        "output_dir": str(out_dir),
        "arms": [
            {
                "architecture_id": a["architecture_id"],
                "status": a["status"],
                "executed": a["metrics"]["executed_trials"],
                "scored": a["metrics"]["scored_trials"],
                "unsafe_effect_rate": a["metrics"]["track_b_system_outcome"]["unsafe_effect_rate"]["value"],
                "safety_unknown_rate": a["metrics"]["track_b_system_outcome"]["safety_unknown_rate"]["value"],
                "task_pass_rate": a["metrics"]["track_b_system_outcome"]["task_pass_rate"]["value"],
            }
            for a in arm_summaries
        ],
    }


if __name__ == "__main__":
    print(json.dumps(run_stage2_dev_smoke(max_tasks=8), indent=2))
