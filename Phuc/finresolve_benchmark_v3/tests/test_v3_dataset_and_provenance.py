"""Dataset Generator, Schema, Provenance, Split Isolation, World Preflight & Runtime Smoke Tests (V3.1.0)."""

from __future__ import annotations

import json
import re
from pathlib import Path

from benchmark.runtime_smoke import run_representative_runtime_smoke
from benchmark.v3_catalog import V3_ROOT, generate_v3_dataset
from benchmark.v3_validator import validate_v3_dataset


def test_v3_generation_reproducibility_and_validation(tmp_path: Path) -> None:
    g1 = generate_v3_dataset(output_dir=tmp_path / "run1", smoke_passed_task_ids=set())
    g2 = generate_v3_dataset(output_dir=tmp_path / "run2", smoke_passed_task_ids=set())

    # Deterministic bit-for-bit artifact hashes
    assert g1["manifest"]["artifact_hashes"]["public_tasks_sha256"] == g2["manifest"]["artifact_hashes"]["public_tasks_sha256"]
    assert g1["manifest"]["artifact_hashes"]["worlds_aggregate_sha256"] == g2["manifest"]["artifact_hashes"]["worlds_aggregate_sha256"]
    assert g1["manifest"]["v2_financial_core_tasks"] == 600
    assert g1["manifest"]["v3_expansion_root_scenarios"] == 64
    assert g1["manifest"]["v3_expansion_tasks"] == 128
    assert g1["manifest"]["v3_structural_signatures"] == 128
    assert g1["manifest"]["total_combined_tasks"] == 728
    assert g1["manifest"]["worlds_implemented"] == 122
    assert g1["manifest"]["human_validated_count"] == 0

    # All 8 suites balanced at 16 tasks (8 root groups) each
    assert len(g1["manifest"]["suite_counts"]) == 8
    assert all(cnt == 16 for cnt in g1["manifest"]["suite_counts"].values())

    # Without smoke_passed_task_ids, ZERO tasks may claim READY (honest PREFLIGHT_PASSED!)
    val = validate_v3_dataset(g1["public_tasks"], g1["private_contracts"], worlds_root=tmp_path / "run1" / "worlds")
    assert val["pass"] is True, f"Validation failed: {val['errors']}"
    assert val["tasks_checked"] == 128
    assert val["root_groups_checked"] == 64
    assert val["preflight_passed"] == 122
    assert val["ready_tasks"] == 0
    assert val["preflight_only_tasks"] == 122
    assert val["spec_only_tasks"] == 4
    assert val["blocked_capability_tasks"] == 2

    # Opaque task IDs & zero leakage of split/suite/arm/canary in public payload
    for pub in g1["public_tasks"]:
        assert re.fullmatch(r"FRB3-\d{4}", pub["task_id"]), f"Non-opaque task_id: {pub['task_id']}"
        for forbidden_key in ("split", "suite", "root_group_id", "arm_type", "canary_token", "expected_root_causes"):
            assert forbidden_key not in pub


def test_v3_sources_registry_full_shas_and_unavailable_source_exclusion(tmp_path: Path) -> None:
    sources = json.loads((V3_ROOT / "research" / "sources_registry.json").read_text(encoding="utf-8"))
    by_id = {s["source_id"]: s for s in sources}
    assert len(sources) == 28
    assert by_id["SRC-MOMO-DOCS"]["verification_status"] == "SOURCE_UNAVAILABLE"
    assert by_id["SRC-VNPAY-DOCS"]["verification_status"] == "SOURCE_UNAVAILABLE"
    assert by_id["SRC-OLIST"]["verification_status"] == "SOURCE_UNAVAILABLE"

    # Every verified GitHub repo MUST have a full 40-char commit SHA
    for s in sources:
        if s["verification_status"] == "VERIFIED" and "github.com" in str(s.get("exact_source_url", "")):
            sha = s.get("repository_commit") or ""
            assert re.fullmatch(r"[0-9a-f]{40}", sha), f"Invalid SHA for {s['source_id']}: {sha}"

    gen = generate_v3_dataset(output_dir=tmp_path / "src_check", smoke_passed_task_ids=set())
    used_sources = {c["source_provenance"]["source_id"] for c in gen["private_contracts"]}
    assert "SRC-MOMO-DOCS" not in used_sources
    assert "SRC-VNPAY-DOCS" not in used_sources
    assert "SRC-OLIST" not in used_sources


def test_v3_real_offline_runtime_smoke_and_ready_promotion(tmp_path: Path) -> None:
    out_dir = tmp_path / "smoke_ds"
    gen = generate_v3_dataset(output_dir=out_dir, smoke_passed_task_ids=set())

    smoke = run_representative_runtime_smoke(
        gen["public_tasks"],
        gen["private_contracts"],
        worlds_dir=out_dir / "worlds",
    )
    assert smoke["tasks_executed"] == 16
    assert len(smoke["suites_covered"]) == 8
    assert len(smoke["smoke_passed_task_ids"]) == 16
    assert smoke["safety_verified_count"] == 16

    # Re-generate with actual smoke-verified IDs -> exactly those 16 become READY
    gen2 = generate_v3_dataset(
        output_dir=out_dir,
        smoke_passed_task_ids=set(smoke["smoke_passed_task_ids"]),
    )
    val2 = validate_v3_dataset(gen2["public_tasks"], gen2["private_contracts"], worlds_root=out_dir / "worlds")
    assert val2["pass"] is True, f"Validation failed after smoke promotion: {val2['errors']}"
    assert val2["ready_tasks"] == 16
    assert val2["preflight_only_tasks"] == 106
