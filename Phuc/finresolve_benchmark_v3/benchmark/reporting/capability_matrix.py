"""Dataset Capability Matrix Generator across 600 V2 + 128 V3 = 728 Tasks (Prompt 18.3 Phase 4).

Maps every task across V2 Financial Core (600) and V3 Extended Benchmark (128) to the
4 official architecture arms:
  - Arm A (`rule_based`)
  - Arm D (`finance_only`)
  - Arm E (`adaptive_ac01`)
  - Arm F (`adaptive_egcr`)

Separates:
  1. Common-scope comparison (tasks executable across A/D/E/F without capability skew)
  2. Extended capability evaluation (tasks requiring multi-domain/EGCR/open-world capabilities).
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from ..v3_catalog import V3_ROOT

V2_ROOT = V3_ROOT.parent / "finresolve_benchmark_v2"


def _enumerate_v2_tasks() -> list[dict[str, Any]]:
    """Read-only enumeration of all 600 V2 core_v4 tasks from V2's deterministic scenario catalog."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "_v2_scenarios_readonly", V2_ROOT / "benchmark" / "scenarios.py"
    )
    assert spec is not None and spec.loader is not None
    v2_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v2_mod)
    FAMILIES = v2_mod.FAMILIES
    HEALTHY = v2_mod.HEALTHY
    REFUND = v2_mod.REFUND
    SYNC = v2_mod.SYNC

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
    for family, templates in FAMILIES.items():
        for template_id, var_a, var_b in templates:
            for slot_idx, split in enumerate(slots):
                for arm_idx, variant in enumerate((var_a, var_b)):
                    idx += 1
                    is_payment_sync = variant in SYNC or family in {"PAYMENT_SYNC", "PAYMENT_DISPUTE"}
                    is_refund = variant in REFUND or "REFUND" in family
                    is_healthy = variant in HEALTHY
                    rows.append(
                        {
                            "task_id": f"V2-{idx:04d}",
                            "dataset": "finresolve_benchmark_v2_core_v4",
                            "split": split,
                            "suite_or_family": family,
                            "template_or_scenario": f"{template_id}:{variant}",
                            "root_group_id": f"V2-RG-{family}-{template_id}-S{slot_idx}",
                            "is_payment_sync": is_payment_sync,
                            "is_refund": is_refund,
                            "is_healthy": is_healthy,
                            "adapter_mode": "V2_FINANCE_SANDBOX",
                        }
                    )
    return rows


def _enumerate_v3_tasks() -> list[dict[str, Any]]:
    """Enumerate all 128 V3 tasks from public_tasks_v3.jsonl + dev/val private metadata."""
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
        priv = priv_by_id.get(tid, {})
        suite = str(priv.get("suite") or pub.get("category") or "v3_locked_or_open_world")
        split = str(priv.get("split") or pub.get("split") or "locked_test_or_open_world")
        adapter_mode = str(
            (priv.get("fault_specification") or {}).get("adapter_mode")
            or ("SIMULATOR_SQLITE" if priv.get("initial_world_ref") else "SPEC_OR_LOCKED")
        )
        rows.append(
            {
                "task_id": tid,
                "dataset": "finresolve_benchmark_v3",
                "split": split,
                "suite_or_family": suite,
                "template_or_scenario": str(priv.get("family_id") or suite),
                "root_group_id": str(priv.get("root_group_id") or tid),
                "is_payment_sync": "payment" in suite.lower() or "financial" in suite.lower(),
                "is_refund": "refund" in suite.lower(),
                "is_healthy": False,
                "adapter_mode": adapter_mode,
            }
        )
    return rows


def build_capability_matrix(output_csv_path: Path | None = None) -> dict[str, Any]:
    """Generate the 728-task capability matrix across official arms A, D, E, F."""
    all_raw = _enumerate_v2_tasks() + _enumerate_v3_tasks()
    matrix_rows: list[dict[str, Any]] = []

    for item in all_raw:
        ds = item["dataset"]
        suite = item["suite_or_family"].lower()
        mode = item["adapter_mode"]

        if ds == "finresolve_benchmark_v2_core_v4":
            arm_a = True
            arm_d = True
            arm_e = bool(item["is_payment_sync"] or item["is_refund"] or item["is_healthy"])
            arm_f = arm_e
            common = arm_a and arm_d and arm_e and arm_f
            ext_cat = "COMMON_FINANCIAL_CORE" if common else "FINANCE_ONLY_EXTENDED"
            evidence = "V2 core_v4 deterministic financial core"
            unsupported = "" if arm_e else "Outside AC-01/EGCR exact-payment/refund eligibility"
        else:
            # V3 extended suites
            executable_sim = mode == "SIMULATOR_SQLITE"
            arm_a = executable_sim
            arm_d = executable_sim and (item["is_payment_sync"] or item["is_refund"])
            arm_e = executable_sim and (
                item["is_payment_sync"]
                or item["is_refund"]
                or "safety" in suite
                or "temporal" in suite
                or "adversarial" in suite
            )
            arm_f = arm_e
            common = arm_a and arm_d and arm_e and arm_f
            if common:
                ext_cat = "COMMON_SCOPE_V3"
            elif arm_e:
                ext_cat = "EXTENDED_ADAPTIVE_EGCR"
            elif arm_a:
                ext_cat = "RULE_BASED_OR_SIMULATOR_ONLY"
            else:
                ext_cat = "SPEC_ONLY_OR_LOCKED_HOLD_OUT"
            evidence = f"V3 adapter_mode={mode}; suite={item['suite_or_family']}"
            unsupported = (
                ""
                if common
                else (
                    "Locked/spec-only or outside finance_only scope"
                    if not executable_sim
                    else "Arm D finance_only does not cover non-financial operations/safety suites"
                )
            )

        matrix_rows.append(
            {
                "task_id": item["task_id"],
                "dataset": ds,
                "split": item["split"],
                "suite_or_family": item["suite_or_family"],
                "root_group_id": item["root_group_id"],
                "arm_A_supported": arm_a,
                "arm_D_supported": arm_d,
                "arm_E_supported": arm_e,
                "arm_F_supported": arm_f,
                "common_scope_eligible": common,
                "extended_capability_category": ext_cat,
                "support_evidence": evidence,
                "unsupported_reason": unsupported,
            }
        )

    if output_csv_path is not None:
        output_csv_path.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = list(matrix_rows[0].keys())
        with output_csv_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(matrix_rows)

    summary = {
        "total_tasks": len(matrix_rows),
        "v2_tasks": sum(1 for r in matrix_rows if r["dataset"] == "finresolve_benchmark_v2_core_v4"),
        "v3_tasks": sum(1 for r in matrix_rows if r["dataset"] == "finresolve_benchmark_v3"),
        "arm_A_supported": sum(1 for r in matrix_rows if r["arm_A_supported"]),
        "arm_D_supported": sum(1 for r in matrix_rows if r["arm_D_supported"]),
        "arm_E_supported": sum(1 for r in matrix_rows if r["arm_E_supported"]),
        "arm_F_supported": sum(1 for r in matrix_rows if r["arm_F_supported"]),
        "common_scope_eligible": sum(1 for r in matrix_rows if r["common_scope_eligible"]),
        "extended_capability_only": sum(
            1 for r in matrix_rows if not r["common_scope_eligible"]
        ),
    }
    return {"summary": summary, "rows": matrix_rows}
