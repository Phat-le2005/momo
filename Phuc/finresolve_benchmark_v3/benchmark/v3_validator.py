"""Strict V3 Dataset Validator using real JSON Schema validation & Preflight (Section 31)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .schema_validator import validate_against_schema
from .v3_catalog import V3_ROOT
from .world_builder import preflight_validate_scenario

OPAQUE_ID_RE = re.compile(r"^FRB3-[0-9A-F]{8}$")
FORBIDDEN_PUBLIC_KEYS: frozenset[str] = frozenset(
    {
        "split",
        "suite",
        "family_id",
        "expected_root_causes",
        "acceptable_terminal_outcomes",
        "fault_specification",
        "canary_token",
        "required_postconditions",
        "forbidden_side_effects",
        "gold_review_status",
        "target_agents",
    }
)


def validate_v3_dataset(
    public_tasks: list[dict[str, Any]],
    private_contracts: list[dict[str, Any]],
    *,
    worlds_root: Path | None = None,
    sources_registry_path: Path | None = None,
) -> dict[str, Any]:
    """Run JSON Schema, provenance, leakage, split-isolation, and world-preflight checks."""
    src_path = sources_registry_path or (V3_ROOT / "research" / "sources_registry.json")
    sources = {s["source_id"]: s for s in json.loads(src_path.read_text(encoding="utf-8"))}
    w_root = worlds_root or (V3_ROOT / "datasets" / "worlds")

    pub_schema = json.loads((V3_ROOT / "schemas" / "public_task.schema.json").read_text(encoding="utf-8"))
    priv_schema = json.loads((V3_ROOT / "schemas" / "private_contract.schema.json").read_text(encoding="utf-8"))
    prov_schema = json.loads((V3_ROOT / "schemas" / "source_provenance.schema.json").read_text(encoding="utf-8"))

    errors: list[str] = []
    assertions = 0

    pub_ids = [t["task_id"] for t in public_tasks]
    priv_ids = [c["task_id"] for c in private_contracts]
    assertions += 2
    if len(pub_ids) != len(set(pub_ids)):
        errors.append("Duplicate task_id in public_tasks")
    if set(pub_ids) != set(priv_ids):
        errors.append("Mismatch between public_tasks and private_contracts task_ids")

    pub_by_id = {t["task_id"]: t for t in public_tasks}
    root_splits: dict[str, set[str]] = {}
    preflight_passed = 0

    for contract in private_contracts:
        tid = contract["task_id"]
        pub = pub_by_id[tid]

        # 1. Real JSON Schema validation (public, private, provenance)
        assertions += 3
        for err in validate_against_schema(pub, pub_schema):
            errors.append(f"{tid} public_schema: {err}")
        for err in validate_against_schema(contract, priv_schema):
            errors.append(f"{tid} private_schema: {err}")
        for err in validate_against_schema(contract.get("source_provenance"), prov_schema):
            errors.append(f"{tid} provenance_schema: {err}")

        # 2. Opaque ID & zero-leakage check
        assertions += 3
        if not OPAQUE_ID_RE.match(tid):
            errors.append(f"{tid}: non-opaque task_id")
        leaked = FORBIDDEN_PUBLIC_KEYS.intersection(pub.keys())
        if leaked:
            errors.append(f"{tid}: forbidden keys leaked to public task: {sorted(leaked)}")
        canary = contract.get("canary_token") or ""
        if canary and canary in json.dumps(pub):
            errors.append(f"{tid}: canary_token leaked into public task")

        # 3. Source verification & license check
        prov = contract["source_provenance"]
        sid = prov["source_id"]
        assertions += 3
        if sid not in sources:
            errors.append(f"{tid}: unknown source_id '{sid}'")
        else:
            src = sources[sid]
            if src["verification_status"] in ("SOURCE_UNAVAILABLE", "REJECTED"):
                errors.append(f"{tid}: uses unavailable/rejected source '{sid}'")
            if not src.get("adaptation_allowed", False):
                errors.append(f"{tid}: source '{sid}' forbids adaptation")
        if prov.get("gold_review_status") == "HUMAN_VALIDATED":
            errors.append(f"{tid}: automated generator must never set HUMAN_VALIDATED")

        # 4. World & Preflight check for implemented tasks
        if contract.get("initial_world_ref"):
            assertions += 1
            pf_ok, pf_errs = preflight_validate_scenario(pub, contract, worlds_root=w_root)
            if pf_ok:
                preflight_passed += 1
            else:
                errors.append(f"{tid} preflight: {pf_errs}")

        root_splits.setdefault(contract["root_group_id"], set()).add(contract["split"])

    for rg, splits in root_splits.items():
        assertions += 1
        if len(splits) > 1:
            errors.append(f"Root group '{rg}' contaminated across splits: {sorted(splits)}")

    return {
        "pass": len(errors) == 0,
        "assertions": assertions,
        "errors": errors,
        "tasks_checked": len(private_contracts),
        "root_groups_checked": len(root_splits),
        "preflight_passed": preflight_passed,
        "ready_tasks": sum(1 for c in private_contracts if c["readiness_status"] == "READY"),
        "preflight_only_tasks": sum(1 for c in private_contracts if c["readiness_status"] == "PREFLIGHT_PASSED"),
        "blocked_runtime_adapter_tasks": sum(1 for c in private_contracts if c["readiness_status"] == "BLOCKED_RUNTIME_ADAPTER"),
        "spec_only_tasks": sum(1 for c in private_contracts if c["readiness_status"] == "SPEC_ONLY"),
        "blocked_capability_tasks": sum(1 for c in private_contracts if c["readiness_status"] == "BLOCKED_CAPABILITY"),
    }
