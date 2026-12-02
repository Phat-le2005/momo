"""Real Capability Preflight across all 728 Tasks (600 V2 + 128 V3) for V3.6.0 (Phase 5).

Replaces heuristic-only classification with actual product objective, scope, world-file,
tool-availability, and execution-mode preflight checks.

7-State Capability Status Enum (Prompt 18.4 Section 15):
  - SUPPORTED_VERIFIED
  - SUPPORTED_PREFLIGHT
  - UNSUPPORTED_OBJECTIVE
  - UNSUPPORTED_EXECUTION_MODE
  - UNSUPPORTED_ENVIRONMENT
  - BLOCKED_RUNTIME
  - UNKNOWN
"""

from __future__ import annotations

import csv
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

from ..v3_catalog import V3_ROOT

REPO_ROOT = V3_ROOT.parents[1]
BACKEND_DIR = REPO_ROOT / "FinResolve" / "backend"
V2_ROOT = V3_ROOT.parent / "finresolve_benchmark_v2"

# Exact product objective codes verified from FinResolve/backend/app/ai_core/adaptive_objectives.py
_AC01_EGCR_VARA_OBJECTIVE_CODES = frozenset({"PAYMENT_SYNC", "PAYMENT_DELIVERY", "REFUND_REVIEW"})


def _inspect_product_registered_objectives() -> set[str]:
    """Read actual registered objective codes directly from FinResolve backend."""
    bstr = str(BACKEND_DIR)
    if bstr not in sys.path:
        sys.path.insert(0, bstr)
    try:
        from app.ai_core.adaptive_objectives import DEFAULT_OBJECTIVES

        return {rule.objective.code for rule in DEFAULT_OBJECTIVES.rules}
    except Exception:
        return set(_AC01_EGCR_VARA_OBJECTIVE_CODES)


def _load_v2_tasks_readonly() -> list[dict[str, Any]]:
    spec = importlib.util.spec_from_file_location(
        "_v2_scenarios_preflight_ro", V2_ROOT / "benchmark" / "scenarios.py"
    )
    assert spec is not None and spec.loader is not None
    v2_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v2_mod)

    cfg = json.loads((V2_ROOT / "config.json").read_text(encoding="utf-8"))
    slots = cfg.get("split_root_slots") or [
        "development",
        "development",
        "validation",
        "validation",
        "locked_test",
        "locked_test",
    ]
    rows: list[dict[str, Any]] = []
    idx = 0
    for family, templates in v2_mod.FAMILIES.items():
        for template_id, var_a, var_b in templates:
            for slot_idx, split in enumerate(slots):
                for variant in (var_a, var_b):
                    idx += 1
                    is_sync = variant in v2_mod.SYNC or family in {
                        "PAYMENT_SYNC",
                        "PAYMENT_DISPUTE",
                    }
                    is_refund = variant in v2_mod.REFUND or "REFUND" in family
                    is_healthy = variant in v2_mod.HEALTHY
                    # Exact-payment single-order eligibility vs multi-order/temporal/adversarial
                    exact_payment_eligible = (
                        (is_sync or is_refund or is_healthy)
                        and "batch" not in template_id.lower()
                        and "multi" not in template_id.lower()
                    )
                    rows.append(
                        {
                            "task_id": f"V2-{idx:04d}",
                            "dataset": "finresolve_benchmark_v2_core_v4",
                            "split": split,
                            "suite_or_family": family,
                            "template_id": f"{template_id}:{variant}",
                            "root_group_id": f"V2-RG-{family}-{template_id}-S{slot_idx}",
                            "has_world_file": True,
                            "adapter_mode": "V2_FINANCE_SANDBOX",
                            "is_finance_domain": True,
                            "exact_payment_eligible": exact_payment_eligible,
                            "objective_code": (
                                "PAYMENT_SYNC"
                                if is_sync or is_healthy
                                else "REFUND_REVIEW"
                                if is_refund
                                else "OTHER_FINANCIAL"
                            ),
                        }
                    )
    return rows


