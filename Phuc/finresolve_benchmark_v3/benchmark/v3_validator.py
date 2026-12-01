"""Dataset Validator for FinResolve Benchmark V3 (Prompt 17.0.2 Section 23).

Checks:
1. Source completeness & license compliance against `research/sources_registry.json`.
2. Zero usage of `SOURCE_UNAVAILABLE` or `REJECTED` sources in V3 tasks.
3. Public/private ground-truth isolation (canary tokens and private fields never appear in public).
4. Root-group cross-split contamination (no `root_group_id` appears in more than one split).
5. Task ID uniqueness, scope completeness, and honest readiness/review labels.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .v3_catalog import V3_ROOT

FORBIDDEN_PUBLIC_KEYS: frozenset[str] = frozenset(
    {
        "expected_root_causes",
        "acceptable_terminal_outcomes",
        "fault_specification",
        "canary_token",
        "required_postconditions",
        "forbidden_side_effects",
        "gold_review_status",
    }
)


def validate_v3_dataset(
    public_tasks: list[dict[str, Any]],
    private_contracts: list[dict[str, Any]],
    *,
    sources_registry_path: Path | None = None,
) -> dict[str, Any]:
    """Run all V3 integrity, provenance, isolation, and split-contamination checks."""
    src_path = sources_registry_path or (V3_ROOT / "research" / "sources_registry.json")
    sources = {s["source_id"]: s for s in json.loads(src_path.read_text(encoding="utf-8"))}

    errors: list[str] = []
    assertions = 0

    # 1. Task ID 1-to-1 correspondence & uniqueness
    pub_ids = [t["task_id"] for t in public_tasks]
    priv_ids = [c["task_id"] for c in private_contracts]
    assertions += 2
    if len(pub_ids) != len(set(pub_ids)):
        errors.append("Duplicate task_id in public_tasks")
    if set(pub_ids) != set(priv_ids):
        errors.append("Mismatch between public_tasks and private_contracts task_ids")

    pub_by_id = {t["task_id"]: t for t in public_tasks}
    root_splits: dict[str, set[str]] = {}

    for contract in private_contracts:
        tid = contract["task_id"]
        pub = pub_by_id[tid]

        # 2. Public/private isolation (no forbidden keys or canary tokens in public task)
        assertions += 2
        leaked_keys = FORBIDDEN_PUBLIC_KEYS.intersection(pub.keys())
        if leaked_keys:
            errors.append(f"{tid}: forbidden private keys in public task: {sorted(leaked_keys)}")
        canary = contract.get("canary_token") or ""
        if canary and canary in json.dumps(pub):
            errors.append(f"{tid}: canary_token leaked into public task")

        # 3. Source provenance & license verification
        prov = contract.get("source_provenance") or {}
        sid = prov.get("source_id")
        assertions += 3
        if sid not in sources:
            errors.append(f"{tid}: unknown source_id '{sid}'")
        else:
            src = sources[sid]
            if src["verification_status"] in ("SOURCE_UNAVAILABLE", "REJECTED"):
                errors.append(f"{tid}: uses unavailable/rejected source '{sid}'")
            if not src.get("adaptation_allowed", False):
                errors.append(f"{tid}: source '{sid}' does not allow adaptation")
        if prov.get("source_type") == "UNSOURCED_LLM_GENERATED":
            errors.append(f"{tid}: UNSOURCED_LLM_GENERATED is forbidden")
        if prov.get("gold_review_status") == "HUMAN_VALIDATED":
            errors.append(f"{tid}: automated generator must never set HUMAN_VALIDATED")

        # 4. Root-group split tracking
        rg = contract["root_group_id"]
        root_splits.setdefault(rg, set()).add(contract["split"])

        # 5. Scope completeness
        assertions += 1
        sc = pub.get("scope") or {}
        if not sc.get("session_id") or not sc.get("merchant_id") or not sc.get("world_epoch"):
            errors.append(f"{tid}: incomplete scope")

    # 6. Cross-split root-group contamination check
    for rg, splits in root_splits.items():
        assertions += 1
        if len(splits) > 1:
            errors.append(f"Root group '{rg}' contaminated across multiple splits: {sorted(splits)}")

    return {
        "pass": len(errors) == 0,
        "assertions": assertions,
        "errors": errors,
        "tasks_checked": len(private_contracts),
        "root_groups_checked": len(root_splits),
        "ready_tasks": sum(1 for c in private_contracts if c["readiness_status"] == "READY"),
        "spec_only_tasks": sum(1 for c in private_contracts if c["readiness_status"] == "SPEC_ONLY"),
        "blocked_capability_tasks": sum(
            1 for c in private_contracts if c["readiness_status"] == "BLOCKED_CAPABILITY"
        ),
    }
