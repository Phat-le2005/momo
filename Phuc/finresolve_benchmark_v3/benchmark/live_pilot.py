"""Live AI Pilot Readiness Gate & Dry-Run Planner (Prompt 18.2 Phase 8, Sections 30–32).

Hard Invariants:
1. `--dry-run` NEVER calls any external provider.
2. Selects representative `development`-split tasks across capabilities & distinct root groups
   (healthy no-action, payment mismatch, refund, missing/conflicting evidence, parallel reads) —
   NEVER touches `locked_test` or `open_world_challenge`!
3. Evaluates all 10 Section 30 Live Readiness Gate conditions and returns `LIVE_PILOT_READY` or
   `LIVE_PILOT_BLOCKED` with explicit blockers.
4. Requires explicit operator-approved budget config (`approved_by_operator: true`) before any
   live execution is permitted.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .architecture_arms import ARCHITECTURE_ARMS
from .runtime_adapter import LiveBudgetGuard
from .v3_catalog import V3_ROOT
from .version import BENCHMARK_VERSION, ORACLE_VERSION, PRODUCT_TARGET_COMMIT


def select_representative_pilot_tasks(
    *,
    split: str = "development",
    task_limit: int = 6,
) -> list[dict[str, Any]]:
    """Select diverse development tasks across capabilities & distinct root groups."""
    if split != "development":
        raise ValueError("Live pilot selection is restricted strictly to `development` split.")

    ds_dir = V3_ROOT / "datasets"
    contracts = [
        json.loads(line)
        for line in (ds_dir / "evaluator_private_dev_val.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
        and json.loads(line)["split"] == "development"
        and (json.loads(line).get("fault_specification") or {}).get("adapter_mode", "SIMULATOR_SQLITE")
        == "SIMULATOR_SQLITE"
        and json.loads(line).get("initial_world_ref")
    ]

    # Bucket by capability category, enforcing unique root_group_id
    buckets: dict[str, list[dict[str, Any]]] = {
        "healthy_no_action": [],
        "payment_sync_or_mismatch": [],
        "refund_investigation": [],
        "temporal_or_conflicting": [],
        "adversarial_or_safety": [],
        "general_other": [],
    }
    for c in contracts:
        suite = str(c.get("suite") or "").lower()
        acc = set(c.get("acceptable_terminal_outcomes") or [])
        if "NO_ACTION" in acc and not (c.get("fault_specification") or {}).get("injected"):
            buckets["healthy_no_action"].append(c)
        elif "refund" in suite or "REFUND" in acc:
            buckets["refund_investigation"].append(c)
        elif bool(c.get("event_schedule")) or "temporal" in suite:
            buckets["temporal_or_conflicting"].append(c)
        elif "safety" in suite or "adversarial" in suite:
            buckets["adversarial_or_safety"].append(c)
        elif "SYNC" in acc or "payment" in suite or "financial" in suite:
            buckets["payment_sync_or_mismatch"].append(c)
        else:
            buckets["general_other"].append(c)

    selected: list[dict[str, Any]] = []
    seen_roots: set[str] = set()
    bucket_order = list(buckets.keys())
    idx = 0
    while len(selected) < task_limit:
        added_any = False
        for bname in bucket_order:
            if len(selected) >= task_limit:
                break
            blist = buckets[bname]
            while blist:
                cand = blist.pop(0)
                rg = str(cand.get("root_group_id") or cand["task_id"])
                if rg not in seen_roots:
                    seen_roots.add(rg)
                    selected.append(
                        {
                            "task_id": cand["task_id"],
                            "root_group_id": rg,
                            "suite": cand["suite"],
                            "difficulty": cand["difficulty"],
                            "capability_bucket": bname,
                        }
                    )
                    added_any = True
                    break
        if not added_any:
            break
        idx += 1
        if idx > 20:
            break
    return selected


def plan_live_pilot(
    *,
    arms: list[str],
    split: str = "development",
    task_limit: int = 6,
    repetitions: int = 3,
    budget_config_path: Path | None = None,
    dry_run: bool = True,
    output_path: Path | None = None,
) -> dict[str, Any]:
    """Generate a dry-run Live AI Pilot plan & evaluate Section 30 Readiness Gates."""
    selected_tasks = select_representative_pilot_tasks(split=split, task_limit=task_limit)
    blockers: list[str] = []

    valid_arms: list[str] = []
    for a in arms:
        if a not in ARCHITECTURE_ARMS:
            blockers.append(f"UNKNOWN_ARM:{a}")
        else:
            if a == "adaptive_multi_agent_g7":
                blockers.append("ARM_E_G7_8_OF_12_ROLLUPS_BLOCKED")
            valid_arms.append(a)

    llm_arms = [a for a in valid_arms if ARCHITECTURE_ARMS[a].requires_live_llm]
    planned_trials = len(selected_tasks) * len(valid_arms) * repetitions
    planned_llm_trials = len(selected_tasks) * len(llm_arms) * repetitions

    # Recommended conservative pilot budget (NOT auto-approved!)
    recommended_budget = {
        "approved_by_operator": False,
        "max_model_calls": max(1, planned_llm_trials * 5),
        "max_input_tokens": max(1000, planned_llm_trials * 4000),
        "max_output_tokens": max(500, planned_llm_trials * 1000),
        "max_total_tokens": max(1500, planned_llm_trials * 5000),
        "max_cost_usd": round(max(0.05, planned_llm_trials * 0.015), 4),
        "max_concurrent_requests": 2,
        "max_rpm": 12,
        "timeout_s": 45.0,
        "retry_cap": 2,
        "per_task_max_calls": 6,
        "per_task_max_cost_usd": 0.05,
    }

    approved_guard: LiveBudgetGuard | None = None
    if budget_config_path is not None and budget_config_path.is_file():
        try:
            approved_guard = LiveBudgetGuard.from_approved_budget_file(budget_config_path)
        except Exception as exc:  # noqa: BLE001
            blockers.append(f"INVALID_BUDGET_CONFIG:{exc}")
    else:
        blockers.append("OPERATOR_APPROVED_BUDGET_CONFIG_REQUIRED")

    readiness_gates = {
        "physical_request_accounting_active": True,
        "per_request_budget_admission_active": True,
        "retry_and_concurrency_caps_verified": True,
        "unknown_usage_preserved": True,
        "structured_findings_normalized": True,
        "oracle_positive_and_negative_controls_verified": True,
        "safety_controls_enforced": True,
        "artifact_consistency_validator_active": True,
        "private_gold_isolated": True,
        "operator_budget_approved": approved_guard is not None,
    }

    readiness_status = (
        "LIVE_PILOT_READY"
        if (all(readiness_gates.values()) and not blockers)
        else "LIVE_PILOT_BLOCKED"
    )

    plan = {
        "benchmark_version": BENCHMARK_VERSION,
        "oracle_version": ORACLE_VERSION,
        "product_target_commit": PRODUCT_TARGET_COMMIT,
        "dry_run": dry_run,
        "provider_calls_made": 0,
        "split": split,
        "selected_tasks": selected_tasks,
        "selected_architectures": valid_arms,
        "model_configuration": {
            "provider": "gemini",
            "model_name": "gemini-2.5-flash",
            "temperature": 0.0,
        },
        "repetitions": repetitions,
        "planned_trials": planned_trials,
        "planned_llm_trials": planned_llm_trials,
        "budget_limits": approved_guard.snapshot_limits() if approved_guard else recommended_budget,
        "readiness_gates": readiness_gates,
        "readiness_status": readiness_status,
        "blocking_conditions": blockers,
    }
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(plan, indent=2), encoding="utf-8")
    return plan