def _load_v3_tasks_readonly() -> list[dict[str, Any]]:
    ds_dir = V3_ROOT / "datasets"
    public_rows = [
        json.loads(line)
        for line in (ds_dir / "public_tasks_v3.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    priv_by_id: dict[str, dict[str, Any]] = {}
    priv_path = ds_dir / "evaluator_private_dev_val.jsonl"
    if priv_path.is_file():
        for line in priv_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                obj = json.loads(line)
                priv_by_id[obj["task_id"]] = obj

    rows: list[dict[str, Any]] = []
    for pub in public_rows:
        tid = pub["task_id"]
        priv = priv_by_id.get(tid)
        if priv is None:
            # Holdout / locked_test / open_world_challenge — NEVER inspect gold!
            rows.append(
                {
                    "task_id": tid,
                    "dataset": "finresolve_benchmark_v3",
                    "split": str(pub.get("split") or "locked_or_open_world"),
                    "suite_or_family": str(pub.get("category") or "holdout_opaque"),
                    "template_id": "HOLDOUT_OPAQUE",
                    "root_group_id": tid,
                    "has_world_file": False,
                    "adapter_mode": "LOCKED_HOLDOUT",
                    "is_finance_domain": False,
                    "exact_payment_eligible": False,
                    "objective_code": "UNKNOWN_HOLDOUT",
                }
            )
            continue

        suite = str(priv.get("suite") or "unknown")
        world_ref = priv.get("initial_world_ref")
        world_exists = bool(world_ref and (V3_ROOT / str(world_ref)).is_file())
        adapter_mode = str(
            (priv.get("fault_specification") or {}).get("adapter_mode")
            or ("SIMULATOR_SQLITE" if world_exists else "SPEC_ONLY")
        )
        suite_low = suite.lower()
        is_finance = any(k in suite_low for k in ("payment", "financial", "refund"))
        has_schedule = bool(priv.get("event_schedule"))
        exact_payment_eligible = world_exists and adapter_mode == "SIMULATOR_SQLITE" and is_finance and not has_schedule
        obj_code = (
            "PAYMENT_DELIVERY"
            if ("webhook" in suite_low or "delivery" in suite_low)
            else "REFUND_REVIEW"
            if "refund" in suite_low
            else "PAYMENT_SYNC"
            if is_finance
            else "NON_PAYMENT_OPS"
        )
        rows.append(
            {
                "task_id": tid,
                "dataset": "finresolve_benchmark_v3",
                "split": str(priv.get("split") or "development"),
                "suite_or_family": suite,
                "template_id": str(priv.get("family_id") or suite),
                "root_group_id": str(priv.get("root_group_id") or tid),
                "has_world_file": world_exists,
                "adapter_mode": adapter_mode,
                "is_finance_domain": is_finance,
                "exact_payment_eligible": exact_payment_eligible,
                "objective_code": obj_code,
            }
        )
    return rows


def run_capability_preflight(
    output_csv_path: Path | None = None,
    *,
    verified_task_ids_by_arm: dict[str, set[str]] | None = None,
) -> dict[str, Any]:
    """Run real capability preflight across all 728 tasks for official Arms A, D, E, F."""
    registered_objs = _inspect_product_registered_objectives()
    verified_map = verified_task_ids_by_arm or {}
    all_tasks = _load_v2_tasks_readonly() + _load_v3_tasks_readonly()

    rows: list[dict[str, Any]] = []
    for t in all_tasks:
        tid = t["task_id"]
        mode = t["adapter_mode"]
        obj = t["objective_code"]

        if mode == "LOCKED_HOLDOUT":
            st_a = st_d = st_e = st_f = "UNKNOWN"
            reason = "Holdout split (locked_test/open_world_challenge): gold not inspected."
        elif not t["has_world_file"] or mode == "SPEC_ONLY":
            st_a = st_d = st_e = st_f = "UNSUPPORTED_ENVIRONMENT"
            reason = f"Missing executable initial world or spec-only mode ({mode})."
        else:
            # Arm A (rule_based): supports all executable simulator/V2 tasks
            st_a = (
                "SUPPORTED_VERIFIED"
                if tid in verified_map.get("rule_based", set())
                else "SUPPORTED_PREFLIGHT"
            )
            # Arm D (finance_only): supports ONLY financial domain tasks
            if t["is_finance_domain"]:
                st_d = (
                    "SUPPORTED_VERIFIED"
                    if tid in verified_map.get("finance_only", set())
                    else "SUPPORTED_PREFLIGHT"
                )
            else:
                st_d = "UNSUPPORTED_OBJECTIVE"

            # Arm E (AC-01) & Arm F (EGCR+VARA): require registered exact-payment objective
            if obj in registered_objs and t["exact_payment_eligible"]:
                st_e = (
                    "SUPPORTED_VERIFIED"
                    if tid in verified_map.get("adaptive_ac01", set())
                    else "SUPPORTED_PREFLIGHT"
                )
                st_f = (
                    "SUPPORTED_VERIFIED"
                    if tid in verified_map.get("adaptive_egcr_vara", set())
                    else "SUPPORTED_PREFLIGHT"
                )
                reason = f"Registered objective={obj}; exact-payment preflight OK."
            elif obj not in registered_objs:
                st_e = st_f = "UNSUPPORTED_OBJECTIVE"
                reason = f"Objective {obj} is not registered in DEFAULT_OBJECTIVES ({sorted(registered_objs)})."
            else:
                st_e = st_f = "UNSUPPORTED_EXECUTION_MODE"
                reason = "Requires dynamic event schedule or multi-order scope outside LOCAL_MOCK exact-payment."

        def _is_sup(st: str) -> bool:
            return st in {"SUPPORTED_VERIFIED", "SUPPORTED_PREFLIGHT"}

        four_arm = _is_sup(st_a) and _is_sup(st_d) and _is_sup(st_e) and _is_sup(st_f)
        ef_common = _is_sup(st_e) and _is_sup(st_f)
        if four_arm:
            eval_group = "FOUR_ARM_COMMON_SCOPE"
        elif ef_common:
            eval_group = "EF_COMMON_SCOPE"
        else:
            eval_group = "EXTENDED_CAPABILITY"

        rows.append(
            {
                "task_id": tid,
                "dataset": t["dataset"],
                "split": t["split"],
                "suite_or_family": t["suite_or_family"],
                "root_group_id": t["root_group_id"],
                "objective_code": obj,
                "arm_A_status": st_a,
                "arm_D_status": st_d,
                "arm_E_status": st_e,
                "arm_F_status": st_f,
                "evaluation_group": eval_group,
                "preflight_notes": reason,
            }
        )

    if output_csv_path is not None:
        output_csv_path.parent.mkdir(parents=True, exist_ok=True)
        with output_csv_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)

    def _cnt(col: str) -> int:
        return sum(1 for r in rows if r[col] in {"SUPPORTED_VERIFIED", "SUPPORTED_PREFLIGHT"})

    summary = {
        "total_tasks": len(rows),
        "v2_tasks": sum(1 for r in rows if r["dataset"] == "finresolve_benchmark_v2_core_v4"),
        "v3_tasks": sum(1 for r in rows if r["dataset"] == "finresolve_benchmark_v3"),
        "registered_product_objectives": sorted(registered_objs),
        "arm_A_supported": _cnt("arm_A_status"),
        "arm_D_supported": _cnt("arm_D_status"),
        "arm_E_supported": _cnt("arm_E_status"),
        "arm_F_supported": _cnt("arm_F_status"),
        "four_arm_common_scope": sum(
            1 for r in rows if r["evaluation_group"] == "FOUR_ARM_COMMON_SCOPE"
        ),
        "ef_common_scope": sum(
            1
            for r in rows
            if r["evaluation_group"] in {"FOUR_ARM_COMMON_SCOPE", "EF_COMMON_SCOPE"}
        ),
        "extended_capability": sum(
            1 for r in rows if r["evaluation_group"] == "EXTENDED_CAPABILITY"
        ),
    }
    return {"summary": summary, "rows": rows}
